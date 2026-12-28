# 개인적 개입 실험: 관리자 의사결정 방식

두 리드가 우선순위를 두고 의견을 달리하는 업무 갈등 상황에서, 관리자의 개입 방식에 따라 업무 진행과 관계가 어떻게 달라지는지 비교한 실험이다. 이미 형성된 관계 갈등을 해소하는 효과는 다루지 않는다. 개입 전 베이스라인에서 확인된 것은 업무 갈등이며, v9~v19에서 검토한 실행 가운데 관계 갈등의 판정 기준을 충족한 실행은 없다([베이스라인 연구 기록](../baseline/README.md)). 조건은 C0(무개입), T1(촉진), T2(권고), T3(결정)이며 조건당 6회, 모두 24회 실행했다. 설계와 결과의 요약은 [프로젝트 README](../../../README.md#33-개인적-개입-실험)에 있다.

## 자료

| 구분 | 파일 | 내용 |
|---|---|---|
| 계획 | [analysis_plan.json](analysis_plan.json) | 본 실행 전에 고정한 분석 계획 (2026-12-28 03:16 KST) |
| | [power.py](power.py) | 반복 수를 정한 검정력 모의실험 |
| 사전 지정 분석 | [stats.py](stats.py), [statistics.json](statistics.json) | 계획에 지정한 순열검정. 주 분석 p = .002 |
| 사후 분석 | [sensitivity.py](sensitivity.py), [sensitivity.json](sensitivity.json) | 같은 회차 안에서 비교한 짝지은 검정. 주 지표 p = .031 |
| | [reanalysis/](reanalysis/report.md) | 처치의 구성, 회차의 독립성, 리드별 차이, 평가 이유의 분석 |
| 실행 자료 | [metrics.csv](metrics.csv) | 실행별 지표. 본 실험 이전 버전 포함 |
| | [run_reports.md](run_reports.md) | 실행별 결정, 업무, 관계, 설문, 대화 원문 |
| 추가 조건 | [analysis_plan_t3k.json](analysis_plan_t3k.json), [t3k_statistics.json](t3k_statistics.json) | 관리자가 현행 유지를 결정하는 조건(T3K). 탐색 목적이며 6회 중 4회 완료 |
| 자료 생성 | [report.py](report.py), [uniform_table.py](uniform_table.py), [t3k_stats.py](t3k_stats.py) | 원본 기록에서 지표, 보고서, 추가 조건의 통계를 만드는 코드. 공개하지 않은 원본 기록이 필요 |

## 통계 재계산

```bash
uv sync --extra analysis
uv run --no-sync python docs/research/personal_intervention/stats.py docs/research/personal_intervention/analysis_plan.json
uv run --no-sync python docs/research/personal_intervention/sensitivity.py
```

## 개입 코드의 확인

분석 계획에 기록된 SHA-256은 커밋 `67d7e64`(현재 해시는 [대조표](../commit_hash_map.md) 참고)의 `intervention_v26.py`와 일치한다. 이후의 변경은 추가 조건(T3K)에 한정된다. `analysis_plan_t3k.json`의 `intervention_sha256`은 현재 파일과 일치한다. 같은 계획의 `analysis_sha256`은 저장소 이력에 있는 `t3k_stats.py`의 어느 버전과도 일치하지 않으므로, 추가 조건의 통계 코드가 고정 이후 변경되지 않았는지는 확인할 수 없다. `stats.py`는 폴더 정리에 따라 입출력 파일 이름만 변경했으며, 다시 계산한 결과는 저장된 값과 일치한다.
