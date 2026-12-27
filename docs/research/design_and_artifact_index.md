# 핵심 설계와 재현 자료 찾아보기

|내용|자료|
|---|---|
|최신 인수인계·버전별 목적·완료 상태|[읽기 안내](HANDOFF_READING_GUIDE.md), [세션 handoff](../../HANDOFF_CONFLICTDYNAMICS.md)|
|완료된 v23 관리자 수준4군·20틱·현행 유지의 한계|[v23 완료 보고](v23_autonomous_interventions.md), [T3 복구 완료](v23_T3_recovery.md)|
|완료된 v24 실제 업무 개입·12/16틱·비용·미해결 한계|[v24 완료 보고](v24_actionable_interventions.md), [전체 결과](../../runs/actionable-interventions-v24-final-20261227/FINAL_RESEARCH_REPORT.md)|
|v24 완료 뒤 기본 OFF 무료 수정(실제 LLM 미검증)|[기한 상태 구분·잔여 진척 재계획](v24_followup_deadline_and_replan.md)|
|v16 독립 에이전트 블라인드 검토 결과·원문 근거|[검토 결과](v16_blind_semantic_review_20261225.md)|
|새 에이전트의 블라인드 의미 검토·스킬 설치·출처|[설치와 분리 절차](blind_semantic_review_setup.md), [검토 계약](blind_semantic_review_contract.md)|
|업무 식별·개인별 비용·로컬 CRAFT 수정과 팀별 실제 선택|[v16 설계](v16_repair_and_local_choices.md), [실행 설정](../../conf/research/v16_revised_baseline.yaml)|
|v15 전체12회 공개 원문 의미 검토·조건별 결과·남은 오류|[베이스라인 검토](v15_baseline_review_20261225.md)|
|v15 2×2 야간 반복·공유 예산·의미 검토 대기|[운영 안내](overnight_factorial_protocol.md), [설정](../../conf/research/overnight_factorial.yaml), [CLI](../../scripts/run_overnight.py)|
|1일차 교환·조건부 편향과 실제 결과|[v14 설계](v14_early_exchange_and_bias.md), [최종 검토](v14_final_review_20261220.md)|
|공개 의미 gate 이후 같은 실제 상태에서 분기|[프로토콜](checkpoint_pilot_protocol.md), [실행기](../../scripts/run_checkpoint_interventions.py)|
|설계·구현 기여 근거와 계정 표시|[기여 지도](contribution_map.md), [GitHub 진단](github_contribution_visibility.md)|
|현재 목표·판정·정보 범위·API 실패·분기 정책|[실험 운영 정책](experiment_operating_policy.md)|
|버전별 실제 결과와 제한|[v9–v12 현황](baseline_v9_v12_status_20261220.md)|
|v12 대비 v13 최종 비교·관계 평가 연결·남은 한계|[v13 최종 검토](v13_final_review_20261220.md)|
|v11 대비 v12 최종 비교·실제 수정시간·판정 근거|[최종 검토](v12_final_review_20261220.md)|
|동일 체크포인트의 네 조건 비교 실행기|[intervention_trial.py](../../src/conflict_sim/intervention_trial.py), [설계](intervention_trial_runner.md)|
|영문 출시 책임 베이스라인의 기존 계열(v8 포함)|[release_quality_base_en.yaml](../../conf/scenario/company_c15/release_quality_base_en.yaml), 과거 동결 커밋 dc80ccc|
|협조적 초기 관계·조건부 편향 안내|[v9 YAML](../../conf/scenario/company_c15/release_quality_v9_draft_en.yaml), [변경 이유](v9_revision_changes.md)|
|관찰 대화의3일 기억|[v10 YAML](../../conf/scenario/company_c15/release_quality_v10_recall_en.yaml), [근거](v10_cross_day_recall.md)|
|실제 상호 검토와 추가 작업|[v11 YAML](../../conf/scenario/company_c15/release_quality_v11_peer_cost_en.yaml), [근거](v11_peer_cost_changes.md)|
|실제 반려 비용의 기억·관계 평가 연결 및 사실 검증|[v13 YAML](../../conf/scenario/company_c15/release_quality_v13_grounded_work_en.yaml), [설계](v13_grounded_workflow.md), [workflow.py](../../src/conflict_sim/agent/workflow.py), [검증](../../tests/test_grounded_workflow.py)|
|수신 상태·상대 제안의 실행 가능성 결정|[v12 YAML](../../conf/scenario/company_c15/release_quality_v12_reciprocal_decisions_en.yaml), [근거](v12_reciprocal_decisions.md)|
|당사자의 기억·상태·대화 맥락|[agent.py](../../src/conflict_sim/agent/agent.py), [human.py](../../src/conflict_sim/agent/human.py)|
|실제 반려 비용·승인·의존성|[org.py](../../src/conflict_sim/environment/org.py)|
|업무 상태 알림·체크포인트|[loop.py](../../src/conflict_sim/loop.py)|
|API 응답 진단·Flex·거부/빈 응답 분리|[llm.py](../../src/conflict_sim/llm.py), [진단](v12_empty_response_diagnosis.md)|
|사용량 예약·동일 빈 요청 유한 재시도|SharedBudget in [intervention_trial.py](../../src/conflict_sim/intervention_trial.py)|
|공개 임계점과 실제 재작업 검토|[검토 정책](public_trigger_review_protocol.md), [관측 추출기](../../scripts/review_release_baseline.py)|
|안전한 단일 베이스라인 실행 CLI|[run_release_baseline.py](../../scripts/run_release_baseline.py)|
|호칭과 용어|[workplace_glossary.md](workplace_glossary.md), [YAML](../../conf/research/workplace_glossary.yaml)|
|개입안 초안과 미완료 항목|[intervention_v9_revision.yaml](../../conf/research/intervention_v9_revision.yaml)|
|실제 부담·수치·receipt 회귀 검사|[test_peer_cost_baseline.py](../../tests/test_peer_cost_baseline.py)|
|분기 전 기록·라이브 대화·조건 비교 검사|[test_intervention_trial.py](../../tests/test_intervention_trial.py)|

## 재현 명령

저장소 루트에서 환경을 설치하고 .env에 키를 입력한다. 키 자체를 명령행에 넣지 않는다.
다음 명령은 **설정 확인만** 하고 API를 호출하지 않는다.

```bash
uv run python scripts/run_release_baseline.py --output runs/my-v12-pilot
```

비용 승인 후 실행할 때만 아래 명령을 사용한다. 동일 이름의 기존 실행을 덮어쓰지 않는다.

```bash
ALLOW_PAID_API_EXPERIMENTS=1 uv run python scripts/run_release_baseline.py --output runs/my-v12-pilot --execute
```

paused 원인을 검토하고 동일 설정을 재개할 때만 `--resume`을 추가한다. 재개도 유료이며 무한 재시작 루프가 아니다.
실행별 실행기·설정·seed를 고정하고 비교용 출력 폴더를 분리한다.

기록된 checkpoint는 `fork_points/`, 최신 위치는 `latest_fork.json`이다. 모델 사용량·원문 대화·메모리는
`replicate-1/`에 있다. 요약 페이지는 앱의 기존 run summary를 사용한다. 원본 runs는 git에 올리지 않는다.
