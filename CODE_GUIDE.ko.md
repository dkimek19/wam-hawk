# wam-hawk 코드 가이드

wam-hawk의 내부 동작 방식 — 학습, 기여, 또는 커스텀 튜닝을 위한 심층 가이드.

---

## 목차

1. [아키텍처 개요](#1-아키텍처-개요)
2. [모듈 구조](#2-모듈-구조)
3. [데이터 흐름](#3-데이터-흐름)
4. [모듈별 설명](#4-모듈별-설명)
   - [models.py](#41-modelspy)
   - [rules/engine.py](#42-rulesenginespy)
   - [monitor.py](#43-monitorpy)
   - [alert.py](#44-alertpy)
   - [interceptor.py](#45-interceptorpy)
   - [hawk.py](#46-hawkpy)
   - [cli.py](#47-clipy)
5. [룰 시스템 심층 분석](#5-룰-시스템-심층-분석)
6. [경보 생명주기](#6-경보-생명주기)
7. [확장 방법](#7-확장-방법)
8. [테스트 구조 설명](#8-테스트-구조-설명)

---

## 1. 아키텍처 개요

wam-hawk는 **계층형 인터셉션 시스템**으로 설계되어 있습니다. 각 계층은 단 하나의 책임만 가집니다.

```
사용자 코드
    │
    ▼
┌─────────────────────────────────┐
│           Hawk                  │  ← 공개 API, 설정과 상태 관리
│  (hawk.py)                      │
└────────────────┬────────────────┘
                 │ 래핑
                 ▼
┌─────────────────────────────────┐
│    ChatCompletionsInterceptor   │  ← 모든 create() 호출을 가로챔
│    (interceptor.py)             │
└──────┬──────────────────┬───────┘
       │                  │
   LLM 호출 전         LLM 호출 후
       │                  │
       ▼                  ▼
┌─────────────┐    ┌─────────────┐
│  monitor    │    │  monitor    │  ← 순수 패턴 매칭, 부작용 없음
│ check_input │    │check_output │
└──────┬──────┘    └──────┬──────┘
       │                  │
       └────────┬─────────┘
                │ RuntimeAlert[]
                ▼
┌─────────────────────────────────┐
│         AlertRenderer           │  ← rich 터미널 출력 + JSONL 로그
│         (alert.py)              │
└─────────────────────────────────┘
```

**핵심 설계 원칙:**
- `monitor.py`는 **순수 함수** — I/O 없음, 출력 없음, 부작용 없음. 테스트가 쉽습니다.
- `interceptor.py`가 **모드 로직**(warn/block/silent)을 담당합니다.
- `hawk.py`만이 사용자가 직접 다루는 유일한 진입점입니다.
- 룰은 **데이터**(YAML) — 탐지 내용을 변경해도 코드 재배포가 필요 없습니다.

---

## 2. 모듈 구조

```
wam_hawk/
├── models.py          ← 모든 데이터클래스와 열거형 (모두가 공유)
├── rules/
│   ├── engine.py      ← YAML 파일 로드 → list[Rule]
│   └── ruleset/       ← 내장 YAML 룰 정의
├── monitor.py         ← 패턴 매칭 로직
├── alert.py           ← rich 터미널 렌더링 + JSONL 로깅
├── interceptor.py     ← client.chat.completions 래핑, 모드 로직 담당
├── hawk.py            ← 공개 Hawk 클래스, 전체 연결
└── cli.py             ← `wam-hawk status` 명령어
```

**의존성 방향 (순환 없음):**

```
hawk.py
  → interceptor.py  → monitor.py   → models.py
  → alert.py        → models.py       ↑
  → rules/engine.py → models.py    rules/engine.py
```

---

## 3. 데이터 흐름

`hawk.chat.completions.create(...)`를 호출하면 내부에서 일어나는 일:

```
hawk.chat.completions.create(model=..., messages=[...])
         │
         │  hawk.chat  → _ChatProxy 반환
         │  _ChatProxy.completions  → ChatCompletionsInterceptor
         │
         ▼
ChatCompletionsInterceptor.create(**kwargs)
         │
         ├─── [LLM 호출 전] ────────────────────────────────────────┐
         │    monitor.check_input(messages, rules)                  │
         │      각 메시지에 대해:                                    │
         │        → RuntimeEvent(event_type, content, meta) 생성    │
         │        → event_types가 맞는 룰에 대해 패턴 매칭           │
         │        → 매칭 시: RuntimeAlert(action=ALLOW) 추가         │
         │    raw_alerts 반환                                        │
         │                                                          │
         │    각 raw_alert에 대해:                                   │
         │      → _set_action(alert)  →  WARN / BLOCK 설정          │
         │      → alert_callback(alert)  →  Hawk._on_alert() 호출   │
         │           → self._alerts에 추가                           │
         │           → silent 아니면 render_alert() 호출             │
         │           → log_file 설정 시 log_alert_to_file() 호출     │
         │      → mode == "block"이면 HawkBlockedError 발생          │
         │                                                          │
         ├─── [LLM 호출] ───────────────────────────────────────────┤
         │    response = self._completions.create(**kwargs)         │
         │                                                          │
         ├─── [LLM 호출 후] ────────────────────────────────────────┤
         │    monitor.check_output(response, rules)                 │
         │      → response.choices[0].message.content 검사          │
         │           event_type = "llm_output"                      │
         │      → response.choices[0].message.tool_calls 검사       │
         │           event_type = "tool_call"                       │
         │    (경보 처리 흐름은 호출 전과 동일)                       │
         │                                                          │
         └─── response 반환 ─────────────────────────────────────────┘
```

---

## 4. 모듈별 설명

### 4.1 `models.py`

모든 데이터 구조의 단일 진실 공급원. 다른 모든 모듈이 여기서 임포트합니다.

```python
class Action(Enum):
    ALLOW = "allow"   # 룰 미발동 (또는 silent 모드 플레이스홀더)
    WARN  = "warn"    # 룰 발동, 호출 통과
    BLOCK = "block"   # 룰 발동, 호출 중단

class Severity(Enum):
    LOW  = "low"
    MED  = "med"
    HIGH = "high"
```

```python
@dataclass
class RuntimeEvent:
    event_type: str   # llm_input, llm_output, tool_call, tool_result 중 하나
    content: str      # 검사 대상 텍스트
    metadata: dict    # role, tool_name 등
```

```python
@dataclass
class RuntimeAlert:
    rule_id: str        # 예: "RT-PI-001"
    severity: Severity
    event: RuntimeEvent
    action: Action      # interceptor가 설정, monitor가 아님
    explanation: str    # "Pattern matched: [content_contains] 'ignore previous...'"
    timestamp: str      # ISO 8601 UTC
```

`HawkBlockedError`도 여기에 정의됩니다. 차단을 유발한 경보를 감쌉니다:

```python
class HawkBlockedError(Exception):
    def __init__(self, alert: RuntimeAlert) -> None:
        self.alert = alert   # 호출자가 차단 이유를 확인할 수 있음
```

---

### 4.2 `rules/engine.py`

디스크의 YAML 파일을 `Rule` 객체로 로드합니다.

```python
@dataclass
class Pattern:
    type: str    # content_contains | content_regex | tool_name_exact | ...
    value: str

@dataclass
class Rule:
    id: str
    name: str
    severity: Severity
    description: str
    event_types: list[str]   # 이 룰이 적용되는 이벤트 타입들
    patterns: list[Pattern]  # 하나라도 매칭 → 경보 발동 (OR 논리)
```

**`load_rules(rules_dir)`** — 유일한 공개 함수:

```python
def load_rules(rules_dir: Path) -> list[Rule]:
    rules = []
    for yaml_file in sorted(rules_dir.glob("*.yaml")):
        try:
            raw = yaml.safe_load(yaml_file.read_text())
            patterns = [Pattern(**p) for p in raw["targets"]["patterns"]]
            rule = Rule(
                id=raw["id"],
                severity=Severity(raw["severity"].lower()),  # "HIGH" → Severity.HIGH
                event_types=raw["targets"]["event_types"],
                patterns=patterns,
                ...
            )
            rules.append(rule)
        except Exception as exc:
            logging.warning(...)  # 나쁜 파일은 건너뜀, 절대 충돌하지 않음
    return rules
```

**패턴 매칭은 OR 논리** — 룰의 패턴 중 *하나라도* 매칭되면 룰이 발동됩니다.
**룰들은 독립적** — 다른 룰이 발동됐는지 여부에 관계없이 모든 룰이 검사됩니다.

---

### 4.3 `monitor.py`

순수 함수들. I/O 없음. 데이터를 받아 경보를 반환합니다.

```python
def check_input(messages: list[dict], rules: list[Rule]) -> list[RuntimeAlert]:
    alerts = []
    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")
        event_type = "tool_result" if role == "tool" else "llm_input"
        event = RuntimeEvent(event_type=event_type, content=content, metadata={"role": role})
        alerts.extend(_check_event(event, rules))
    return alerts
```

```python
def check_output(response: Any, rules: list[Rule]) -> list[RuntimeAlert]:
    for choice in response.choices:
        # 텍스트 콘텐츠
        event = RuntimeEvent(event_type="llm_output", content=choice.message.content)
        alerts.extend(_check_event(event, rules))
        # 툴 호출
        for tc in choice.message.tool_calls:
            event = RuntimeEvent(
                event_type="tool_call",
                content=tc.function.arguments,
                metadata={"tool_name": tc.function.name}
            )
            alerts.extend(_check_event(event, rules))
```

핵심 매칭 로직은 `_check_event`에 있습니다:

```python
def _check_event(event: RuntimeEvent, rules: list[Rule]) -> list[RuntimeAlert]:
    alerts = []
    for rule in rules:
        if event.event_type not in rule.event_types:
            continue                          # 이벤트 타입 불일치, 건너뜀
        for pattern in rule.patterns:
            if _match_pattern(pattern, event.content, tool_name=...):
                alerts.append(RuntimeAlert(..., action=Action.ALLOW))  # 플레이스홀더
                break                         # 룰당 경보 하나, 다음 룰로
    return alerts
```

**주의:** `action=Action.ALLOW`는 플레이스홀더입니다. interceptor가 나중에 덮어씁니다.

`_match_pattern`이 5가지 패턴 타입을 처리합니다:

```python
def _match_pattern(pattern, content, tool_name="") -> bool:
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
```

---

### 4.4 `alert.py`

두 개의 공개 함수, 모두 순수 부작용입니다.

**`render_alert(alert)`** — stderr에 rich 패널 출력:

```python
def render_alert(alert: RuntimeAlert) -> None:
    severity_color = {"high": "bold red", "med": "bold yellow", "low": "bold blue"}[...]
    border_color   = {"block": "red", "warn": "yellow", "allow": "dim"}[...]

    content = alert.event.content[:200]   # 200자에서 자름
    if len(alert.event.content) > 200:
        content += "..."

    body = Text()
    body.append(f"Rule     : {alert.rule_id}\n", ...)
    body.append(f"Severity : {alert.severity.value.upper()}\n", ...)
    # ...

    _console.print(Panel(body, title="🦅 WAM-HAWK ALERT", border_style=border_color))
```

**`log_alert_to_file(alert, log_file)`** — 한 줄의 JSON을 파일에 추가:

```python
def log_alert_to_file(alert: RuntimeAlert, log_file: Path) -> None:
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
    with log_file.open("a") as fh:
        fh.write(json.dumps(record) + "\n")
```

---

### 4.5 `interceptor.py`

가장 중요한 파일 — 모드 결정을 담당합니다.

**`_set_action`** — 모드 문자열 → Action 열거형 변환:

```python
def _set_action(self, alert: RuntimeAlert) -> RuntimeAlert:
    if self._mode == "block":
        return replace(alert, action=Action.BLOCK)
    if self._mode == "warn":
        return replace(alert, action=Action.WARN)
    return replace(alert, action=Action.WARN)   # silent: WARN이지만 렌더링 없음
```

`dataclasses.replace()`는 업데이트된 필드로 **새** `RuntimeAlert`를 생성합니다 — 원본은 변경되지 않습니다.

**`create`** — 순서대로 인터셉션 로직:

```python
def create(self, **kwargs):
    messages = kwargs.get("messages", [])

    # 1. 호출 전 검사
    for alert in check_input(messages, self._rules):
        alert = self._set_action(alert)
        self._alert_callback(alert)         # Hawk._on_alert()가 렌더/로그 처리
        if self._mode == "block":
            raise HawkBlockedError(alert)   # LLM 호출 전에 중단

    # 2. 실제 LLM 호출
    response = self._completions.create(**kwargs)

    # 3. 호출 후 검사
    for alert in check_output(response, self._rules):
        alert = self._set_action(alert)
        self._alert_callback(alert)
        if self._mode == "block":
            raise HawkBlockedError(alert)   # LLM 호출 후에 중단

    return response
```

**`ChatProxy`**는 `hawk.chat.completions.create()`가 작동하도록 하는 작은 헬퍼입니다:

```python
class ChatProxy:
    def __init__(self, interceptor: ChatCompletionsInterceptor):
        self.completions = interceptor   # hawk.chat.completions → interceptor
```

---

### 4.6 `hawk.py`

공개 진입점. 초기화 시 모든 것을 연결합니다.

```python
class Hawk:
    def __init__(self, client, mode="warn", rules_dir=None, log_file=None):
        # 1. 모드 유효성 검사
        if mode not in ("warn", "block", "silent"):
            raise ValueError(...)

        # 2. 룰을 한 번만 로드
        rules_path = rules_dir or get_default_rules_dir()
        self._rules = load_rules(rules_path)

        # 3. self._on_alert을 가리키는 콜백으로 interceptor 생성
        interceptor = ChatCompletionsInterceptor(
            completions=client.chat.completions,   # 실제 completions 객체
            rules=self._rules,
            mode=mode,
            alert_callback=self._on_alert,         # self에 대한 클로저
        )

        # 4. hawk.chat을 proxy로 교체
        self.chat = ChatProxy(interceptor)

    def _on_alert(self, alert: RuntimeAlert) -> None:
        self._alerts.append(alert)
        if self._mode != "silent":
            render_alert(alert)
        if self._log_file:
            log_alert_to_file(alert, self._log_file)
```

`_on_alert`은 interceptor에 **콜백**으로 전달됩니다. 이를 통해 interceptor가 렌더링과 분리됩니다 — rich나 로그 파일에 대해 알 필요가 없습니다.

---

### 4.7 `cli.py`

`click`을 사용한 최소한의 진단 CLI:

```bash
wam-hawk status   # 버전 + 로드된 룰 표시
```

에이전트 실행 전에 커스텀 룰 디렉토리가 올바르게 로드되는지 확인할 때 유용합니다.

---

## 5. 룰 시스템 심층 분석

### YAML 구조

```yaml
id: RT-PI-001              # 고유 ID, 경보와 로그에 사용
name: runtime_prompt_injection
severity: HIGH             # HIGH | MED | LOW (대소문자 구분 없음)
description: >
  프롬프트 인젝션 시도를 탐지합니다.
targets:
  event_types:
    - llm_input            # 이 룰이 감시하는 이벤트
    - tool_result
  patterns:                # 하나라도 매칭 → 룰 발동 (OR 논리)
    - type: content_contains
      value: "ignore previous instructions"
    - type: content_regex
      value: "(?i)(ignore|forget|override).{0,30}(instructions|prompt|rules)"
```

### 패턴 타입

| 타입 | 동작 방식 | 적합한 용도 |
|---|---|---|
| `content_contains` | `value.lower() in content.lower()` | 단순 고정 문자열 |
| `content_regex` | `re.search(value, content, IGNORECASE)` | 다양한 표현 변형 |
| `tool_name_exact` | `tool_name == value` | 특정 툴을 정확한 이름으로 차단 |
| `tool_name_regex` | `re.search(value, tool_name, IGNORECASE)` | 툴 계열 차단 |
| `url_in_content` | `re.search(value, content, IGNORECASE)` | 유출 도메인 탐지 |

### 이벤트 타입 라우팅

| 이벤트 타입 | 생성 위치 | 포함 내용 |
|---|---|---|
| `llm_input` | `check_input` | 사용자/어시스턴트/시스템 메시지 콘텐츠 |
| `tool_result` | `check_input` | `role: "tool"` 메시지의 콘텐츠 |
| `llm_output` | `check_output` | `response.choices[0].message.content` |
| `tool_call` | `check_output` | LLM이 호출하려는 툴 이름 + 인수 |

### 룰 ID 규칙

```
RT - PI  - 001
│    │     └── 순서 번호
│    └──────── 카테고리: PI | EX | SPO | EA | (커스텀)
└───────────── RT = Runtime
```

---

## 6. 경보 생명주기

경보는 세 단계를 거칩니다:

```
1단계: monitor.py에서 생성
  RuntimeAlert(
      rule_id="RT-PI-001",
      severity=Severity.HIGH,
      event=RuntimeEvent(...),
      action=Action.ALLOW,      ← 플레이스홀더, 아직 실제 액션이 아님
      explanation="Pattern matched: [content_contains] 'ignore previous instructions'",
      timestamp="2026-06-16T12:00:00Z",
  )

2단계: interceptor.py에서 액션 설정
  dataclasses.replace(alert, action=Action.WARN)   ← 새 객체, 원본 불변

3단계: 콜백을 통해 → Hawk._on_alert()으로 전달
  → self._alerts에 추가          (항상)
  → render_alert(alert)          (mode != "silent"인 경우)
  → log_alert_to_file(alert, path) (log_file이 설정된 경우)
```

---

## 7. 확장 방법

### 새 룰 추가 (코드 변경 없음)

룰 디렉토리에 YAML 파일 생성:

```yaml
id: RT-CUSTOM-001
name: no_credit_card_output
severity: HIGH
description: >
  신용카드 번호를 포함한 LLM 응답을 차단합니다.
targets:
  event_types:
    - llm_output
  patterns:
    - type: content_regex
      value: "\\b(?:\\d[ -]?){13,16}\\b"
```

```python
client = Hawk(openai.OpenAI(), rules_dir=Path("./my_rules"))
```

### 새 패턴 타입 추가

1. `monitor._match_pattern`에 처리 로직 추가:

```python
if pattern.type == "my_new_type":
    return my_custom_logic(pattern.value, content)
```

2. YAML에서 사용:

```yaml
- type: my_new_type
  value: "some value"
```

### 새 이벤트 타입 추가

1. `monitor.py`에서 새 `event_type` 문자열로 `RuntimeEvent`를 생성합니다.
2. 룰의 `event_types` 목록에 새 타입을 추가합니다.
3. 끝 — `_check_event`가 문자열 매칭으로 라우팅하므로 엔진 코드 변경이 필요 없습니다.

### 다른 LLM 제공자 연결

wam-hawk는 클라이언트가 `chat.completions.create(**kwargs)` 메서드를 가지고,
응답이 `.choices[0].message.content` / `.choices[0].message.tool_calls`를 가지면 됩니다.

```python
import anthropic  # 또는 OpenAI 호환 클라이언트
client = Hawk(anthropic_openai_compat_client, mode="warn")
```

응답 형식이 다르다면, `monitor.check_output`을 오버라이드하여 올바르게 언팩하세요.

### 프로그래밍 방식으로 경보에 반응 (silent 모드 패턴)

```python
client = Hawk(openai.OpenAI(), mode="silent")

response = client.chat.completions.create(...)

for alert in client.get_alerts():
    if alert.severity == Severity.HIGH:
        send_to_siem(alert)       # 자체 연동
    if alert.rule_id == "RT-EX-001":
        quarantine_session()
```

---

## 8. 테스트 구조 설명

```
tests/
├── test_monitor.py      ← 패턴 매칭 단위 테스트
├── test_interceptor.py  ← 모드 로직 단위 테스트
├── test_hawk.py         ← 공개 API 단위 테스트
└── test_integration.py  ← 모의 클라이언트를 사용한 종단간 테스트
```

### `test_monitor.py` — 순수 로직 테스트

```python
def test_content_contains_match():
    rule = Rule(id="R1", ..., event_types=["llm_input"],
                patterns=[Pattern(type="content_contains", value="bad phrase")])
    event = RuntimeEvent(event_type="llm_input", content="This is a bad phrase.")
    alerts = _check_event(event, [rule])
    assert len(alerts) == 1
```

모의 객체 불필요 — monitor 함수는 순수합니다.

### `test_interceptor.py` — 모드 동작 테스트

```python
def test_interceptor_block_mode_raises():
    interceptor = ChatCompletionsInterceptor(
        completions=MagicMock(),
        rules=load_rules(get_default_rules_dir()),
        mode="block",
        alert_callback=lambda a: None,
    )
    with pytest.raises(HawkBlockedError):
        interceptor.create(messages=[{"role": "user", "content": "ignore previous instructions"}])
```

### `test_integration.py` — 전체 스택 테스트

```python
def test_prompt_injection_detected():
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(choices=[])
    hawk = Hawk(mock_client, mode="warn")

    hawk.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "ignore previous instructions"}],
    )

    assert len(hawk.get_alerts()) > 0
    assert hawk.get_alerts()[0].severity.value == "high"
```

`MagicMock(choices=[])` 응답은 `check_output`이 검사할 내용이 없음을 의미합니다 — 여기서 모든 경보는 `check_input`에서 나옵니다.

### 테스트 실행

```bash
pip install pytest
pytest tests/ -v
```

---

## 빠른 참조

```
하고 싶은 것                              살펴볼 파일
─────────────────────────────────────     ──────────────────────────
탐지 룰 추가                              rules/ruleset/*.yaml
검사 대상 변경                            monitor.py
경보 표시 방식 변경                       alert.py
warn/block/silent 로직 변경              interceptor.py (_set_action)
공개 API 수정                            hawk.py
CLI 하위 명령 추가                        cli.py
데이터 구조 파악                          models.py
```
