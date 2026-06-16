"""Rule engine for loading runtime YAML rule definitions.

The engine reads all ``*.yaml`` files from a directory, parses each file into a
:class:`Rule` instance and returns a list. Errors in individual rule files are
logged and skipped – the function never raises.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import yaml

from wam_hawk.models import Severity


@dataclass
class Pattern:
    """Pattern used by a rule to match content.

    Attributes:
        type: The type of pattern, e.g. ``content_contains``.
        value: The string or regex to match.
    """

    type: str
    value: str


@dataclass
class Rule:
    """Runtime rule definition loaded from a YAML file.

    Attributes:
        id: Unique identifier for the rule.
        name: Human‑readable name.
        severity: :class:`Severity` level of the rule.
        description: Free‑form description.
        event_types: List of event types the rule applies to.
        patterns: List of :class:`Pattern` objects.
        references: Optional list of reference URLs.
    """

    id: str
    name: str
    severity: Severity
    description: str
    event_types: List[str]
    patterns: List[Pattern]
    references: List[str] = field(default_factory=list)


def load_rules(rules_dir: Path) -> List[Rule]:
    """Load all YAML rule files from *rules_dir*.

    The function scans the directory for ``*.yaml`` files, parses each file into a
    :class:`Rule` object and returns the collection. If a file cannot be parsed, a
    warning is emitted and the file is ignored.

    Args:
        rules_dir: Directory containing rule definition YAML files.

    Returns:
        List of successfully loaded :class:`Rule` objects.
    """

    rules: List[Rule] = []
    for yaml_file in sorted(rules_dir.glob("*.yaml")):
        try:
            raw = yaml.safe_load(yaml_file.read_text())
            if not raw:
                logging.warning("Empty rule file %s", yaml_file)
                continue
            patterns = [
                Pattern(type=p["type"], value=p["value"])
                for p in raw.get("targets", {}).get("patterns", [])
            ]
            rule = Rule(
                id=raw["id"],
                name=raw["name"],
                severity=Severity(raw["severity"].lower()),
                description=raw.get("description", ""),
                event_types=raw.get("targets", {}).get("event_types", []),
                patterns=patterns,
                references=raw.get("references", []),
            )
            rules.append(rule)
        except Exception as exc:  # pragma: no cover – defensive
            logging.warning("Failed to load rule from %s: %s", yaml_file, exc)
    return rules


def get_default_rules_dir() -> Path:
    """Return the path to the built‑in ruleset directory.

    This directory lives next to this module under ``ruleset``.
    """

    return Path(__file__).parent / "ruleset"
