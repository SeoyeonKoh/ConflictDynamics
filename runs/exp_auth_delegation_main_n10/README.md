# 구조적 개입 실험: 결재 권한의 배치

결재 권한의 배치가 업무 진행, 업무 압박 지수, 반려에 미치는 영향을 비교한 실험의 원본 기록과 통계다. 조건은 S(단일 결재), D(범위별 위임), M(교차 위임)이며 조건당 10회, 모두 30회 실행했다. 가설과 조작 방법은 [실험 설계](../../docs/research/structural_intervention/design.md)에 있다.

| 파일 | 내용 |
|---|---|
| [results.md](results.md) | 조건별 기술통계와 쌍별 양측 검정 |
| [metrics.csv](metrics.csv) | 실행별 지표 |
| [tests.csv](tests.csv) | 검정 결과 |
| [analyze_two_sided.py](analyze_two_sided.py) | 원본 기록에서 위 세 파일을 만드는 코드 |
| `r10_auth_{single,scoped,cross}/replicate-*/` | 실행별 원본 기록(약 110 MB) |
| `batch.run1.log`, `batch.resume1.log` | 최초 실행과 재개 실행의 로그 |

사후 분석(반려율, 동일 업무 비교, 관계 변화의 분해, 같은 시드를 짝지은 대응표본 순열검정)은 [별도 폴더](../../docs/research/structural_intervention/reanalysis/report.md)에 있다.

## 통계 재계산

저장소 최상위에서 실행한다.

```bash
uv sync --extra analysis
uv run --no-sync python runs/exp_auth_delegation_main_n10/analyze_two_sided.py
```

공개된 원본 기록으로 다시 계산한 결과는 저장된 세 파일과 일치한다.

## 실행 조건

- 모델은 `gpt-6-luna`이며 세 조건이 같은 시드 10개(1400~1409)를 사용한다.
- `metrics.csv`와 `results.md`의 지표 이름은 코드 식별자를 유지한다. `stress_*`는 업무 압박 지수, `conflict_pairs`는 부정적 관계 쌍이다.
- 실행에는 세 개의 코드 커밋이 사용됐다(1회차, 2회차, 3~10회차). 같은 회차의 세 조건은 커밋과 시드가 같다. 커밋 사이의 변경은 실행기와 문서에 한정되며 에이전트와 환경 코드는 같다.
- `summary.json`의 `DRY RUN` 표시는 실행기가 모든 회사 실행에 붙이는 이름이다. 30회 모두 실제 모델을 호출했다.
