# 설계·구현·검증 기여 지도

이 문서는 커밋 수 대신 어떤 문제를 정의하고 어떤 결과물을 만들었는지 검토할 수 있도록 연결한다.
연구 목표·선택 기준·시나리오 방향은 고서연의 지시에 따라 정해졌고, 구현·정리에는 Codex가 보조했다.
팀 전체의 기존 엔진과 연구를 대체하거나 다른 팀원의 기여를 사용자에게 재귀속하는 문서가 아니다.

|작업|핵심 결정/구현|검토 가능한 결과물|
|---|---|---|
|실험 문제 정의|상황→개입→영향, 기획·개발의 출시 범위와 품질 책임, 업무 갈등과 관계 갈등 구분|[실험 정책](experiment_operating_policy.md), [개입 초안](../../conf/research/intervention_v9_revision.yaml)|
|시나리오 반복 설계|초기 협조 관계,7일차 오픈,3일 형성, 팀 내 부담과 팀 간 책임 충돌|release_quality_base_en 및 v9–v14 YAML; [자료 목록](design_and_artifact_index.md)|
|실제 비용 구현|반려자·사유·성공 work tick·추가 수정시간을 분리, 없는 비용 생성 금지|environment/org.py, loop.py, [회귀 검사](../../tests/test_grounded_workflow.py)|
|상태·기억 정확성|문서 존재·승인·배분 집행·고객 수락 분리, 수신 상태와 실제 비용을 기억 및 appraisal에 전달|agent/workflow.py, agent/agent.py, agent/human.py|
|초기 교환 일정|1일차 보호 작성/검토 시간, 이동·완료 시 예약 해제, 승인·반려·보류의 자유|[v14 설계](v14_early_exchange_and_bias.md), [검사](../../tests/test_early_exchange_bias.py)|
|비합리성 조절|특정 두 리드의 조건부 부정 귀인·확증·자기방어, 실제 경험에 따른 활성화와 이행에 따른 완화|CognitiveBiasSpec, v14 cognitive_bias 설정, workflow.bias_context|
|판정의 정직성|공개 부정 귀인만 트리거, 비공개 생각·CRAFT·피로만으로 성공 판정 금지|[공개 판정 절차](public_trigger_review_protocol.md), [관측 추출기](../../scripts/review_release_baseline.py)|
|공통 상태 분기|공통 기억·업무·관계·대화에서 개입 시작, 미래 로그 복사 금지|intervention_trial.clone_start, [동일 분기 검사](../../tests/test_intervention_trial.py)|
|비용·재개 안전성|Flex 전용, 동일 빈 요청 유한 재시도, 과거 사용량 포함 예약 예산, 틱별 checkpoint|[실행기](../../scripts/run_release_baseline.py), [빈 응답 진단](v12_empty_response_diagnosis.md)|
|실패 분석·보고|성공 사례만 고르지 않고 v9–v13 실행·한계·상태 오류를 보고|[v12 검토](v12_final_review_20261220.md), [v13 검토](v13_final_review_20261220.md)|
|앱 결과 공유|요약 페이지의 대화 로그 표시와 한·영 UI|src/conflict_sim/run_summary.py, viz/src/summary.ts|

완료한 구현과 아직 확인되지 않은 실험 효과를 구분한다. 위 표는 v15까지의 기록이며, 그때는 개입의 효과를 검증하기 전이었다. 이후 결과는 아래 v16~v26 절에 있다.

## 야간 반복 실험 확장

- 사용자 설계: 조직 구조·비합리성의2×2 비교,3회 반복,공개 장면·관계 갈등 의미 판정과5개 공통 시작 상태의 개입 반복,운영·예산 요구사항.
- 구현 지원: 기존 실행기를 재사용한 standalone 배치·상태/예산/종료 관리, 실제 업무·기술 인력·외부 마감 제약, 중복 제거된 관측 사건의 조건부 편향 입력, 후보 원문 packet과 자동 결과 집계.
- [프로토콜·실행 안내](overnight_factorial_protocol.md). 자동 산출 코드 지도는 Stacklit 생성물이며 연구 설계나 수작업 구현 기여량으로 계상하지 않는다.

## v16~v26: 실험 2가 완성되기까지

앞 절과 같이 연구 질문, 조건, 판단은 고서연이 정했고 코드 작성과 기록 정리에는 Codex와 Claude가 보조했다.
시뮬레이션 엔진과 뷰어, 실험 1은 박민준의 작업이다.

|단계|한 일|검토 가능한 결과물|
|---|---|---|
|v16~v19|v15의 잘못된 업무 연결과 비용 귀속을 고치고, 실행마다 이전 버전의 로그와 비교|[v16](v16_repair_and_local_choices.md), [v17](v17_second_baseline_review.md), [v18](v18_vs_v17_log_review.md), [v19](v19_vs_v18_final_log_review.md)|
|v20~v22|전체 실행의 갈등 기록을 다시 읽어 원인을 구조에서 찾고, 같은 상태에서 짝지어 비교|[v20](v20_structural_diagnosis.md), [v21](v21_integrated_system_review.md), [v22](v22_causal_review.md)|
|v23~v25|관리자의 결정 수준을 네 조건으로 정의하고 실행. 다툼이 없는 문제를 다루고 있었다는 한계를 확인|[v23](v23_autonomous_interventions.md), [v24](v24_actionable_interventions.md), [v25](v25_intervention_redesign.md)|
|v26 설계|개입 대상을 두 리드가 실제로 다투는 개발자 시간 배분으로 바꾸고, 조건별 문구를 두 차례 수정|[intervention_v26.py](../../src/conflict_sim/intervention_v26.py), [실행기](../../scripts/run_v26.py)|
|v26 본 실험|결과를 보기 전에 분석을 고정하고 조건당 6회, 모두 24회 실행|[분석 계획](v26_통계/analysis_plan.json), [통계](v26_통계/통계_결과.json), [실행별 원문](v26_통계/실행별_보고서.md)|
|재분석|두 실험의 결론이 규칙 때문인지, 표본 때문인지 다시 점검하고 약한 주장을 뺌|[실험 2](보강분석_20261228/분석계획.md), [실험 1](보강분석_20261228/실험1/분석계획.md)|
|통합과 공개|두 실험의 코드를 한 저장소로 합치고, 테스트와 문서를 정리|[README](../../README.md), [구조 설명](../ARCHITECTURE.md)|
