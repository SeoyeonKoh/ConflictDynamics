# 통합 실험 데이터셋

`runs/`를 읽기 전용으로 읽어 만든 표다. 만드는 코드는 [scripts](scripts)에 있다.

## 표 구성

| 파일 | 한 행의 의미 | 용도 |
|---|---|---|
| [runs.csv](data/runs.csv) | 실행 1회 (117행) | 중심 표. 설정, 상태, 비용, 주요 지표 |
| [stress_timeline.csv](data/stress_timeline.csv) | 실행 × 틱 | 평균과 두 리드의 업무 압박 지수 |
| [agents.csv](data/agents.csv) | 실행 × 에이전트 | 작업, 휴식, 발언, 종료 업무 압박 지수 |
| [appraisals.csv.gz](data/appraisals.csv.gz) | 만남 뒤 한 사람이 상대를 평가한 1건 | 점수와 이유 원문 |
| [relation_changes.csv](data/relation_changes.csv) | 관계값 변화 1건 | `cause` 열로 규칙과 LLM 평가 구분 |
| [document_returns.csv](data/document_returns.csv) | 상호 검토 문서 1개 (v11~v19) | 반려, 재작업, 작성자의 관계 변화 |
| [task_events.csv](data/task_events.csv) | 상호 검토 업무의 상태 변화 | 도착·검토·반려·승인 시점 |
| [refused_actions.csv](data/refused_actions.csv) | 실행 × 거절 사유 | 엔진이 막은 행동 |
| [craft_scores.csv](data/craft_scores.csv) | 공개 발언 1건 | 같은 방법으로 다시 계산한 CRAFT 점수 |
| [parameters_changed.csv](data/parameters_changed.csv) | 설정 항목 1개 | 버전 간 달라진 96개 항목 |
| [parameters_all.csv](data/parameters_all.csv) | 설정 항목 1개 | 비교 가능한 258개 항목 전체 |
| [external_runs.csv](data/external_runs.csv) | 원시 로그가 없는 실험 | 문서 수치만 |

## `runs.csv` 주요 열

| 열 | 정의 |
|---|---|
| `phase` | A 시나리오 탐색(v1~v8) / B 1차 개입 / C 관계 갈등 형성(v9~v19) / D 구조 진단(v20~v22) / E 2차 개입(v23~v24) |
| `run_type`, `real_llm` | 실행 구분. 집계 전에 실행 구분에 따라 선별해야 함 |
| `first_new_tick`, `new_ticks` | 분기 실행에서 새로 생성된 구간. 복사된 이전 이력은 집계에서 제외 |
| `total_tokens` | 입력 + 출력 + 임베딩 |
| `accepted_work_ticks`, `work_share` | 실제로 수락된 작업 행동 수와 전체 활동 중 비율 |
| `engine_refused_actions` | 엔진이 거절한 행동. **사람 사이의 거절이 아님** |
| `document_returns`, `revision_work_ticks` | 상호 검토 문서 반려 수, 반려 뒤 작업 틱 |
| `completion_pct_excl_prior` | 시작 전에 끝난 업무를 뺀 완료율 |
| `rel_planning_to_eng_end` | 기획 리드가 개발 리드를 보는 관계값(종료). 반대 방향 열도 있음 |
| `stress_mean_end` | 10명 평균 업무 압박 지수(종료). 0~1 |
| `appraisals_pos/zero/neg` | LLM이 매긴 평가의 부호별 건수 |
| `craft_max`, `craft_over_threshold_n` | 최대 점수, 임계값 0.570617 초과 발언 수 |
| `public_conflict_gate` | 당시 남긴 갈등 기준 판정 |

빈칸은 **측정하지 않았거나 자료가 없다**는 뜻이다. 0과 다르다.

## 지표의 계산 방식

코드에서 확인한 계산 방식은 다음과 같다([state.py](../../../../src/conflict_sim/agent/state.py), [models.py](../../../../src/conflict_sim/models.py)).

- **관계값** 변화 = 0.1 × 상대에 대한 평가 점수 − 0.15 × (거절·반려·무응답이 있었는지). 여러 사람 앞이면 1.5배.
- **업무 압박 지수**는 마감, 지연, 밀린 요청, 작업, 평가의 정해진 압박값과 LLM이 매긴 각성도로 오른다. 압박 항의 합이 0인 틱에는 0.02 감소하고, 휴게 장소에서 쉰 틱에는 0.06이 추가로 감소한다.
- 따라서 두 값은 관찰한 심리가 아니라 **연구자가 정한 규칙과 LLM 평가를 합친 상태값**이다. 사람의 심리 척도로 검증하지 않았다.

## 비교할 수 없는 조합

| 조합 | 이유 |
|---|---|
| v1~v5와 v7 이후의 관계값·평가 | v7부터 평가 방식이 `listener`에서 `llm`으로 바뀜 |
| v17 이전과 v18·v19의 평가 비율 | 평가 지침이 바뀌어 긍정 비율이 급변 |
| 환불 시나리오와 출시 준비 시나리오 | 업무 수 21개 대 41개 이상 |
| 3일 완주와 v20~v24 구간 실행 | 관찰 길이가 12~20틱 |
| v11 이전과 이후의 업무 완료율 | 업무 총수와 종류가 다름(41 → 45~51) |
| 12/19 개입의 T1/T2/T3와 v23·v24의 T1/T2/T3 | 이름만 같고 처치가 다름 |
| 복구 사본과 독립 실행 | 같은 발언이 복사돼 있음 |

## 검증 결과

| 검사 | 결과 |
|---|---|
| CRAFT 재채점과 기존 저장 점수 | 19회 모두 차이 0 |
| 완주 baseline 38회의 업무 수·완료 수·업무 압박 지수와 `conflict_sim.run_summary` | 수정 후 일치 |
| 완주 출시 baseline 33회의 공개 발언 합 | 1,599건, v21 전수조사와 일치 |
| v24 완료 틱, 관계, 업무 압박 지수, 토큰 | 기존 최종 보고서와 일치 |

작성 과정에서 두 가지 집계 오류를 수정했다. v16 이후의 업무 총수에 선택되지 않은 조건부 업무 8~9개가 포함된 오류와, 휴식 활동의 이름을 잘못 읽어 0으로 집계한 오류이다.

과거 문서의 평가 총계(긍정 1,237 / 중립 4,672 / 부정 60)와 이 데이터셋(1,231 / 4,671 / 55)은 조금 다르다. 여기서는 v7~v19 완주본 29회의 "특정 인물에 대한 평가"만 세었다.
