# 실험 2. 개인적 개입: 관리자의 결정 수준

조건당 6회, 모두 24회입니다. 조건은 C0(무개입), T1(촉진), T2(권고), T3(결정)입니다.

| 파일 | 내용 |
|---|---|
| [analysis_plan.json](analysis_plan.json) | 본 실행 전에 고정한 분석 계획 (2026-12-28 03:16) |
| [통계_결과.json](통계_결과.json), [stats.py](stats.py) | 미리 정한 검정의 결과와 코드 (주 분석 p = .002) |
| [통계_민감도.json](통계_민감도.json), [sensitivity.py](sensitivity.py) | 같은 회차 안에서만 비교하는 더 엄격한 검정과 코드 (주 지표 p = .031). 미리 정한 주 분석이 아니라 결과를 본 뒤 추가. 코드는 저장된 값을 다시 계산하려고 나중에 작성 |
| [전체_지표.csv](전체_지표.csv) | 실행별 지표. 본 실행 전의 버전도 포함 |
| [실행별_보고서.md](실행별_보고서.md) | 실행마다 결정, 업무, 관계, 설문, 대화 원문 |
| [analysis_plan_t3k.json](analysis_plan_t3k.json), [통계_원인분리.json](통계_원인분리.json) | 관리자가 현행 유지를 정하는 추가 조건. 탐색용이며 6회 중 4회만 완료 |
| [report.py](report.py), [uniform_table.py](uniform_table.py), [t3k_stats.py](t3k_stats.py) | 원본 로그에서 지표, 보고서, 추가 조건의 통계를 만드는 코드. 원본 로그는 올리지 않아 여기서는 돌릴 수 없음 |
| [power.py](power.py) | 실행 횟수를 정한 검정력 모의실험 |

계획에 적힌 개입 코드의 지문(SHA-256)은 커밋 `67d7e64`(지금 해시는 [대조표](../commit_hash_map.md))의 `intervention_v26.py`와 같습니다. 그 뒤 바뀐 것은 추가 조건(T3K)뿐입니다.
