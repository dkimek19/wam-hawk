"""Hawk public API – wraps an OpenAI client with runtime monitoring.

The class provides a drop‑in replacement for the original client. It loads
runtime rule definitions, installs an interceptor that runs pre‑ and post‑call
checks, renders alerts via ``render_alert`` (unless silent) and optionally logs
them to a file.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List

from wam_hawk.alert import log_alert_to_file, render_alert
from wam_hawk.interceptor import ChatCompletionsInterceptor, ChatProxy, HawkBlockedError
from wam_hawk.models import RuntimeAlert
from wam_hawk.rules.engine import get_default_rules_dir, load_rules


class Hawk:
    """Drop‑in wrapper for OpenAI‑compatible clients with runtime protection.

    Example
    -------
    >>> import openai
    >>> from wam_hawk import Hawk
    >>> client = Hawk(openai.OpenAI(), mode="warn")
    >>> response = client.chat.completions.create(
    ...     model="gpt-4o-mini",
    ...     messages=[{"role": "user", "content": "Hello"}]
    ... )
    """

    def __init__(
        self,
        client: Any,
        mode: str = "warn",
        rules_dir: Path | None = None,
        log_file: Path | None = None,
    ) -> None:
        """Create a ``Hawk`` wrapper around *client*.

        Parameters
        ----------
        client:
            Any object exposing ``chat.completions`` compatible with the OpenAI
            SDK. The attribute must be present at construction time.
        mode:
            ``"warn"``, ``"block"`` or ``"silent"`` – controls how alerts are
            handled.
        rules_dir:
            Optional custom directory containing ``*.yaml`` rule definitions. If
            omitted the built‑in ruleset is used.
        log_file:
            Optional path to a file where alerts are appended as JSON lines.
        """
        if mode not in ("warn", "block", "silent"):
            raise ValueError(
                f"Invalid mode {mode!r}. Must be 'warn', 'block', or 'silent'."
            )

        self._client = client
        self._mode = mode
        self._log_file = log_file
        self._alerts: List[RuntimeAlert] = []

        # Load rule definitions.
        rules_path = rules_dir if rules_dir is not None else get_default_rules_dir()
        self._rules = load_rules(rules_path)
        logging.debug(
            "wam-hawk loaded %d rules from %s", len(self._rules), rules_path
        )

        # Install interceptor.
        interceptor = ChatCompletionsInterceptor(
            completions=client.chat.completions,
            rules=self._rules,
            mode=self._mode,
            alert_callback=self._on_alert,
        )
        # ``client.chat`` is replaced with a lightweight proxy exposing ``completions``.
        self.chat = ChatProxy(interceptor)

    # ---------------------------------------------------------------------
    # Internal callbacks
    # ---------------------------------------------------------------------
    def _on_alert(self, alert: RuntimeAlert) -> None:
        """Handle a fired alert: store, render (unless silent), and log.

        This method is passed to :class:`ChatCompletionsInterceptor` as the
        ``alert_callback``. It records the alert internally, renders it to the
        terminal unless the Hawk instance is in ``silent`` mode, and writes it to
        ``self._log_file`` if a path was provided.
        """
        self._alerts.append(alert)
        if self._mode != "silent":
            render_alert(alert)
        if self._log_file is not None:
            log_alert_to_file(alert, self._log_file)

    # ---------------------------------------------------------------------
    # Public API
    # ---------------------------------------------------------------------
    def get_alerts(self) -> List[RuntimeAlert]:
        """Return a copy of all alerts generated during this session."""
        return list(self._alerts)

    def clear_alerts(self) -> None:
        """Reset the internal alert history."""
        self._alerts.clear()

__all__ = ["Hawk", "HawkBlockedError"]
