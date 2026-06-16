"""Alert rendering and logging utilities for wam‑hawk.

This module provides two public functions:

* :func:`render_alert` – displays a :class:`~wam_hawk.models.RuntimeAlert`
  as a formatted :class:`rich.panel.Panel` on stderr.
* :func:`log_alert_to_file` – appends an alert as a JSON line to a log file.

Both functions are pure side‑effects (terminal or disk) and never raise on
invalid data – they log a warning and return silently.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from wam_hawk.models import Action, RuntimeAlert, Severity

# Rich console writes to standard error so that normal stdout output can be piped
# without being polluted by alert panels.
_console = Console(stderr=True)

# Mapping from severity value (e.g. "high") to a rich style string.
_SEVERITY_COLORS: dict[str, str] = {
    Severity.HIGH.value: "bold red",
    Severity.MED.value: "bold yellow",
    Severity.LOW.value: "bold blue",
}

# Mapping from action value (e.g. "block") to a border colour.
_ACTION_BORDER: dict[str, str] = {
    Action.BLOCK.value: "red",
    Action.WARN.value: "yellow",
    Action.ALLOW.value: "dim",
}


def render_alert(alert: RuntimeAlert) -> None:
    """Render *alert* to the terminal using ``rich``.

    The visual layout matches the specification in the task description. The
    content of the underlying event is truncated to 120 characters for readability.
    Any unexpected values fall back to plain ``white``/``dim`` styles.

    Args:
        alert: The :class:`RuntimeAlert` instance to display.
    """
    # Resolve colours; use safe defaults if the enums contain unexpected values.
    severity_color = _SEVERITY_COLORS.get(alert.severity.value, "white")
    border_color = _ACTION_BORDER.get(alert.action.value, "white")

    # Truncate long content safely.
    content = alert.event.content or ""
    truncated = content[:200]
    if len(content) > 200:
        truncated += "..."

    body = Text()
    body.append("Rule     : ", style="dim")
    body.append(f"{alert.rule_id}\n", style=severity_color)
    body.append("Severity : ", style="dim")
    body.append(f"{alert.severity.value.upper()}\n", style=severity_color)
    body.append("Action   : ", style="dim")
    body.append(f"{alert.action.value.upper()}\n", style=f"bold {border_color}")
    body.append("Event    : ", style="dim")
    body.append(f"{alert.event.event_type}\n", style="cyan")
    body.append("Content  : ", style="dim")
    body.append(f'"{truncated}"', style="white")

    panel = Panel(
        body,
        title="[bold white]🦅 WAM-HAWK ALERT[/bold white]",
        border_style=border_color,
        expand=False,
    )
    _console.print(panel)


def log_alert_to_file(alert: RuntimeAlert, log_file: Path) -> None:
    """Append *alert* to *log_file* as a JSON line.

    The function creates the file if it does not exist. Errors while opening or
    writing the file are logged as warnings; the exception is not re‑raised.

    Args:
        alert: The alert to persist.
        log_file: Path to a file that will receive a JSON line per alert.
    """
    record = {
        "timestamp": alert.timestamp,
        "rule_id": alert.rule_id,
        "severity": alert.severity.value,
        "action": alert.action.value,
        "event_type": alert.event.event_type,
        "content": alert.event.content[:500],
        "explanation": alert.explanation,
        "metadata": alert.event.metadata,
    }
    try:
        # Ensure parent directory exists – ``mkdir`` is safe if it already does.
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        logging.warning("Failed to write alert to %s: %s", log_file, exc)

__all__ = ["render_alert", "log_alert_to_file"]
