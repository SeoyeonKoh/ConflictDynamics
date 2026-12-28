# v16 원인 감사 (원문·상태 독립 검토)

범위: clean packet case01–03 대사 142건과 before/after 상태, 지정 구현만 읽었다. 기존 판정/결과보고서/CRAFT, API 실행은 사용하지 않았다. 관계갈등이 발생하지 않은 것은 실패로 단정할 수 없다. 여기서는 업무 비용이 사람에 대한 불신으로 전환될 만한 관측 기회가 왜 적었는지와 사실 오류를 구별한다. 대사에는 강한 근거 없는 적대감 대신 범위 보호와 책임 명시가 반복된다.

## 우선순위 1 — 증거 확보를 위한 선택이 증거 확보 전까지 보류됨

증거: case03 `meeting:interteam_reply_1:1:sim:1` tick39 HDS005: “I deferred the local decision pending representative-load evidence, named opening coverage, customer acceptance, and a specific payment reprioritization”; sim3 tick41 “Keep your decision deferred until those facts are available.” 그러나 before039의 L-005-defer_for_evidence-1은 ready, worked=0이고 round0 clarification은 done33, 실제 HDS005 3 ticks였다. clarified gaps가 load result/coverage 자체를 공급하지 않는다는 sim5 tick43 발언도 맞는다. case01 tick39/41 역시 results/coverage/allocation/consent 모두 확보될 때까지 defer한다.

메커니즘: local_decisions.py WORK에서 defer는 본인에게 2 effort clarification만 생성한다. bounded validation 선택은 HDS006의 8 effort preparation으로, 측정 결과나 고객 동의를 요구하지 않는데 choose의 일반적 defer 옵션에는 기다릴 증거가 실행 선택의 산출물인지 검사하지 않는다. decide_local_work는 tick22/38 두 번뿐이며 clarification 완료 이후 재선택 예약이 없다. 12 선택 중 11 defer, conditional 1이라는 상태 패턴과 일치한다. 이는 증거 수집의 논리적 순환이라기보다, 산출물 생성 없는 반복 보류와 고정 시점 선택이 결합한 흡수 상태다. 실제 측정을 생성하는 전체 엔진 경로는 지정 파일만으로 입증하지 못하므로 완전한 구조적 deadlock이라고 단정하지 않는다.

경쟁 설명/반례: 고객 full adoption 요구와 부족한 여력 때문에 당분간 보류는 타당할 수 있다. case01 Planning tick40은 “proceed within Planning’s remit”라 말하고 conditional 작업 L-002-offer_conditional_path-0은 HDS003 5 actual ticks로 done70이므로 모든 자율권이 차단된 것은 아니다. 다만 Engineering은 세 case 모두 자기 bounded preparation도 보류한다.

최소 수정: defer 결과를 (missing_fact, required_for_specific_action, evidence_owner, evidence_acquisition_task, revisit_trigger)로 구조화한다. 이미 있는 clarification/선택 호출 예산 안에서 tick38 호출을 fixed time 대신 첫 clarification receipt 시점으로 옮기거나 tick38에서 현재 확보 가능한 로컬 선택과 외부 commitment를 분리하게 한다. missing_fact가 선택 산출물과 동일하면 이를 판단 자료에 표기하되 defer를 금지하지 않는다. 동일 사실이 계속 없으면 미해결 이유/책임/재검토 조건만 기록한다. 검증 지표: 자기 산출물을 사전 조건으로 요구한 비율, clarification 종료→재선택 지연, 보류에서 실제 evidence-acquisition task로 이어진 비율. 관계갈등 발생률은 성공 기준으로 사용하지 않는다.

## 우선순위 2 — 리드 권한이 실질 queue 결정보다 문서 책임으로 경험됨

증거: case03 tick28 `talk:28:HDS-001:sim:1` backend는 “payment integration and backend instrumentation has about 14 hours left, and contracted maintenance has 8”라 설명하지만 manager sim2는 specific web displacement가 더 필요하다며 allocation을 보류한다. tick29 web sim1 “if you want me on validation, tell me which one you’re reprioritizing”; manager sim2 “Then I’m not reprioritizing either”. tick63 Planning sim2 “spent another block documenting gaps without getting a decision”와 manager sim3 “exposure on me to decide—not as Planning agreement”는 책임 다툼의 씨앗이 있으나 인격 비난이 아니다.

메커니즘: configure_v16의 remit은 queue retain/bounded technical preparation을 명시하지만 public dialogue에서는 portfolio reprioritization 필요가 그 준비 선택에도 일반화된다. apply_choice는 task arrives/activation/receipt만 갱신하고 manager의 구두 allocation이나 Q-staffing 문서 완료는 실제 queue 우선순위 변화와 연결하지 않는다(지정 파일 기준). before036 case03 Q-staffing은 done30이지만 summary는 uncommitted decision이며 실제 coverage assignment가 없다. WORK의 4/6/8 effort 후속 작업은 실제 single worker 시간 부담이므로 상호 부담 가능성은 있다. 다만 defer는 자기 2 effort이고 conditional은 자기 부서 HDS003에게 4 effort이므로 다른 팀의 선택 때문에 비용을 치렀다는 관측은 거의 생기지 않는다. maintained full/protect delivery가 만드는 상대 부서 task는 이번 선택에서 활성화되지 않았다.

경쟁 설명/반례: 합리적인 portfolio 보호와 정직한 no-allocation 자체는 오류가 아니다. case01 conditional task와 adaptation은 실제 수행되어 문서 교환 비용은 존재한다. 관계갈등을 얻으려고 protect/maintain 선택을 강제하거나 합의를 막으면 안 된다.

최소 수정: local prep의 허용 범위/영향 task/실제 소비자/추정비용과 portfolio decision의 권한을 action card에 구분한다. manager에게는 현 queue에서 선택 가능한 구체적 task/time/scope 조합 또는 유지 결정을 기존 staffing 문서 안에서 구조화하게 하며, no-allocation도 유효 상태로 둔다. 실제 allocation을 원할 때만 승인된 task 우선순위/coverage record에 원자적으로 반영한다. 보류만 했을 때 rework가 상대 탓으로 기록되지 않게 causal activation을 보존한다. 검증: 선택→task activation→worked_by→queue delta 추적 완전성, 결정권자/준비권자 혼동 건수, 상대 원인 실제 시간과 자기 clarification 시간의 분리 정확도.

## 우선순위 3 — 현재 상태·라운드·비용 단위의 혼동

확정 오류 A: case02 `meeting:interteam_reply_0:0:sim:1` tick23와 `...reply_1...sim:1` tick39의 “Engineering has spent four team ticks on ... package”는 before023 X-eng done14, worked=6.626501, worked_by={HDS005:7}와 불일치. 엔진 actual elapsed는 7 ticks=105분이며 effort 진척은 별도다. 4가 어디서 왔는지는 증명 불가; 오래된 기억/잘못된 합산이 경쟁 설명이다.

확정 오류 B: case01 reply_1 sim1 tick39 “deferred again and completed the two-tick evidence clarification”은 새 L-005-defer_for_evidence-1 ready worked0, 직전 round0 done33 actual3 ticks와 충돌한다. spec effort2와 actual elapsed3, 두 round를 한 문장에 합친 오류다. tick89의 “three ticks”는 round1 done65 worked_by3와 일치한다. 그러므로 모든 숫자를 오류로 취급해서는 안 된다.

범위 모호성 C (확정 오류로 채점 금지): case02 formation_review sim1 tick92 “acceptance and training materials ... still unfinished”는 X-plan-rework done56, worked_by HDS003:9이고 검토 summary가 proposal adoption 범위를 끝냈다는 점과 충돌한다. 단 broader W-003 customer training/acceptance 준비는 before092 in_progress, worked_by38/effort64이므로 실제 미완료다. 따라서 해당 문장 자체를 오류로 단정하지 말고 참조 scope를 먼저 확인해야 하며, '모든 acceptance/training 완료'로 반대로 수정해서는 안 된다. case03 before092 X-plan-rework review/미완료이므로 같은 표현이 이 case에서는 타당하다. case01 tick24 manager “leads aren’t here”는 같은 세션 참석 발언/즉각 Planning sim2 “I’m here”와 충돌한다.

메커니즘: workflow.evidence는 receipt를 return 여부/최근 tick 기준 10개만 제시한다. human.task_receipts는 lifecycle/summary를 쓰지만 summary 400자로 자르고, actual_work_by는 표시하지 않으며 revision worker만 표시한다. activation의 cycle과 current/previous round를 사람에게 안정적으로 구분해주지 않는다. workflow.cost_claim_error는 숫자 self revision ticks/blocks 두 regex와 한 task return 주장만 확인한다. 'four team ticks', 'two-tick clarification', hours/minutes, 완료/미완료, zero-work 주장에는 적용되지 않는다. actual_work_ticks는 loop에서 sum(worked_by), progress는 task.worked라는 별개량이므로 모델 임의 변환이 오류를 낳기 쉽다. packet에는 private receipts가 없으므로 해당 발화 시점에 정답 receipt가 도달했는지, top10에서 빠졌는지는 확정할 수 없다.

최소 수정: 발화 관련 task의 최신 receipt를 stable task ID/choice cycle과 함께 우선 제공하고 status_as_of_tick, effort_estimate, accepted_work_ticks, personal/team_worker breakdown, completed_scope, unresolved_external_obligations를 분리해 deterministic rendering한다. 숫자와 완료 주장만 task-grounded structured facts에 대조하고 의견/감정/합의는 그대로 둔다. 광범위 regex 추가만으로 해결하려 하지 않는다. 검증: 기존142 대사를 offline으로 task ID/시점에 매칭하여 위 A/B positive, C의 ambiguous와 case01 tick89 및 case03 tick92 negative를 구별하는지 확인. observed-state 기준과 received-record 기준을 별도 채점한다.

## 예산 증액 없는 검증

현 packet 재생으로 추가 API 호출 없이 task status/cycle/elapsed 계산 불변식과 evidence-selection 누락을 검사한다. parser가 task identity를 확정 못하면 mismatch 대신 unknown으로 둔다. 다음 정규 3-run 예산 안에서 변경안 1개씩 순차 교체하거나 기존 2 decision call을 재배치한다. 토큰 cap/회의 수/선택 수/종료 tick은 늘리지 않는다. 사전 기준은 사실 오류율, 자기 산출물 대기율, 실제 authority 준수율, 관측 가능한 causal time 기록률이며 valid agreement와 honest no-allocation을 보존한다. 자연스러운 관계갈등은 별도 맹검 관측 항목으로 남기고 목표값이나 gate로 강제하지 않는다.
