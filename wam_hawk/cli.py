"""Command-line interface for wam-hawk.

Provides a simple ``wam-hawk`` entry point with a ``status`` command that
shows the package version and the number of loaded runtime rules. The CLI is
intended as a lightweight diagnostic tool – daemon or server functionality is
out of scope for the initial 0.1.0 release.
"""

from __future__ import annotations

import click
from rich.console import Console

from wam_hawk.__version__ import __version__
from wam_hawk.rules.engine import get_default_rules_dir, load_rules

_console = Console()


@click.group()
def main() -> None:
    """Top‑level command group for ``wam-hawk``.

    The group itself does not perform any action; sub‑commands provide the
    actual functionality.
    """
    # No runtime logic required for the group itself.
    pass


@main.command()
def status() -> None:
    """Print the version and a summary of loaded rule definitions.

    The command loads the built‑in rule set, displays the package version, the
    total rule count, and a compact list of each rule with its severity colour.
    """
    rules = load_rules(get_default_rules_dir())
    _console.print(f"[bold green]wam-hawk[/bold green] v{__version__}")
    _console.print(f"Rules loaded : [cyan]{len(rules)}[/cyan]")
    for rule in rules:
        color = _severity_color(rule.severity.value)
        _console.print(
            f"  • [dim]{rule.id}[/dim] — {rule.name} "
            f"([{color}]{rule.severity.value.upper()}[/{color}])"
        )


def _severity_color(severity: str) -> str:
    """Map a severity string (``"high"``, ``"med"``, ``"low"``) to a Rich colour.

    Args:
        severity: Lower‑case severity identifier.

    Returns:
        Name of a Rich colour; defaults to ``"white"`` for unknown values.
    """
    return {"high": "red", "med": "yellow", "low": "blue"}.get(severity, "white")
