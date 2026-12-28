# 문서 안내

연구의 개요와 주요 결과는 [프로젝트 README](../README.md)에 있다. 이 문서는 세부 자료의 위치를 정리한다.

## 시뮬레이터

| 내용 | 문서 |
|---|---|
| 시스템 구조, 틱 처리, 재현 방식, 코드 구성 | [시스템 구조](ARCHITECTURE.md) |
| 설치, 명령, 옵션, 출력 파일 | [시뮬레이터 사용 설명서](engine_manual.md) |
| 뷰어 조작과 메시지 형식 | [viz/README](../viz/README.md) |
| 시나리오 작성 | [시나리오 작성 지침](scenario_writing_guide.md) |
| 회사, 인물, 업무, 권한의 설계와 근거 | [회사 모형](research/company/README.md) |

## 실험

| 내용 | 문서 |
|---|---|
| 구조적 개입 실험 | [설계](research/structural_intervention/design.md), [원본 기록과 결과](../runs/exp_auth_delegation_main_n10/README.md), [사후 분석](research/structural_intervention/reanalysis/report.md) |
| 개인적 개입 실험 | [분석 계획, 통계, 원문](research/personal_intervention/README.md), [사후 분석](research/personal_intervention/reanalysis/report.md) |
| README 그림을 만드는 코드 | [make_figures.py](assets/make_figures.py) |
| 베이스라인 연구 기록(v8~v25) | [버전별 목적과 결과](research/baseline/README.md) |
| 설계, 분기, 판정 기준 | [실험 운영 정책](research/methods/experiment_operating_policy.md) |
| 조건을 가린 대화 의미 검토 | [검토 기준](research/methods/blind_semantic_review_contract.md), [절차](research/methods/blind_semantic_review_setup.md) |
| 관계 갈등 시점의 판정 | [공개 발언 검토 절차](research/methods/public_trigger_review_protocol.md) |
| 체크포인트 분기 | [분기 절차](research/methods/checkpoint_pilot_protocol.md), [비교 실행기](research/methods/intervention_trial_runner.md) |

## 선행 연구

| 내용 | 문서 |
|---|---|
| 조직 구조와 갈등 | [문헌 검토](research/literature/org_structure_review.md), [주장별 근거 목록](research/literature/org_structure_ledger.md) |
| 갈등 개입의 이론과 설계 | [개입 이론과 설계](research/literature/intervention_framework.md) |
| LLM 에이전트의 입력 구성 | [에이전트 컨텍스트](research/literature/agent_context.md) |

## 비용과 효율

| 내용 | 문서 |
|---|---|
| 토큰 사용 분석 | [토큰 감사](research/efficiency/token_audit.md), [절감 가설 분석](research/efficiency/hypothesis_analysis.md), [검증 계획](research/efficiency/validation_plan.md) |
| 검색 캐시와 프롬프트 캐시 | [검색 캐시](research/efficiency/retrieval_cache.md), [비용 조사](research/efficiency/cost_investigation.md) |

## 공통 자료

| 내용 | 문서 |
|---|---|
| 용어 정의와 문체 기준 | [용어집과 문체 가이드](style_guide.md) |
| 실행 기록과 문서에 적힌 커밋의 대응 | [커밋 해시 대조표](research/commit_hash_map.md) |
| 초기 연구와 과거 설계 | [보관 자료](archive/README.md) |
