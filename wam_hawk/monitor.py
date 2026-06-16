"""Runtime monitoring utilities.

This module provides pure‑logic functions that inspect LLM inputs and
outputs against the runtime rule set. It never performs I/O or produces any
terminal output – all side‑effects are limited to logging warnings.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, List

from wam_hawk.models import Action, RuntimeAlert, RuntimeEvent, Severity
from wam_hawk.rules.engine import Pattern, Rule


def _match_pattern(pattern: Pattern, content: str, tool_name: str = "") -> bool:
    """Return ``True`` if *pattern* matches *content* or *tool_name*.

    The function supports the pattern types defined in ``Pattern.type``. Errors
    (e.g., malformed regex) are caught, logged, and result in ``False``.

    Args:
        pattern: The :class:`Pattern` to evaluate.
        content: Text content to match against.
        tool_name: Optional tool name (used for tool‑name patterns).

    Returns:
        ``True`` when the pattern matches, otherwise ``False``.
    """
    try:
        if pattern.type == "content_contains":
            return pattern.value.lower() in content.lower()
        if pattern.type == "content_regex":
            return bool(re.search(pattern.value, content, re.IGNORECASE))
        if pattern.type == "tool_name_exact":
            return tool_name == pattern.value
        if pattern.type == "tool_name_regex":
            return bool(re.search(pattern.value, tool_name, re.IGNORECASE))
        if pattern.type == "url_in_content":
            return bool(re.search(pattern.value, content, re.IGNORECASE))
        logging.warning("Unknown pattern type: %s", pattern.type)
        return False
    except re.error as exc:
        logging.warning("Regex error in pattern %r: %s", pattern.value, exc)
        return False


def _now_iso() -> str:
    """Return the current UTC timestamp as an ISO‑8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _check_event(event: RuntimeEvent, rules: List[Rule]) -> List[RuntimeAlert]:
    """Check a single :class:`RuntimeEvent` against the supplied ``rules``.

    For each rule whose ``event_type`` list contains ``event.event_type`` the
    function evaluates all its patterns. On the first matching pattern an alert
    is generated and the rule processing for that rule stops (one alert per rule).

    The ``action`` on the generated :class:`RuntimeAlert` is set to
    :class:`Action.ALLOW`; the interceptor will later upgrade it to ``WARN`` or
    ``BLOCK`` based on the ``Hawk`` mode.

    Args:
        event: The runtime event to evaluate.
        rules: List of :class:`Rule` objects.

    Returns:
        List of :class:`RuntimeAlert` instances (may be empty).
    """
    alerts: List[RuntimeAlert] = []
    for rule in rules:
        if event.event_type not in rule.event_types:
            continue
        tool_name = event.metadata.get("tool_name", "")
        for pattern in rule.patterns:
            if _match_pattern(pattern, event.content, tool_name=tool_name):
                alerts.append(
                    RuntimeAlert(
                        rule_id=rule.id,
                        severity=rule.severity,
                        event=event,
                        action=Action.ALLOW,
                        explanation=f"Pattern matched: [{pattern.type}] {pattern.value!r}",
                        timestamp=_now_iso(),
                    )
                )
                break  # only one alert per rule
    return alerts


def check_input(messages: List[dict], rules: List[Rule]) -> List[RuntimeAlert]:
    """Check a list of LLM input *messages* against ``rules``.

    Each message is transformed into a :class:`RuntimeEvent` with the type
    ``"llm_input"`` or ``"tool_result"`` (when ``role == "tool"``).  The function
    aggregates alerts from all messages.

    Args:
        messages: List of message dictionaries as returned by the OpenAI SDK.
        rules: List of :class:`Rule` objects.

    Returns:
        List of generated :class:`RuntimeAlert` objects.
    """
    alerts: List[RuntimeAlert] = []
    for msg in messages:
        role: str = msg.get("role", "")
        content = msg.get("content", "")
        if not isinstance(content, str):
            # Handles vision or other multi‑modal content structures.
            if isinstance(content, list):
                content = " ".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            else:
                content = str(content)
        event_type = "tool_result" if role == "tool" else "llm_input"
        event = RuntimeEvent(
            event_type=event_type,
            content=content,
            metadata={"role": role},
        )
        alerts.extend(_check_event(event, rules))
    return alerts


def check_output(response: Any, rules: List[Rule]) -> List[RuntimeAlert]:
    """Inspect a LLM *response* object for rule violations.

    The function looks at the textual ``content`` of each choice as well as any
    ``tool_calls`` present.  It returns a flat list of alerts; an empty list means
    no rule matched.

    Args:
        response: The object returned by ``client.chat.completions.create``.
        rules: List of :class:`Rule` objects.

    Returns:
        List of :class:`RuntimeAlert` objects.
    """
    alerts: List[RuntimeAlert] = []
    try:
        choices = response.choices
    except AttributeError:
        logging.warning("Response object has no .choices attribute")
        return alerts

    for choice in choices:
        msg = getattr(choice, "message", None)
        if msg is None:
            continue
        # Text content check
        text_content = getattr(msg, "content", None) or ""
        if text_content:
            event = RuntimeEvent(
                event_type="llm_output",
                content=text_content,
                metadata={},
            )
            alerts.extend(_check_event(event, rules))
        # Tool calls check
        tool_calls = getattr(msg, "tool_calls", None) or []
        for tc in tool_calls:
            fn = getattr(tc, "function", None)
            if fn is None:
                continue
            tool_name = getattr(fn, "name", "")
            args_str = getattr(fn, "arguments", "") or ""
            event = RuntimeEvent(
                event_type="tool_call",
                content=args_str,
                metadata={"tool_name": tool_name},
            )
            alerts.extend(_check_event(event, rules))
    return alerts
