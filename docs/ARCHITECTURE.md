# 시스템 구조

회사 시뮬레이션의 구조, 틱의 처리 순서, 재현 방식, 코드 구성을 설명한다. 명령과 옵션은 [시뮬레이터 사용 설명서](engine_manual.md), 뷰어의 메시지 형식은 [viz/README](../viz/README.md)에 있다. 개발 단계별 설계 결정의 상세 기록은 [엔진 설계 노트](archive/engine_design_notes.md)와 [회사 모형 확장 계획](archive/company_world_design.md)에 보관한다.

## 1. 전체 흐름

```text
conf/*.yaml ──> 설정 검증(Pydantic) ──> Loop
                                        │  틱마다 View 구성 → 에이전트 판단 → 환경에 적용
                     ┌──────────────────┼──────────────────┐
                 agent/             environment/       conversation.py
          기억·성찰·계획·상태       장소·업무·권한        대화 세션
                     └──────────────────┼──────────────────┘
                                        ▼
          events.jsonl · memory.sqlite · frames.jsonl · inspect.jsonl · tape.sqlite · corpus/
                                        ▼
                    run_summary(지표) · score(CRAFT) · viz(재생)
```

에이전트는 읽기 전용 `View`를 받아 `Action`을 반환하고, `Loop`가 이를 `Environment.apply`에 전달한다. 행동의 유효성은 환경에서만 판정한다. 거부된 행동은 이유와 함께 반환되며 같은 틱에서 최대 두 번 다시 선택한다.

## 2. 에이전트

에이전트의 구성은 Generative Agents(Park et al., 2023)의 기억·성찰·계획(Memory–Reflection–Planning)을 바탕으로 한다. 여기에 관계값과 업무 압박 지수를 추가했다.

### 2.1 기억

관찰, 발화, 행동, 계획, 성찰을 변경할 수 없는 `MemoryRecord`로 저장한다. 각 기록에는 중요도(1~10), 정서가(−1~1), 관련 인물, 틱이 있다. 검색 점수는 다음 세 항을 각각 최소–최대 정규화해 더한 값이며 상위 `top_k`(기본 10)개를 사용한다.

| 항 | 계산 |
|---|---|
| 최신성 | `0.995 ^ (현재 틱 − 마지막 접근 틱)` |
| 중요도 | 기록의 중요도 |
| 관련성 | 질의와 기록 임베딩의 코사인 유사도 |

기분 일치 회상 항(`alpha_mood`)은 기본값이 0이며 두 실험 모두 사용하지 않는다.

### 2.2 성찰

- 성찰을 제외한 기록의 누적 중요도가 `reflect_threshold`에 도달하면 질문을 만들고, 질문별로 기억을 검색해 근거 기록의 ID를 포함한 해석을 저장한다. 설정의 기본값은 150이며, 회사 실행은 `company_runtime.py`에서 400으로 지정한다. 두 실험 모두 400을 사용했다.
- 특정 인물에 관한 정서가의 누적값이 `relation_reflect_threshold`(−30) 이하가 되면 해당 관계에 대한 성찰을 별도로 수행한다.

### 2.3 계획과 행동

출근 틱에 하루 계획을 세운다. 계획된 구간은 추가 호출 없이 수행하고, 메시지 수신, 행동 거부, 선행 업무 지연, 계획 소진이 발생하면 LLM이 행동을 다시 선택한다. 담당 업무가 바뀌거나 오후가 시작되면 남은 일정을 다시 세운다.

행동은 18종이다. 이동·업무·휴식·식사·퇴근, 대화(대면, 메시지, 실시간 채팅, 전언), 업무 조정(배정, 요청, 도움, 도움 요청, 보고, 배분 제안), 결재(승인, 반려), 평가로 구분된다. 정의는 [`models.py`](../src/conflict_sim/models.py)의 `ActionKind`에 있다.

### 2.4 관계값과 업무 압박 지수

| 상태 | 갱신 규칙 | 기본값 |
|---|---|---|
| 관계값 (−1~1) | `w_valence × 상대에 대한 평가 − w_structural × [거절·반려·무응답 발생]` | 0.1, 0.15 |
| 공개 상황 | 여러 사람 앞에서 발생한 변화에 `public_mult`를 곱함 | 1.5 |
| 업무 압박 지수의 증가 (틱마다) | 압박 항의 합이 0보다 크면 `min(합, p_max) × (1 − 현재값)`만큼 증가 | `p_max` 0.04 |
| 업무 압박 지수의 감소 (틱마다) | 압박 항의 합이 0인 틱에만 `stress_decay`만큼 감소 | 0.02 |
| 휴식에 따른 회복 | 탕비실, 식당, 로비에서 휴식한 틱에는 위의 증감과 별도로 `break_recovery`만큼 추가 감소 | 0 (회사 실행 0.06) |
| 대화에 따른 증가 | 대화가 끝날 때 `w_arousal × 상대 발언의 각성도 합 + w_structural × 거절 횟수`를 같은 방식(`1 − 현재값`)으로 반영 | 0.1, 0.15 |
| 평가에 따른 증가 | 평가를 받을 때 `p_evaluated × (1 − 평점)`을 같은 방식으로 반영 | 0.2 |

틱마다 합산하는 압박 항은 다음과 같다. 업무를 수행했거나 마감을 지킬 수 없는 업무가 있는 틱에는 합이 0보다 크므로 지수가 감소하지 않는다. 구현은 [`agent/state.py`](../src/conflict_sim/agent/state.py)의 `end_tick`과 [`agent/agent.py`](../src/conflict_sim/agent/agent.py)에 있다.

| 항 | 조건 | 기본값 |
|---|---|---|
| `p_work` | 이번 틱에 업무를 수행함 | 0.02 |
| `p_due` | 남은 작업량이 마감까지의 시간보다 많은 업무마다 | 0.02 |
| `p_overdue` | 마감이 지난 업무마다 | 0.03 |
| `p_blocked` | 선행 조건 때문에 진행할 수 없고 남은 작업량이 마감까지의 시간보다 많은 업무마다 | 0.01 |
| `p_inbox` | 수신함의 메시지가 3건 이상 | 0.01 |
| `p_evaluation_season` | 평가 기간 | 0.005 |

대화가 끝나면 `relation_appraisal`에 따라 관계 평가를 수행한다. `llm`은 참여자가 상대를 평가하고 이유를 기억에 남기며, `listener`는 추가 호출 없이 대화 중의 판단값을 사용한다. 구조적 개입 실험은 `listener`, 개인적 개입 실험은 `llm`을 사용했다.

관계값과 업무 압박 지수는 설정한 규칙과 LLM의 평가를 결합한 값이다. 결과를 해석할 때는 [규칙의 기여를 분리](research/structural_intervention/reanalysis/report.md)해야 한다.

### 2.5 페르소나와 정보 범위

페르소나는 직무, 직급, 업무 방식, 의사소통 방식(DISC)을 기술한다. 에이전트의 입력에는 본인이 관찰했거나 전달받은 정보만 포함하며, 다른 업무의 내부 상태와 측정 지표는 포함하지 않는다. `prompt_style: human`은 업무 ID 대신 이름과 서술형 상황을 제공하고, 한국어(`human_ko.py`)와 영어(`human_en.py`) 문안을 사용한다.

## 3. 회사 환경

| 모듈 | 담당 |
|---|---|
| [`environment/office.py`](../src/conflict_sim/environment/office.py) | 장소, 수용 인원, 이동, 같은 공간에 있는 사람 |
| [`environment/org.py`](../src/conflict_sim/environment/org.py) | 업무, 선행 관계, 마감, 배정, 결재 권한, 반려와 재작업 |
| [`environment/__init__.py`](../src/conflict_sim/environment/__init__.py) | 행동의 유효성 판정과 적용, 에이전트별 `View` 생성 |
| [`company.py`](../src/conflict_sim/company.py), [`company_runtime.py`](../src/conflict_sim/company_runtime.py) | 회사 프리셋과 시나리오의 검증, 실행 설정으로의 변환 |

업무는 착수, 검토, 승인 또는 반려의 상태를 거친다. 결재자는 업무 범위(scope)의 권한 보유자 가운데 담당자와 주요 작업자를 제외해 정한다. 남는 결재자가 없거나 반려가 두 번 누적되면 담당자의 상위 관리자가 결재자에 추가된다. 구조적 개입 실험은 이 권한 배치를 조작한다.

## 4. 시뮬레이션 엔진

### 4.1 틱의 처리 순서

1틱은 15분이다. `loop.py`가 다음 순서로 처리한다.

1. 근무 단계(출근, 오전, 점심, 오후, 마감, 야근)가 바뀌면 진행 중인 대화를 종료한다.
2. 이전 틱에 보낸 메시지를 수신함으로 옮기고 업무와 자원의 상태를 갱신한다.
3. 출근 틱에는 계획을 생성한다.
4. 에이전트별 `View`를 만들고 관찰과 행동 판단을 수행한다.
5. 대화를 먼저, 나머지 행동을 다음에 설정된 순서로 적용한다.
6. 열린 대화 세션을 진행하고 종료된 세션의 결과를 상태에 반영한다.
7. 업무 압박 지수와 기분을 갱신하고 성찰 조건을 확인한다.
8. 새 기억의 임베딩을 한 번에 계산하고 틱의 기록을 저장한다.

### 4.2 대화 세션

대화는 `conversation.py`의 `Session`이 관리한다. 참여자는 발화 의사(`urge`)와 응답 대상을 판단한 뒤 발언을 생성한다.

| 순서 규칙 | 동작 |
|---|---|
| `bidding` | 같은 대화 상태에서 발화 의사가 가장 높은 1명을 선택 |
| `event_driven` | 직접적인 답글이나 호명을 받은 참여자가 반응 |
| `round_robin`, `random` | 고정 순서 또는 무작위 순서로 모두 평가 |

### 4.3 병렬 실행

`workers`가 2 이상이면 같은 틱의 독립적인 판단을 스레드에서 동시에 생성한다. 판단은 틱 시작 시점의 상태만 사용하고 적용은 순차적으로 수행하므로 실행 순서가 결과에 영향을 주지 않는다. `tests/test_loop.py`가 규칙 기반 응답에서 병렬 실행과 순차 실행의 일치를 검증한다.

`conflict-company-experiment`는 여러 조건과 회차를 한 프로세스에서 교차 순서로 실행한다. `SharedRateGate`가 전체 실행의 API 동시 호출 수를 제한하며, 분당 한도 오류가 발생하면 모든 실행이 함께 대기한다.

## 5. 재현과 분기

| 방식 | 저장 내용 | 용도 |
|---|---|---|
| 응답 기록(`tape.sqlite`) | 모든 LLM 응답과 임베딩, 요청 해시 | 틱 0부터 재생한 뒤 중단된 틱에서 재개 |
| 일 단위 체크포인트 | 난수 상태, 환경, 에이전트, 대화 스레드 | 응답 기록이 없는 실행의 재개 |
| 분기용 체크포인트 | 특정 틱의 전체 상태와 해시 | 같은 상태를 여러 개입 조건에 복제 |

- `random_seed`는 엔진의 순서와 확률 추첨만 고정한다. 실제 LLM 응답은 비결정적이다.
- 재개된 실행은 저장된 모델과 프롬프트를 사용한다. 토큰 상한, 병렬 수, 처리 등급만 새로 지정할 수 있다.
- 분기 실행은 네 조건의 시작 상태 해시가 같은지 검사한다. 개인적 개입 실험의 분기는 [`intervention_v26.py`](../src/conflict_sim/intervention_v26.py)와 [`run_v26.py`](../scripts/run_v26.py)에 구현했다.

## 6. LLM 호출과 비용 관리

### 6.1 백엔드

`llm.py`의 `LanguageModel` 프로토콜은 `complete`와 `embed` 두 기능을 정의한다.

| 백엔드 | 특징 |
|---|---|
| `demo` | 규칙 기반 응답. API 키가 필요 없으며 기능 검증에만 사용 |
| `openai` | Chat Completions와 Embeddings API. JSON 스키마로 응답 형식을 제한 |
| `claude` | Claude Agent SDK. 임베딩은 로컬 모델 또는 OpenAI 사용 |

API 오류, 형식 오류, 잘린 응답은 침묵으로 기록하지 않는다. 회사 실행은 원인을 `paused.json`에 남기고 중단한다.

### 6.2 캐싱

| 대상 | 방식 |
|---|---|
| 프롬프트 접두부 | 전체 공통 지시문과 구성원 명단, 호출별 지시문, 페르소나, 틱별 상황의 순서로 배치. 앞부분이 같은 요청은 제공자의 접두부 캐시를 사용 |
| 임베딩 | `EmbedCache`가 모델과 원문의 SHA-256을 키로 SQLite에 저장. 실험 실행기는 기억 검색용 질의에만 적용 |
| 생성 응답 | 캐싱하지 않음. 같은 입력의 반복 실행이 하나의 결과로 합쳐지는 것을 방지 |

측정 결과는 [비용 조사](research/efficiency/cost_investigation.md)와 [검색 캐시](research/efficiency/retrieval_cache.md)에 있다.

### 6.3 토큰 예산

`max_total_tokens`는 보고된 입력·출력·임베딩 토큰의 합이 상한에 도달하면 다음 호출을 차단한다. 응답 후에 사용량을 확인하므로 진행 중인 호출만큼 초과할 수 있다. 기본값은 100,000이며 10명·하루 실험에는 3,000,000을 사용했다. 유료 실행기는 `ALLOW_PAID_API_EXPERIMENTS=1`을 추가로 요구한다.

OpenAI 호출은 기본적으로 Flex 처리를 사용한다. 용량 부족과 분당 한도 초과를 구분해 대기하며, `flex_fallback=false`는 표준 처리로의 전환을 막는다.

## 7. 실행 기록과 측정

| 파일 | 내용 |
|---|---|
| `events.jsonl` | 행동, 판단, 업무 상태, 관계 변화, 거부 |
| `memory.sqlite` | 기억, 임베딩, 검색 이력 |
| `frames.jsonl`, `inspect.jsonl` | 뷰어 재생용 틱별 상태와 에이전트 패널 |
| `manifest.json`, `resolved_config.json` | 상태, 시드, 커밋, 모델, 적용된 설정 전체 |
| `llm_audit.jsonl` | 호출별 토큰, 응답 상태, 오류 |
| `corpus/` | 세션별 ConvoKit 형식 대화 |
| `summary.json` | 업무, 관계값, 업무 압박 지수의 최종 상태 |

- `run_summary.py`는 업무, 유휴 원인, 업무 압박 지수, 관계 지표를 계산한다.
- `score.py`는 완료된 대화에 CRAFT를 적용한다. CRAFT 값은 대화가 인신공격으로 이어질 가능성의 예측값이며 갈등 강도의 측정값으로 사용하지 않는다.
- 측정 결과는 에이전트에게 전달하지 않는다.

뷰어(`viz/`)는 Vite, TypeScript, Phaser로 구현했다. `conflict-server`가 실행 목록과 기록을 제공하고, 실시간 실행은 WebSocket으로 전송한다. 재생과 실시간 보기는 같은 메시지 형식을 사용한다.

## 8. 코드 구성

| 경로 (`src/conflict_sim/`) | 역할 |
|---|---|
| `models.py` | 변경 불가능한 입출력 스키마 |
| `agent/` | 판단, 기억, 상태, 프롬프트 문안 |
| `environment/` | 사무실, 조직, 행동 적용 |
| `conversation.py`, `loop.py`, `operations.py` | 대화 세션, 틱 반복, 주간 업무 규칙 |
| `llm.py`, `claude_backend.py`, `local_embed.py`, `tape.py` | 모델 백엔드, 임베딩, 응답 기록 |
| `storage.py`, `frames.py`, `stream.py`, `server.py`, `live.py` | 저장, 뷰어 메시지, 실시간 전송 |
| `cli.py`, `experiment.py`, `runs.py` | 단일 실행, 실험 배치, 실행 목록 |
| `intervention_*.py`, `historical_checkpoint.py` | 상태 분기와 개입 조건. `intervention_v26.py`가 본 실험의 구현 |
| `nightly.py`, `nightly_design.py`, `local_decisions.py` | v15 이후 베이스라인의 반복 실행, 토큰 예산, 업무 선택 |
| `run_summary.py`, `score.py`, `usage_audit.py` | 지표, CRAFT, 토큰 사용량 |
| `probe.py`, `interview.py`, `generator.py`, `scenario_draft.py`, `translation.py` | 단일 판단 검증, 사후 인터뷰, 시나리오 생성과 번역 |
| `cga.py`, `dashboard.py`, `settings.py` | 초기 위키 토론 시뮬레이션의 시드 추출과 화면 |

`nightly.py`를 포함한 일부 이름은 실험 당시의 명칭이다. 실행 기록과 분석 계획이 참조하므로 유지한다.

## 9. 구조 제약

- `environment/`와 `agent/`는 서로 import하지 않는다. 공유 타입은 `models.py`에 둔다.
- 에이전트의 상태는 `agent/` 안에서만 변경한다.
- `conversation.py`와 `agent/`는 `storage.py`를 import하지 않으며 파일 쓰기는 `loop.py`가 담당한다.
- `score.py`는 패키지의 다른 모듈을 import하지 않는다.

[`tests/test_architecture.py`](../tests/test_architecture.py)가 import 규칙을 검사한다.
