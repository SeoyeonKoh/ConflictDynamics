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

완료한 구현과 아직 확인되지 않은 실험 효과를 구분한다. 관계 갈등 안정화와 개입의 효과는 아직 검증 완료가 아니다.

## 야간 반복 실험 확장

- 사용자 설계: 조직 구조·비합리성의2×2 비교,3회 반복,공개 장면·관계 갈등 의미 판정과5개 공통 시작 상태의 개입 반복,운영·예산 요구사항.
- 구현 지원: 기존 실행기를 재사용한 standalone 배치·상태/예산/종료 관리, 실제 업무·기술 인력·외부 마감 제약, 중복 제거된 관측 사건의 조건부 편향 입력, 후보 원문 packet과 자동 결과 집계.
- [프로토콜·실행 안내](overnight_factorial_protocol.md). 자동 산출 코드 지도는 Stacklit 생성물이며 연구 설계나 수작업 구현 기여량으로 계상하지 않는다.
