"""Data models for wam-hawk runtime monitoring.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Action(Enum):
    """Action taken by wam‑hawk after a rule fires.

    The action determines how the runtime monitor responds to a detected
    violation. ``ALLOW`` passes the request through, ``WARN`` logs a warning
    while still allowing, and ``BLOCK`` aborts the operation.
    """

    ALLOW = "allow"
    WARN = "warn"
    BLOCK = "block"


class Severity(Enum):
    """Severity levels for runtime alerts.

    ``LOW`` – informational, ``MED`` – potentially risky, ``HIGH`` –
    critical violations that likely require blocking.
    """

    LOW = "low"
    MED = "med"
    HIGH = "high"


@dataclass
class RuntimeEvent:
    """A low‑level event observed at runtime.

    Attributes:
        event_type: Identifier of the event source, e.g. ``llm_input``.
        content: The raw content associated with the event.
        metadata: Additional context such as model name or timestamps.
    """

    event_type: str
    content: str
    metadata: dict = field(default_factory=dict)


@dataclass
class RuntimeAlert:
    """Alert generated when a rule matches a ``RuntimeEvent``.

    Attributes:
        rule_id: Unique identifier of the rule that triggered.
        severity: Severity level of the alert.
        event: The original ``RuntimeEvent`` that caused the alert.
        action: What ``Hawk`` decided to do (allow, warn, block).
        explanation: Human‑readable reason for the alert.
        timestamp: ISO‑8601 timestamp of when the alert was created.
    """

    rule_id: str
    severity: Severity
    event: RuntimeEvent
    action: Action
    explanation: str
    timestamp: str
