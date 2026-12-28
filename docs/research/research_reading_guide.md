# 연구 기록 읽기 안내 (v9~v26)

버전별 목적, 결과, 한계, 원자료의 위치를 정리한다. 최종 결과는 [프로젝트 README](../../README.md)에 있다.

## 연구 목적과 v24까지의 결론

업무 의존성과 실제 이해관계 충돌이 에이전트의 해석·심리·관계·후속 행동으로 이어지는 시뮬레이션이 목적이다. 갈등량 증가나 오류 없는 실행을 성공으로 보지 않는다. 현재 개입의 독립변인은 관리자의 해결책 결정 개입 수준이다: C0 무개입, T1 촉진 중재, T2 비구속 권고, T3 구속 결정. 예전 책임 인정/복구 T2와 혼합하지 않는다. 자발적 책임 인정과 복구는 모든 조건에서 가능하다.

v23은 공통 해결안이 현행 유지라 실질적 배분 효과를 평가할 수 없었다. v24는 실제 활성 정보 확인 업무와 기존 인력·역량·큐·일정으로 후보를 만들어 사전 기준으로 선택했다. T2/T3의 추천안은 같고 구속력만 달랐다. 새 T1/T2/T3 각1회, 동일60틱 상태에서 주요12틱·부차16틱을 모두 완료했다. C0는 같은 초기 상태의 기존 궤적을 재사용한 역사적 참고이며 새 동시 반복이 아니다.

- C0: 기존 배분·기한88, 대상 업무70틱 완료.
- T1: 합의 없음·변경 없음, 실제2회 수행 후1.937777/2로 관찰 종료까지 미완료.
- T2: 추천 재배분 거절→원담당자 유지+기한74 대안 합의·반영,66틱 완료.
- T3: 반대에도62틱 QA 이전·QA1회 작업→63틱 관리자가 이전 철회, 기존 진척 보존 후65틱 완료.
- T3의 관리자에 대한 관계 악화는 실제 이전 전61틱에 발생했다. 빠른 완료·수평 관계 개선을 개입 우수성이나 전체 갈등 해소로 해석하지 않는다. 실제 부담 이후 심리·관계 인과 고리는 미확증이다.
- 한 체크포인트·조건별1회, 작은 정보 확인 업무, 자연 발생 대인갈등 gate 미충족, 결정 지속성·잔여 진척 확인·현행/제안 정보 혼동·약속 긍정 평가 등의 한계가 남는다.

## 버전별 문서

|버전/계열|검토 목적·문제|설계/검토 문서|
|---|---|---|
|v9–v12|초기 관계, 관찰 대화 기억, 실제 상호 검토 비용, 빈 응답 및 초기 베이스라인 상태|[계열 현황](baseline_v9_v12_status_20261220.md), [v9](v9_revision_changes.md), [v10](v10_cross_day_recall.md), [v11](v11_peer_cost_changes.md), [v12 최종](v12_final_review_20261220.md)|
|v13|실제 업무 비용과 기억·관계 평가의 근거 연결|[설계](v13_grounded_workflow.md), [최종](v13_final_review_20261220.md)|
|v14|초기 교환·조건부 편향과 실제 결과|[설계](v14_early_exchange_and_bias.md), [최종](v14_final_review_20261220.md)|
|v15|factorial 베이스라인과 공개 원문의 의미 검토|[프로토콜](overnight_factorial_protocol.md), [검토](v15_baseline_review_20261225.md)|
|v16|업무 식별·개인별 비용·실제 팀 선택 및 독립 블라인드 의미 검토|[설계](v16_repair_and_local_choices.md), [블라인드 검토](v16_blind_semantic_review_20261225.md)|
|v17|상황 적응 운영과 두 베이스라인 비교|[설계](v17_adaptive_operations.md), [1차](v17_first_baseline_comparison.md), [2차](v17_second_baseline_review.md)|
|v18|원인 및 관계 평가 기준 재검토|[설계](v18_cause_and_relationship_criterion.md), [v17 대비](v18_vs_v17_log_review.md)|
|v19|타이밍·평가 수정 및 독립 원인 감사|[설계](v19_timing_and_appraisal_repair.md), [독립 감사](v19_independent_cause_audit.md), [요약](v19_independent_review_summary.md), [v18 대비](v19_vs_v18_final_log_review.md)|
|v20|전체 실행 구조 조사·층화 심층 로그 분석·구현 오류와 행동 설계 분리|[구조 진단](v20_structural_diagnosis.md), [실제 LLM 비교](v20_real_llm_comparison.md)|
|v21|발언·제안·업무 배분·수행을 통합 검토|[통합 검토](v21_integrated_system_review.md), [v22 후속](v21_v22_followup.md)|
|v22|운영 전이와 실제 비용·심리·관계의 인과 연결 감사|[인과 검토](v22_causal_review.md)|
|v23|관리자 개입 수준4군의20틱 자동 비교; 현행 유지 공통안의 한계|[설계](v23_autonomous_interventions.md), [기술 복구](v23_T3_recovery.md)|
|v24|실행 가능한 실제 업무 대안으로 개입·수용·환경 변화·수행·반응을 분리|[설계와 결과](v24_actionable_interventions.md), 최종 전체 보고서(`runs/actionable-interventions-v24-final-20261227/FINAL_RESEARCH_REPORT.md`, 비공개 로컬 기록)|
|v25|QA 참여·결정 기록·공통 사후 점검을 추가한 개입 재설계|[재설계](v25_intervention_redesign.md), [사전 점검](v25_final_preflight.md), [실행 기록](v25_approved_execution.md)|
|v26|개입 대상을 개발자의 시간 배분으로 바꾼 본 실험(조건당 6회)|[계획·통계·원문](v26_통계/README.md)|

이 표는 탐색용이다. 버전 번호만으로 개선/성공/비교 가능성을 가정하지 말고 각 보고서의 실제 결과와 한계를 확인한다. 무료 fixture 검증을 실제 LLM 행동 개선으로 인용하지 않는다.

## 원자료의 기준

실험별 실제 목적·조건·기준은 해당 runs 폴더의 protocol.json/plan.json/resolved_config.json/implementation_hashes.json과 최종 STATUS.json/RESULTS.json을 함께 확인한다. 폴더 이름만 보고 독립 실험 수를 세지 않는다. 준비 전용·중단·복구·체크포인트 복제·다른 설계 계열이 섞여 있다. v24의 실제 최종 폴더는 `actionable-interventions-v24-final-20261227`이며 `actionable-interventions-v24-20261227`은 준비본이다.

- 대화 원문: corpus/utterances.jsonl (ConvoKit 형식).
- 실제 환경·행동: events.jsonl, state_window.jsonl, checkpoints/.
- 저장된 실제 프롬프트·응답: requests.jsonl; 모든 과거 실행에 존재하는 것은 아니다.
- 호출·비용·재시도: llm_audit.jsonl, token_audit.json.
- 개입 발언 출처 intervention_statement와 자발적 generated_speech를 구분한다. action.reflection은 실제 발언이 아니다.
- CRAFT는 scores.json/craft.json/craft_observer.json 등으로 저장된 과거 실행에만 있다. 상태만 담은 파일도 있다. v23/v24 CRAFT 점수는 실행하지 않았다.
- runs/ 원자료는 Git에 포함되지 않으므로 Git 복제만으로 로컬 원자료가 전달된다고 가정하지 않는다.

v24 완료 뒤의 [기한 구분·재계획 수정](v24_followup_deadline_and_replan.md)은 기본 OFF이며 무료 검증만 했다. v23·v24의 결과에는 적용되지 않았다. 확인된 API 사용량은 v23 3,175,505토큰, v24 2,201,251토큰이다.
