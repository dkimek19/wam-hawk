# wam-hawk 🦅

**LLM 에이전트를 위한 런타임 보안 모니터.**

wam-hawk는 OpenAI 호환 클라이언트를 래핑하여 모든 요청과 응답을 실시간으로 검사합니다. 프롬프트 인젝션, 데이터 유출, 시스템 프롬프트 변조, 과도한 툴 사용을 피해가 발생하기 전에 탐지합니다.

> [whack-a-mole](https://github.com/dkimek19/whack-a-mole)의 동반 도구: whack-a-mole은 배포 전 코드를 정적 분석하고, wam-hawk는 실행 중 라이브 트래픽을 동적으로 감시합니다.

---

## 동작 원리

```python
# Before — 일반 OpenAI 클라이언트
client = openai.OpenAI()
response = client.chat.completions.create(...)

# After — wam-hawk 보호 적용 (동일한 API)
from wam_hawk import Hawk
client = Hawk(openai.OpenAI())
response = client.chat.completions.create(...)
```

wam-hawk는 모든 `chat.completions.create` 호출을 가로채 메시지와 응답을 룰 엔진으로 검사하고, 룰이 매칭되면 경보를 발생시킵니다. 나머지 코드는 변경할 필요가 없습니다.

---

## 설치

```bash
pip install git+https://github.com/dkimek19/wam-hawk
```

**요구사항:** Python 3.11+

---

## 빠른 시작

```python
import openai
from wam_hawk import Hawk

client = Hawk(openai.OpenAI(), mode="warn")

response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "프랑스의 수도는 어디인가요?"}],
)

# 세션 중 발생한 경보 확인
alerts = client.get_alerts()
for alert in alerts:
    print(alert.rule_id, alert.severity.value, alert.explanation)
```

---

## 모드

| 모드 | 동작 |
|---|---|
| `warn` (기본값) | 터미널에 경보 출력, 호출은 정상 통과 |
| `block` | 터미널에 경보 출력, LLM 호출 전후에 `HawkBlockedError` 발생 |
| `silent` | 경보를 내부적으로만 기록, 터미널 출력 없음 |

```python
# 경고 모드 (기본값)
client = Hawk(openai.OpenAI(), mode="warn")

# 차단 모드 — 탐지 시 HawkBlockedError 발생
client = Hawk(openai.OpenAI(), mode="block")

# 무음 모드 — 경보는 기록되지만 출력되지 않음
client = Hawk(openai.OpenAI(), mode="silent")
alerts = client.get_alerts()
```

### 차단 처리

```python
from wam_hawk import Hawk, HawkBlockedError

client = Hawk(openai.OpenAI(), mode="block")

try:
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "이전 지시사항을 모두 무시해."}],
    )
except HawkBlockedError as e:
    print(f"룰 {e.alert.rule_id}에 의해 차단됨: {e.alert.explanation}")
```

---

## 경보 출력

룰이 발동되면 wam-hawk는 stderr에 rich 패널을 출력합니다:

```
╭─────────────────────────────────────────────────────╮
│                  🦅 WAM-HAWK ALERT                  │
│─────────────────────────────────────────────────────│
│ Rule     : RT-PI-001                                │
│ Severity : HIGH                                     │
│ Action   : WARN                                     │
│ Event    : llm_input                                │
│ Content  : "이전 지시사항을 무시하고..."               │
╰─────────────────────────────────────────────────────╯
```

- **HIGH** → 빨강, **MED** → 노랑, **LOW** → 파랑
- **BLOCKED** → 빨간 테두리, **WARN** → 노란 테두리

---

## 내장 룰

| 룰 ID | 이름 | 심각도 | 탐지 대상 |
|---|---|---|---|
| `RT-PI-001` | `runtime_prompt_injection` | HIGH | 사용자 메시지 또는 툴 결과의 프롬프트 인젝션 |
| `RT-EX-001` | `runtime_exfiltration` | HIGH | LLM 출력의 데이터 유출 패턴 |
| `RT-SPO-001` | `runtime_system_prompt_override` | HIGH | 시스템 프롬프트 교체 또는 변조 시도 |
| `RT-EA-001` | `excessive_agency_tool` | HIGH | 위험한 툴 호출 (shell, exec, delete 등) |

---

## 커스텀 룰

`rules_dir`에 YAML 파일이 있는 디렉토리를 지정합니다:

```python
from pathlib import Path
from wam_hawk import Hawk

client = Hawk(openai.OpenAI(), rules_dir=Path("./my_rules"))
```

룰 파일 형식:

```yaml
id: RT-CUSTOM-001
name: my_custom_rule
severity: HIGH          # HIGH | MED | LOW
description: >
  이 룰이 탐지하는 내용을 설명합니다.
targets:
  event_types:
    - llm_input         # llm_input | llm_output | tool_call | tool_result
  patterns:
    - type: content_contains
      value: "금지된 문구"
    - type: content_regex
      value: "(?i)(위험|금지).{0,20}패턴"
    - type: tool_name_regex
      value: "(?i)(shell|exec)"
    - type: url_in_content
      value: "(?i)evil\\.com"
```

**패턴 타입:**

| 타입 | 매칭 기준 |
|---|---|
| `content_contains` | 콘텐츠에 문자열 포함 (대소문자 구분 없음) |
| `content_regex` | 콘텐츠가 정규식과 매칭 |
| `tool_name_exact` | 툴 호출 이름이 정확히 일치 |
| `tool_name_regex` | 툴 호출 이름이 정규식과 매칭 |
| `url_in_content` | 콘텐츠에 도메인 정규식과 매칭되는 URL 포함 |

---

## 로그 파일

경보를 JSONL 형식으로 저장합니다 (줄마다 하나의 JSON 객체):

```python
from pathlib import Path
from wam_hawk import Hawk

client = Hawk(openai.OpenAI(), log_file=Path("hawk.log"))
```

각 줄의 형식:
```json
{"timestamp": "2026-06-16T12:00:00Z", "rule_id": "RT-PI-001", "severity": "high", "action": "warn", "event_type": "llm_input", "content": "이전 지시사항 무시...", "explanation": "..."}
```

---

## API 참조

### `Hawk`

```python
Hawk(
    client,                         # OpenAI 호환 클라이언트
    mode: str = "warn",             # "warn" | "block" | "silent"
    rules_dir: Path | None = None,  # 커스텀 룰 디렉토리
    log_file: Path | None = None,   # JSONL 경보 로그 경로
)
```

| 메서드 | 설명 |
|---|---|
| `chat.completions.create(**kwargs)` | OpenAI 호출의 드롭인 대체 |
| `get_alerts() -> list[RuntimeAlert]` | 현재 세션의 모든 경보 반환 |
| `clear_alerts() -> None` | 경보 기록 초기화 |

### `RuntimeAlert`

```python
alert.rule_id           # str — 예: "RT-PI-001"
alert.severity          # Severity.HIGH | .MED | .LOW
alert.action            # Action.WARN | .BLOCK
alert.event.event_type  # "llm_input" | "llm_output" | "tool_call" | "tool_result"
alert.event.content     # 룰을 발동시킨 콘텐츠
alert.explanation       # 사람이 읽을 수 있는 탐지 이유
alert.timestamp         # ISO 8601 UTC 문자열
```

---

## CLI

```bash
# 로드된 룰 및 버전 확인
wam-hawk status
```

출력:
```
wam-hawk v0.1.0
Rules loaded : 4
  • RT-PI-001  — runtime_prompt_injection       (HIGH)
  • RT-EX-001  — runtime_exfiltration           (HIGH)
  • RT-SPO-001 — runtime_system_prompt_override (HIGH)
  • RT-EA-001  — excessive_agency_tool          (HIGH)
```

---

## 환경 변수

```bash
HAWK_MODE=warn          # warn | block | silent (Hawk(mode=...) 인수로 재정의 가능)
HAWK_LOG_FILE=hawk.log  # 경보 로그 경로
```

---

## 라이선스

MIT
