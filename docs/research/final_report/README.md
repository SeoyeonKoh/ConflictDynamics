# 최종 보고서 준비 자료

2026-12-27 작성. v16 이전부터 v24까지의 코드, 설정, 로그, 문서, Git 이력을 대조해 만들었다. 새 유료 API 호출은 없었고 `runs/` 원본은 수정하지 않았다.

| 순서 | 산출물 | 내용 |
|---|---|---|
| 1 | [실험 파일·로그 인벤토리](01_inventory.md) | 무엇이 어디에 있고, 무엇이 없는가 |
| 2 | [버전별 이력과 의사결정 타임라인](02_timeline.md) | 질문 → 설계 → 결과 → 해석 → 다음 결정 |
| 3 | [통합 데이터셋 설명](03_dataset.md) | 표 구성, 열 정의, 비교하면 안 되는 조합 |
| 4 | [상세 분석 보고서 초안](04_report_draft.md) | 최종 보고서의 바탕 원고 |
| 5 | [발표 스토리라인·시각화 구성안](05_storyline.md) | 이전 단독 발표 구성안. 예상 질문과 대표 사례 |
| 6 | [발표용 보고서](06_experiment2_report.md) | 배경 → 차별점 → 두 개입 → 실험 1 요약 → 실험 2 |
| 7 | [발표 스토리보드 초안](07_deck_outline.md) | 슬라이드별 화면, 메시지, 단서와 함께 정할 것 |

처음 읽는다면 6번부터 보면 된다. 더 자세한 근거는 4번에 있다.

## 다시 만들기

모두 로컬 계산이며 API를 쓰지 않는다. 저장소 루트에서 순서대로 실행한다.

```bash
.venv/bin/python docs/research/final_report/scripts/rescore_craft.py
```

```bash
python3 docs/research/final_report/scripts/build_dataset.py
```

```bash
python3 docs/research/final_report/scripts/build_returns.py && python3 docs/research/final_report/scripts/build_parameters.py && python3 docs/research/final_report/scripts/build_inventory.py
```

```bash
python3 docs/research/final_report/scripts/analyze.py
```

```bash
.venv/bin/python docs/research/final_report/scripts/make_figures.py
```

템플릿 색으로 된 그림(`figures/kubig/`)은 다음 명령으로 만든다.

```bash
FIG_PALETTE=kubig .venv/bin/python docs/research/final_report/scripts/make_figures.py
```
