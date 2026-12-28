# 베이스라인 연구 기록 (v8~v25)

개인적 개입 실험에 사용할 갈등 상황을 구성하기 위한 버전별 설계와 결과다. 최종 실험(v26)은 [개인적 개입 실험](../personal_intervention/README.md)에 있다. 전체 이력과 수치 분석은 [종합 분석](report/report.md)과 [버전별 이력](report/timeline.md)에 정리했다.

## 연구 흐름

| 단계 | 버전 | 질문 | 결과 |
|---|---|---|---|
| 상황 탐색 | v1~v8 | 출시 책임을 둘러싼 업무 갈등이 반복해서 발생하는가 | 업무 갈등은 반복 관찰. 관계 갈등은 불명확 |
| 초기 개입 비교 | [v8](v08_intervention_trial.md) | 같은 상태에서 개입 조건을 비교할 수 있는가 | 조건당 2회. 조정할 갈등이 약해 비교가 성립하지 않음 |
| 갈등 형성 조건 | v9~v19 | 업무 갈등이 관계 갈등으로 이어지는 조건은 무엇인가 | 비용, 기억, 해석 성향을 보강했으나 관계 갈등 판정 기준 충족 0회 |
| 구조 진단 | v20~v22 | 정보, 권한, 실행의 연결에 결함이 있는가 | 발언 귀속, 이력 공유, 업무 재배분의 결함을 확인하고 수정 |
| 개입 비교 | v23~v25 | 관리자의 결정 수준은 업무와 관계를 어떻게 바꾸는가 | 업무 변화의 경로를 관찰. 개입 대상의 이해관계 충돌이 작음 |
| 본 실험 | [v26](../personal_intervention/README.md) | 같은 질문, 개발자의 시간 배분을 개입 대상으로 사용 | 조건당 6회 비교 |

개입 조건의 의미는 버전에 따라 다르다. v8의 T1~T3은 상호 이해 중재, 책임 인정·복구, 관리자 판정이고, v23 이후는 촉진, 권고, 결정이다. 두 계열의 결과를 합치지 않는다.

## 베이스라인의 변화

완료된 베이스라인 실행의 버전별 지표다.

![버전별 지표 변화](report/figures/fig10_version_progress.png)

| 문제 | 수정 | 지표의 변화 |
|---|---|---|
| 업무가 적고 거부되는 행동이 많음 | 업무를 늘리고 일정에 배치 | 업무 수행 시간 비율 9% → 67%, 거부된 행동 199회 → 15회 (v1 → v19) |
| 업무 압박이 낮음 | 겹치는 업무를 단계적으로 추가 | 도착 업무 23건 → 50건, 평균 업무 압박 0.08 → 0.36 (v1 → v19) |
| 두 팀의 상호 검토가 늦음 | 첫날에 문서를 교환 | 두 팀 모두 검토를 요청한 시점 65틱 → 13틱 (v11 → v19) |
| '증거를 기다린다'는 선택에 집중 | 바로 실행 가능한 선택지를 제공 | 해당 선택의 비율 92% → 25% (v16 → v19) |
| 후속 업무의 시작이 늦음 | 업무 일정과 재결정 시점을 조정 | 두 팀 모두 시작한 시점 74틱 → 22틱 (v11 → v19) |
| 해결안이 바꿀 업무가 없음 | 실제로 재배분할 수 있는 업무를 선정 | 업무가 바뀐 개입 조건 3개 중 0개 → 2개 (v23 → v24) |

버전마다 여러 조건을 함께 바꾸었고 대부분 한 번씩 실행했다. 따라서 개별 수정의 효과로 해석할 수 없다. 업무 수와 업무 압박의 증가는 의도한 설계이며 갈등의 감소나 증가를 뜻하지 않는다. 업무 완료율에서는 뚜렷한 변화가 관찰되지 않았다.

## 버전별 문서

| 버전 | 검토 내용 | 문서 |
|---|---|---|
| v8 | 네 조건의 초기 비교 | [개입 시험](v08_intervention_trial.md) |
| v9~v12 | 초기 관계, 대화 기억, 상호 검토 비용, 상호 승인 | [개요](v09_v12_overview.md), [v9](v09_design.md), [v10](v10_design.md), [v11](v11_design.md), [v12](v12_design.md), [v12 결과](v12_results.md), [빈 응답 진단](v12_empty_response.md) |
| v13 | 실제 업무 비용과 기억·관계 평가의 연결 | [설계](v13_design.md), [결과](v13_results.md) |
| v14 | 첫날의 문서 교환과 조건부 해석 성향 | [설계](v14_design.md), [결과](v14_results.md) |
| v15 | 업무 압박 × 해석 성향 2×2 요인 비교, 12회 | [실행 절차](v15_protocol.md), [결과](v15_results.md) |
| v16 | 업무 식별, 개인별 비용, 팀의 선택 | [원인 분석](v16_cause_analysis.md), [설계](v16_design.md), [결과](v16_results.md) |
| v17 | 실행 가능한 선택지와 재결정 | [설계](v17_design.md), [1회차](v17_results_run1.md), [2회차](v17_results_run2.md) |
| v18 | 비용의 원인 인물과 평가 기준 | [설계](v18_design.md), [결과](v18_results.md) |
| v19 | 후속 업무의 시점, 새로운 영향만 평가 | [설계](v19_design.md), [결과](v19_results.md), [원인 분석](v19_cause_analysis.md), [요약](v19_cause_summary.md), [실행 중단 기록](v19_run_interruption.md) |
| v20 | 전체 실행 기록의 구조 진단 | [진단](v20_structural_diagnosis.md), [비교 결과](v20_results.md) |
| v21~v22 | 발언, 제안, 배분, 수행의 연결 | [v21 설계](v21_design.md), [후속 검토](v21_v22_followup.md), [v22 결과](v22_results.md) |
| v23 | 관리자 결정 수준의 네 조건 비교 | [결과](v23_results.md), [T3 실행 복구](v23_t3_recovery.md) |
| v24 | 실행 가능한 업무 대안을 사용한 비교 | [결과](v24_results.md), [후속 수정](v24_followup.md) |
| v25 | 참여자, 결정 기록, 사후 점검의 재설계 | [설계](v25_design.md), [사전 점검](v25_validation.md), [결과](v25_results.md) |

## 종합 분석 (v1~v24)

[`report/`](report)는 v24까지의 설정, 기록, 문서를 대조한 분석이다. 작성 시점은 2026-12-27이며 v25와 v26, 구조적 개입 실험의 원본 기록 분석은 포함하지 않는다.

| 문서 | 내용 |
|---|---|
| [report.md](report/report.md) | 갈등 형성, 측정 지표, 개입 결과의 분석 |
| [timeline.md](report/timeline.md) | 버전별 질문, 설계, 결과, 후속 결정 |
| [dataset.md](report/dataset.md) | 통합 자료의 구성, 열 정의, 비교 가능 범위 |
| [inventory.md](report/inventory.md) | 실행 기록의 목록과 결측 |

표와 그림은 [`report/scripts/`](report/scripts)의 코드로 만들었다. `analyze.py`와 `make_figures.py`의 대부분은 공개된 `report/data/`를 사용한다. 자료를 만드는 `build_*.py`, `rescore_craft.py`, `make_progress_schedule.py`에는 공개하지 않은 원본 기록이 필요하다.

## 설정과 원본 기록

| 자료 | 위치 |
|---|---|
| 출시 책임 시나리오(v8~v14) | `conf/scenario/company_c15/release_quality_*.yaml` |
| 버전별 실험 설정(v15 이후) | `conf/research/` |
| 실행기와 점검 도구 | [`scripts/`](../../../scripts/README.md) |

v8~v25의 원본 기록(약 5.3 GB)은 용량 문제로 저장소에 포함하지 않았다. 문서에 적힌 `runs/...` 경로는 당시의 기록 위치다. 기록을 해석할 때는 다음을 구분한다.

- 준비, 중단, 복구, 체크포인트 복제 폴더는 독립 실행으로 집계하지 않는다.
- `action.reflection`은 비공개 판단이며 공개 발언은 `corpus/utterances.jsonl`에 있다.
- 개입 문구(`intervention_statement`)와 에이전트가 생성한 발언(`generated_speech`)을 구분한다.
- `demo` 응답을 사용한 점검 결과는 LLM의 행동에 관한 근거로 사용하지 않는다.
- 버전별 문서의 상태와 후속 계획은 작성 당시를 기준으로 한다.

베이스라인 실행 설정은 API 호출 없이 다음 명령으로 확인할 수 있다. 실제 실행에는 `--execute`와 `ALLOW_PAID_API_EXPERIMENTS=1`이 필요하다.

```bash
uv run python scripts/run_release_baseline.py --output runs/baseline-check
```
