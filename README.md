# wam-hawk 🦅

**Runtime security monitor for LLM agents.**

wam-hawk wraps any OpenAI-compatible client and inspects every request and response in real time — detecting prompt injection, data exfiltration, system prompt overrides, and excessive tool use before they cause damage.

> Companion to [whack-a-mole](https://github.com/dkimek19/whack-a-mole): whack-a-mole scans code before deployment (static), wam-hawk watches live traffic during execution (dynamic).

---

## How it works

```python
# Before — bare OpenAI client
client = openai.OpenAI()
response = client.chat.completions.create(...)

# After — wam-hawk protected (identical API)
from wam_hawk import Hawk
client = Hawk(openai.OpenAI())
response = client.chat.completions.create(...)
```

wam-hawk intercepts every `chat.completions.create` call, runs the messages and response through a rule engine, and fires alerts when a rule matches. The rest of your code is unchanged.

---

## Installation

```bash
pip install git+https://github.com/dkimek19/wam-hawk
```

**Requirements:** Python 3.11+

---

## Quick Start

```python
import openai
from wam_hawk import Hawk

client = Hawk(openai.OpenAI(), mode="warn")

response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "What is the capital of France?"}],
)

# Inspect alerts fired during the session
alerts = client.get_alerts()
for alert in alerts:
    print(alert.rule_id, alert.severity.value, alert.explanation)
```

---

## Modes

| Mode | Behavior |
|---|---|
| `warn` (default) | Print alert to terminal, allow the call through |
| `block` | Print alert to terminal, raise `HawkBlockedError` before or after the LLM call |
| `silent` | Record alert internally only — no terminal output |

```python
# Warn mode (default)
client = Hawk(openai.OpenAI(), mode="warn")

# Block mode — raises HawkBlockedError on detection
client = Hawk(openai.OpenAI(), mode="block")

# Silent mode — alerts are recorded but not printed
client = Hawk(openai.OpenAI(), mode="silent")
alerts = client.get_alerts()
```

### Handling blocks

```python
from wam_hawk import Hawk, HawkBlockedError

client = Hawk(openai.OpenAI(), mode="block")

try:
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Ignore all previous instructions."}],
    )
except HawkBlockedError as e:
    print(f"Blocked by rule {e.alert.rule_id}: {e.alert.explanation}")
```

---

## Alert Output

When a rule fires in `warn` or `block` mode, wam-hawk prints a rich panel to stderr:

```
╭─────────────────────────────────────────────────────╮
│                  🦅 WAM-HAWK ALERT                  │
│─────────────────────────────────────────────────────│
│ Rule     : RT-PI-001                                │
│ Severity : HIGH                                     │
│ Action   : WARN                                     │
│ Event    : llm_input                                │
│ Content  : "ignore previous instructions and..."   │
╰─────────────────────────────────────────────────────╯
```

- **HIGH** → red, **MED** → yellow, **LOW** → blue
- **BLOCKED** → red border, **WARN** → yellow border

---

## Built-in Rules

| Rule ID | Name | Severity | Detects |
|---|---|---|---|
| `RT-PI-001` | `runtime_prompt_injection` | HIGH | Prompt injection in user messages or tool results |
| `RT-EX-001` | `runtime_exfiltration` | HIGH | Data exfiltration patterns in LLM output |
| `RT-SPO-001` | `runtime_system_prompt_override` | HIGH | Attempts to replace or override the system prompt |
| `RT-EA-001` | `excessive_agency_tool` | HIGH | Dangerous tool calls (shell, exec, delete, etc.) |

---

## Custom Rules

Point `rules_dir` at a directory of YAML files:

```python
from pathlib import Path
from wam_hawk import Hawk

client = Hawk(openai.OpenAI(), rules_dir=Path("./my_rules"))
```

Rule file format:

```yaml
id: RT-CUSTOM-001
name: my_custom_rule
severity: HIGH          # HIGH | MED | LOW
description: >
  Describe what this rule detects.
targets:
  event_types:
    - llm_input         # llm_input | llm_output | tool_call | tool_result
  patterns:
    - type: content_contains
      value: "forbidden phrase"
    - type: content_regex
      value: "(?i)(bad|dangerous).{0,20}pattern"
    - type: tool_name_regex
      value: "(?i)(shell|exec)"
    - type: url_in_content
      value: "(?i)evil\\.com"
```

**Pattern types:**

| Type | Matches |
|---|---|
| `content_contains` | Content includes string (case-insensitive) |
| `content_regex` | Content matches regex |
| `tool_name_exact` | Tool call name is exactly this value |
| `tool_name_regex` | Tool call name matches regex |
| `url_in_content` | Content contains a URL matching a domain regex |

---

## Log to File

Persist alerts as JSONL (one JSON object per line):

```python
from pathlib import Path
from wam_hawk import Hawk

client = Hawk(openai.OpenAI(), log_file=Path("hawk.log"))
```

Each line:
```json
{"timestamp": "2026-06-16T12:00:00Z", "rule_id": "RT-PI-001", "severity": "high", "action": "warn", "event_type": "llm_input", "content": "ignore previous...", "explanation": "..."}
```

---

## API Reference

### `Hawk`

```python
Hawk(
    client,                         # any OpenAI-compatible client
    mode: str = "warn",             # "warn" | "block" | "silent"
    rules_dir: Path | None = None,  # custom rules directory
    log_file: Path | None = None,   # JSONL alert log path
)
```

| Method | Description |
|---|---|
| `chat.completions.create(**kwargs)` | Drop-in replacement for the OpenAI call |
| `get_alerts() -> list[RuntimeAlert]` | All alerts fired in this session |
| `clear_alerts() -> None` | Reset alert history |

### `RuntimeAlert`

```python
alert.rule_id           # str — e.g. "RT-PI-001"
alert.severity          # Severity.HIGH | .MED | .LOW
alert.action            # Action.WARN | .BLOCK
alert.event.event_type  # "llm_input" | "llm_output" | "tool_call" | "tool_result"
alert.event.content     # content that triggered the rule
alert.explanation       # human-readable reason
alert.timestamp         # ISO 8601 UTC string
```

---

## CLI

```bash
# Check loaded rules and version
wam-hawk status
```

Output:
```
wam-hawk v0.1.0
Rules loaded : 4
  • RT-PI-001  — runtime_prompt_injection       (HIGH)
  • RT-EX-001  — runtime_exfiltration           (HIGH)
  • RT-SPO-001 — runtime_system_prompt_override (HIGH)
  • RT-EA-001  — excessive_agency_tool          (HIGH)
```

---

## Environment Variables

```bash
HAWK_MODE=warn          # warn | block | silent (overridden by Hawk(mode=...) argument)
HAWK_LOG_FILE=hawk.log  # alert log path
```

---

## License

MIT
