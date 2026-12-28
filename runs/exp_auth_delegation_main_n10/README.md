# 실험 1. 구조적 개입: 결재 권한의 배분

조건당 10회, 모두 30회입니다. 조건은 S(단일 결재자), D(범위별 위임), M(교차 위임)입니다.

| 파일 | 내용 |
|---|---|
| [results.md](results.md) | 조건별 평균과 쌍별 양측 검정 전체 |
| [metrics.csv](metrics.csv) | 실행별 지표 |
| [tests.csv](tests.csv) | 검정 결과 원자료 |
| [analyze_two_sided.py](analyze_two_sided.py) | 로그에서 위 세 파일을 만드는 코드 |
| [재분석 폴더](../../docs/research/보강분석_20261228/실험1) | 반려율, 같은 업무끼리의 비교, 관계 변화를 나눈 탐색 분석의 계획, 코드, 결과 |

조건별 폴더에 원본 실행 기록(약 110 MB)이 있습니다. 저장소 최상위에서 아래 명령을 실행하면 같은 표가 나옵니다.

```bash
uv sync --extra analysis
uv run --no-sync python runs/exp_auth_delegation_main_n10/analyze_two_sided.py
```

2026-12-28에 원본 로그로 다시 실행해 세 파일이 모두 똑같이 나오는 것을 확인했습니다.

- 모든 실행의 모델은 `gpt-6-luna`이고, 세 조건이 같은 시드 10개를 씁니다.
- 실행 도중 코드 커밋이 세 번 바뀌었지만 바뀐 것은 실행기와 문서뿐이고, 에이전트와 환경 코드는 같습니다.
- 원본 `summary.json`의 `DRY RUN` 표시는 실행기가 모든 회사 실행에 붙이는 이름입니다. 실제 모델을 호출한 실행입니다.
