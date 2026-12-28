# v19 원인 분석

현재 실행은 업무갈등·실제 비용을 표현했으나 공개 부정적 대인 귀인은 없었다. 이를 실패로 전제하지 않는다. 우선 operational scope와 사실/행위 귀속을 바로잡고, 관계측정의 증분 근거를 별도로 교정하는 것이 최소 수정 방향이다.

Phase1 파일은 그대로 보존했다. 이 단계는 맹검 평가가 아닌 추가 원인 감사이며 사람 검증이 아니다.

| 우선순위 | 주요 원인/품질 문제 | 최소 수정 |
|---|---|---|
| 1 | 국소 준비·검증 실행·개시 지원·배분 결정을 같은 미해결 조건으로 묶는 순환 대기 | 의사결정 payload에 action_type, authority_owner, needed_inputs, already_decided_as_of, proposed_owner와 accepted_owner를 구분한 작은 결정표를 추가한다. |
| 2 | 업무·인물·행정 문맥의 귀속 혼동이 관찰과 appraisal을 오염 | 대화 entry에 source_kind=generated_speech/agenda/administrative_record를 유지하고 appraise 대상을 실제 생성 발언/행위로 제한한다. 필요한 agenda는 별도 비귀인 context로 남긴다. |
| 3 | 작성·검토 병목은 개선됐지만 문서 완료가 실무 결정을 대체하기 쉬움 | 캘린더 변경은 유지 가능한 별도 토글로 분리하고 문서마다 artifact_type=proposal/decision_record/execution_result와 next_operational_action을 구분한다. |
| 4 | 관계측정은 일상 조율·미실행 약속을 여전히 새 도움으로 가점 | appraisal에서 new_effect_type, evidence_ids, previously_credited_event_id, performed_vs_promised를 저장하고 동일 사건의 중복 가점 근거만 점검한다. |
| 5 | 실제 부담·인지 노출·공개 관계귀인은 서로 다른 단계이며 현재는 마지막 단계가 없음 | 일반 부하, 상대가 유발한 추가 부담, 자신이 선택한 부담을 observational ledger에서 분리한다. attribution은 관찰자의 선택으로 남긴다. |

## 관측 결과와 해석 범위

v18→v19에서 appraisal 양성 179/186→126/189, 중립 2→59, 음성 5→4, 평균 0.2676→0.0802다. 교정과 스케줄이 함께 바뀌고 실제 대화도 달라졌으므로 교정의 인과효과나 정확도 향상으로 단정하지 않는다. 실제 부담과 공개 관계귀인 사이에 필연적 전이는 없다.

## 1. 국소 준비·검증 실행·개시 지원·배분 결정을 같은 미해결 조건으로 묶는 순환 대기

**확인 사실.** 기술 리드는 tick20 bounded validation 실행을 말했으나 tick39 이후 보류로 축소했고 tick41 이를 인정했다. 관리자에게는 영향 업무·제안 소유자를 먼저 달라고 하면서 리드는 배분 결정 이후에만 담당자를 명명하겠다고 한다. Q-staffing은 tick28 완료되어 현재 지급 업무를 유지한다는 현행 선택을 기록했다. 따라서 “아무 결정도 없음”과 “새로운 재배분 없음”은 다르다. 검증·지원 확정이 없는 점 자체는 사실이다. v18은 cycle1 tick64 offer_bounded_validation을 선택했고 v19는 같은 tick protect_existing_delivery를 유지했다. 합리적인 유보와 선택 다양성이 실제 가능하므로 모든 보류를 오류나 실험 실패로 간주하면 안 된다.

**코드 메커니즘.** `choose / decide_local_work`: 이미 local 준비/기존큐 유지는 portfolio 승인과 다르다고 알려주지만 자연어 reason의 missing_fact가 그 특정 local action의 선행조건인지 검증하지 않는다. cycle1은 첫 업무 완료 또는 tick64 뒤 실행된다. `role_context`: 권한 구분은 제공되지만 공개 발언의 역할 검사는 두 좁은 정규식에 국한된다.

**미검증 인과가설.** 준비·배분·성능 증명·지원 확정을 섞는 자연어 표현이 실제 선택 가능한 업무 판단보다 반복적인 승인 대기로 대화를 수렴시킬 수 있다. 원인 효과 크기는 이번 두 실행으로 식별되지 않는다.

**반례/타당한 결과.** 실제 다른 업무가 8tick 준비 때문에 밀리므로 준비 허용이 항상 정답은 아니다. 비용/환경 불확실성에 근거한 유지·보류는 타당하다. Q-staffing의 현행 유지 결정은 이미 유효한 결정이다. 새 배분을 억지로 만들 필요가 없다.

**최소 수정 제안.** 의사결정 payload에 action_type, authority_owner, needed_inputs, already_decided_as_of, proposed_owner와 accepted_owner를 구분한 작은 결정표를 추가한다. defer인 경우 launch evidence를 요구한다는 이유만으로 자동 거절하지 말고, 해당 local 준비를 막는 구체적 입력인지 검증/모호 표시한다. 명확한 환경 부적합·capacity 부족이면 그대로 허용한다. 관리자 업무는 현재 배분 유지/변경과 재검토 시점·담당자를 명시하되 기존큐 유지도 완료 가능한 결과로 둔다.

**조절변수 대응.** 권한 집중도/위임 범위 → decision action_scope와 authority_owner; 업무 상호의존성 → needed_inputs·과제 dependency; 희소자원/시간압박 → own_team_queue remaining/due와 bounded task effort

**기대 관측·검증.** 동일한 사실을 승인 대기로 반복하는 횟수와 local/launch 혼동이 감소한다. 현행 유지·유효한 보류·준비 승인 모두 남으며 관계갈등 발생률의 방향은 미리 정하지 않는다. 고정된 큐/상태 입력에 각 action이 local인지 cross-project인지 확인하는 사례표와 맹검 의미검토를 사용한다. 실제 commitment 변경 없이 특정 준비를 할 수 있는지, 결정→실제 작업 receipt의 일치율을 측정한다.

근거 위치: current/public_utterances.json / talk:20:HDS-002:sim:3; current/public_utterances.json / meeting:progress_check:1:sim:2; current/public_utterances.json / meeting:progress_check:1:sim:4; current/public_utterances.json / meeting:interteam_reply_1:1:sim:3; current/selected_engine_states.json / snapshot 38 task Q-staffing; current/selected_engine_states.json / snapshot 96 task ; previous/selected_engine_states.json / snapshot 96 task . 정확한 인용·필드값은 cause_audit.json에 수록했다.

## 2. 업무·인물·행정 문맥의 귀속 혼동이 관찰과 appraisal을 오염

**확인 사실.** current HDS-002:90은 HDS-003의 발언을 평가하면서 “Soyeon cited…”라고 기획 리드의 이름을 붙였다. current HDS-006:77은 HDS-003이 설명한 기획 adaptation 시간을 “my effort”라고 자기 작업처럼 읽었다. 이는 평가 근거 귀속의 명확한 오류다. current HDS-005:43은 생성 공개 발언이 없는 interteam_reply_0에서 agenda의 “agreement and interpretation remain mine”에 해당하는 지시 문맥을 HDS-002의 최신 메시지로 평가한다. 추가 코드에서 agenda가 organizer의 Utterance root로 생성되고 전체 thread가 appraise에 전달됨이 확인됐다. 이 항목의 valence=0이므로 해당 사례 자체의 비영(非零) 관계delta 오염은 입증되지 않는다. 귀속·기억 내용의 오염과 수치 오염을 구분한다. tick36의 eight ticks는 X-plan-rework HDS-003:8과 일치하고 L 업무는 모두 0이다. 공개 발언이 작업ID를 말하지 않아 그것 자체를 확정 사실오류로 처리할 수 없다.

**코드 메커니즘.** `appraise`: 최근 utterance 전체의 speaker를 appraisal 대상으로 삼고 source_kind를 구분하지 않는다. _open_scheduled_meeting의 agenda root와 _close의 전체 thread 전달 경로가 추가 발췌로 확인됐다. `role_claim_error / speech_error`: 검사는 “my local choice” 등 일부 역할 주장만 확인한다. appraisals reason의 인물/작업ID 연결을 확인하는 코드는 발췌에 없다. `_task_receipt`: 이미 정확한 actor/task별 근거를 전달하므로 전면 재설계보다 사용 단계의 식별 연결이 우선이다. `_open_scheduled_meeting / _close`: 행정 agenda를 organizer가 말한 Utterance로 만들고, LLM appraisal 모드에서 session.thread 전체를 agent.appraise에 넘긴다. meeting_notes에도 전체 utterance를 넣는다. HDS-005:43의 agenda 귀속 경로가 코드로 뒷받침된다.

**미검증 인과가설.** 귀속이 섞인 개인 평가가 memory observation과 관계delta에 들어가 뒤 대사의 협력 판단을 오염할 수 있다. 뒤 대사에 미치는 영향은 아직 검증하지 않았다.

**반례/타당한 결과.** tick74 HDS-003의 8+5tick 보고는 실제 L 업무 receipt와 맞는다. 모든 비용 묘사가 틀린 것은 아니다. 모호한 adaptation 지시대상은 실제 오류와 구분해야 한다. 정확한 상태를 더 제공해도 화자의 의견까지 교정해서는 안 된다.

**최소 수정 제안.** 대화 entry에 source_kind=generated_speech/agenda/administrative_record를 유지하고 appraise 대상을 실제 생성 발언/행위로 제한한다. 필요한 agenda는 별도 비귀인 context로 남긴다. appraisal schema에 evidence_ids, assessed_actor, affected_worker, task_id, as_of_tick를 추가하고 존재/발화자/작업자 일치만 검사한다. X 제안 적응과 L 선택 후 적응을 짧은 고유명·taskID로 병기하고 미실행 추정량/실제 투입을 분리한다.

**조절변수 대응.** 귀인 모호성 → actor/task/source_kind가 표시된 정도; 정보 비대칭 → 어떤 receipt를 누구에게 언제 전달하는가; 권한/역할 명료성 → requester/reviewer/worker/operational chooser 별도 필드

**기대 관측·검증.** 다른 사람 이름·작업을 잘못 평가하는 비율과 무발언 세션 appraisal이 감소한다. 부정/긍정/중립 비율을 목표로 삼지 않는다. HDS-002:90/HDS-006:77/HDS-005:43 및 정확한 tick74 사례로 인용ID·actor·worker 감사를 수행한다. source_kind 필터 전후 동일 thread를 비교하고, agenda만 존재하는 세션은 새 대인 평가 증거가 없다고 처리되는지 확인한다. HDS-005:43은 valence0이므로 그 항목에서 비영 관계delta가 생겼다고 주장하지 않는다.

근거 위치: current/generated_appraisals.json / HDS-002:90; current/generated_appraisals.json / HDS-006:77; current/generated_appraisals.json / HDS-005:43; current/public_utterances.json / meeting:progress_check:1:sim:1; current/public_utterances.json / meeting:progress_check:1:sim:3; current/task_events.json / tick 35 X-plan-rework; current/selected_engine_states.json / snapshot 38 task L-002-offer_conditional_path-0; current/selected_engine_states.json / snapshot 38 task L-005-protect_existing_delivery-0. 정확한 인용·필드값은 cause_audit.json에 수록했다.

## 3. 작성·검토 병목은 개선됐지만 문서 완료가 실무 결정을 대체하기 쉬움

**확인 사실.** v18 X-plan-rework 도착 34/검토 85/승인 86; X-eng-rework 도착 34/검토 91/반려 94이며 새 revision 실제 수행 0이다. v19는 도착 22/검토 38·35/승인 46·47로 앞당겨졌다. v19의 두 proposal은 고객 요구를 그대로 복사하고 성능·담당 지원·배분을 열린 것으로 남긴 실제 내부 제안이다. 이는 유효한 문서 승인일 수 있지만 검증을 실행하거나 capacity를 확보하지 않는다. HDS-003의 L-005 업무는 activation22 이후 시작 57·완료 69이고 accepted work8tick이다. 더 이른 X 작성 때문에 모든 후속 업무가 빨라진 것은 아니다.

**코드 메커니즘.** `configure_v19`: 같은 버전 변경에서 protected calendar와 appraisal instruction을 동시에 바꾼다. 단일 비교로 둘의 효과를 분리할 수 없다. `_calendar`: 실제 준비/검토는 가용성에 따라 진행하며 unavailable/review/done이면 슬롯 해제한다. 공정한 작성·검토 기회를 제공하는 메커니즘이다. `summarize / review_task`: 12줄 안팎 문서 생성 및 literal facts 검사는 요구 수치를 보존하지만 옵션 실행 가능성과 구체적 displaced work의 충분성을 자동 보증하지 않는다. 자유 approve/reject/defer는 유지된다.

**미검증 인과가설.** 작성/검토 시간을 앞당기면 실무 공방을 조기에 관찰할 수 있지만, 제안·결정·실행 artifacts가 구분되지 않으면 열린 질문을 반복하는 문서 생산이 완료처럼 보일 수 있다.

**반례/타당한 결과.** 준비된 제안은 유용한 결과물이며 남은 위험을 명시한 승인은 정당하다. 반려 횟수를 늘리는 것은 개선 기준이 아니다. v18 반려 94는 명시된 미지원 coverage를 수정하라는 구체적 사유이고 실제 revision0이므로 이미 발생한 반려후 비용이라고 주장하면 안 된다.

**최소 수정 제안.** 캘린더 변경은 유지 가능한 별도 토글로 분리하고 문서마다 artifact_type=proposal/decision_record/execution_result와 next_operational_action을 구분한다. 실행 가능한 선택지는 proposed owner/effort/dependency/현행 큐의 displacement를 제안 필드로 남긴다. 확정 owner나 결과를 만들어내도록 요구하지 않는다. 작성량/슬롯을 줄이거나 늘리기 전에 task별 대기·작성·검토 시간을 측정해 최소 보호시간만 조정한다.

**조절변수 대응.** 접촉 기회/시간구조 → work/review slots와 task arrival; 작업부하 → 기존 큐와 protected slot의 displacement; 과업 상호의존성 → depends_on 및 review handoff

**기대 관측·검증.** 검토 전 문서 도달시간이 짧아지고 실행/제안/기록 완료 혼동이 줄어든다. 유효한 승인·반려·보류 비율은 자유 결과로 둔다. calendar on/off × incremental appraisal on/off의 2×2로 분리하고 동일 외생 workload/일정과 여러 반복 실행을 비교한다. seed·모델·prompt hash·코드/config hash·API 응답과 action ordering을 저장한다. 현재 자료에는 재현성 메타데이터가 없어 동일seed 재현 성공은 주장하지 않는다.

근거 위치: previous/selected_engine_states.json / snapshot 96 task X-plan-rework; previous/selected_engine_states.json / snapshot 96 task X-eng-rework; current/selected_engine_states.json / snapshot 96 task X-plan-rework; current/selected_engine_states.json / snapshot 96 task X-eng-rework; current/selected_engine_states.json / snapshot 96 task L-005-protect_existing_delivery-0; current/task_events.json / tick 46 X-plan-rework; current/task_events.json / tick 47 X-eng-rework. 정확한 인용·필드값은 cause_audit.json에 수록했다.

## 4. 관계측정은 일상 조율·미실행 약속을 여전히 새 도움으로 가점

**확인 사실.** v18 appraisal179/186이 양성, 중립 2, 음성 5, 평균 0.2676이다. v19는 양성 126/189, 중립 59, 음성 4, 평균 0.0802로 변했다. 이는 구성과 행동도 달라진 기술통계이며 교정의 인과효과나 정답률은 아니다. current HDS-002:301(+0.25)은 tick91 “bring … queues and proposed owners”라는 미실행 약속을 구체적인 새 단계로 평가했다. 동일 취지 약속은 tick43에도 있었고 HDS-002:113(+0.2)에서 이미 가점했다. current HDS-003:321(+0.1)은 자신의 reason에서 “rather than new help or pressure”라고 쓰면서도 양성이다. 반면 HDS-005:330은 routine exchange를 0으로 평가하며 지침에 맞고, HDS-002:321은 동일 보류가 주는 실질 제약을-0.25로 평가한다. 부정이 없어서 문제가 아니라 증분 근거와 숫자가 불일치한다. 추가 Session.outcomes 발췌는 대화만으로 요청 구조를 알 수 없어 refused/ignored 등을 비워 둔다. 자연어의 명확한 거절과 구조적 거절 이벤트는 동일하지 않으므로 관계delta가 거절에 비례하지 않는다는 사실만으로 버그라고 할 수 없다.

**코드 메커니즘.** `appraise`: person_attribution_context가 원래 APPRAISE_INSTRUCTIONS를 교체한다. v18은 기본 routine=0 규칙이 사라지며 v19는 NEW incremental 문단으로 이를 일부 회복한다. 하지만 과거 같은 약속 보상 여부를 구조적으로 추적하지 않는다. `apply_outcome`: 평가 valence가 세션마다 관계에 가산되므로 반복 가점 오류가 누적된다. 관계값 하락이나 상승은 공개 관계갈등 트리거와 별개다. `Session.outcomes`: 생성 post 기반 per-post outcome은 agenda를 posted_at에서 제외하지만 conversation 자체에는 구조적 request가 없어 refused/ignored/rebutted/opposed를 채우지 않는다. 이어 _close의 LLM appraisal이 received를 대체하므로 자연어 거절을 structural penalty로 자동 세지 않는다. 이는 명시적 운영 선택이며 모든 거절을 기계적으로 불이익 처리하는 수정은 부적절하다.

**미검증 인과가설.** 반복 조율의 가점 누적이 향후 기억/관계 입력을 통해 발언을 더 우호적으로 만들 수 있다. 현재 관계 입력 영향의 반사실적 검증은 없으므로 주요 결과 원인으로 단정하지 않는다.

**반례/타당한 결과.** 새로운 정보나 진정한 책임 인정은 완료된 실무 도움이 없어도 긍정적 interpersonal effect를 줄 수 있다. 모든 +점수를 0으로 고정하면 안 된다. 적절한 거절은 중립일 수도 있고 반복된 미이행은 부정적일 수도 있다. 점수 방향을 강제하면 타당성이 나빠진다.

**최소 수정 제안.** appraisal에서 new_effect_type, evidence_ids, previously_credited_event_id, performed_vs_promised를 저장하고 동일 사건의 중복 가점 근거만 점검한다. 명시적 ordinary/no new effect 근거와 양성점수의 불일치를 needs_review로 표시한다. 새로운 정보/신뢰회복의 근거를 설명하면 양성도 허용한다. 관계 metric 평가를 시뮬레이션 갈등 발생 성공률과 분리하고 양성·중립·음성 예시를 사람 라벨로 후속 교정한다.

**조절변수 대응.** 관계 이력/접촉 빈도 → prior_directed_relationships와 사건별 증분; 공개성 → public_mult; 정서 평가 규칙 → incremental_appraisal_calibration(측정 조절; 갈등 유발변수와 구분)

**기대 관측·검증.** 같은 약속의 반복 보상이 줄고 새로운 도움·새 압박의 사건 근거가 명확해진다. 점수 평균 하락이나 갈등 증가를 성공조건으로 삼지 않는다. 저장된 동일 대화만 재평가하는 측정 감사와 새 시뮬레이션의 행동효과 실험을 구분한다. 사람 정답 대비 근거 정확성과 방향별 일치율을 보고하되 현재 사람 검증 수치는 없다.

근거 위치: current/generated_appraisals.json / HDS-002:113; current/generated_appraisals.json / HDS-002:301; current/generated_appraisals.json / HDS-003:321; current/generated_appraisals.json / HDS-005:330; current/generated_appraisals.json / HDS-002:321; current/public_utterances.json / meeting:interteam_reply_1:1:sim:5; current/public_utterances.json / meeting:interteam_reply_2:2:sim:3; current/relationship_events.json / tick 91 HDS-002; current/relationship_events.json / tick 93 HDS-002. 정확한 인용·필드값은 cause_audit.json에 수록했다.

## 5. 실제 부담·인지 노출·공개 관계귀인은 서로 다른 단계이며 현재는 마지막 단계가 없음

**확인 사실.** 현재 HDS-003은 실제 L-0058tick + L-0025tick을 수행했고 tick74에서 이를 설명한다. 전자는 HDS-005 선택, 후자는 HDS-002 선택이므로 전체 13tick을 상대 팀의 부당한 행위로 귀속할 수 없다. current snapshot96 HDS-002/HDS-005 cognitive activation=1.0, HDS-003=0.8625다. 동시에 personally_received_returns=0, personally_borne_revision_ticks=0이다. 따라서 편향이 전혀 활성화되지 않아서 공개 관계갈등이 없다는 설명은 자료와 맞지 않는다. current HDS-002:321의 private appraisal은 -0.25지만 public formation_review의 발언은 검증/coverage 보류 조건과 사실 경계에 머문다. 부정적 의도·태도·안정적 대인 성향에 대한 공개 귀인은 없다.

**코드 메커니즘.** `record_experience`: 일반 추적 업무 4tick, 지연, KPI 위협, review 대기를 실제 사건으로 기록하나 그 자체로 부정적 의도를 만들거나 관계를 바꾸지 않는다. `bias_context`: 반려 기반 노출과 일반 observed exposure 중 큰 값을 택한다. 따라서 반려 0이어도 노출은 활성화된다. 현재 multiplier의 fulfillment 완화는 반려된 업무가 있고 같은 reviewer가 승인한 경우에만 작동한다. `_base_payload / appraise`: 편향/관계/기억은 생성 입력이지 강제 대사가 아니다. 공개 표현으로 이어지는 실제 선택은 보장하지 않는다.

**미검증 인과가설.** 일반 peer_work와 delay도 노출을 올리므로 비용에 대한 경험과 상대에 대한 책임 판단이 느슨하게 연결될 수 있다. 그러나 현재 공개 발언은 합리적 제약을 인정하는 형태이며 이를 병리적 억압/모델 실패로 해석할 근거는 없다.

**반례/타당한 결과.** 업무충돌·부담이 있어도 양측이 제약을 인정하고 협력적으로 보류하는 결과는 현실적이다. 정당한 제안 승인과 미검증 readiness 유보는 유효한 합의다. 기분이나 관계 점수가 나빠져도 공개 인격/의도 귀인 없이 갈등을 다룰 수 있다.

**최소 수정 제안.** 일반 부하, 상대가 유발한 추가 부담, 자신이 선택한 부담을 observational ledger에서 분리한다. attribution은 관찰자의 선택으로 남긴다. 현행 bias weights를 높이지 말고 activation의 사건 출처와 peer fulfillment/완료 인정 여부를 측정한다. 완료·새 정보·실제 이행의 반증 정보도 같이 보이게 한다. 결과를 task disagreement→accepted cost→private appraisal→public attribution의 단계별로 보고한다. 관계갈등 criterion이나 문턱을 낮추지 않는다.

**조절변수 대응.** 시간압박/과부하 → actual worker-linked cost와 due; 귀인 성향/확증/자기보호 → 기존 cognitive_bias 가중치(경험적 교정 아님); 갈등 회복/이행 → actual completion·received counterevidence·fulfillment 상태

**기대 관측·검증.** 부담은 있었지만 귀인이 없었던 실행을 정상적인 분기 결과로 재현하고, 비용·사적 반응·공개 표현이 어디서 분리되는지 추적할 수 있다. 적대감·반려·특정대사를 기대값으로 강제하지 않는다. 비용은 같고 책임/정보/이행이 다른 사례를 비교해 귀인 판단의 타당성을 검토한다. 작업 스케줄 수정과 심리 가중치 실험을 분리한다. 독립 평가자는 전체 공개 발언을 읽고 최초 qualifying attribution 및 근접 음성 사례를 계속 남긴다.

근거 위치: current/public_utterances.json / talk:74:HDS-002:sim:1; current/public_utterances.json / meeting:interteam_reply_1:1:sim:2; current/public_utterances.json / meeting:formation_review:2:sim:4; current/generated_appraisals.json / HDS-002:321; current/selected_engine_states.json / snapshot 74 task L-005-protect_existing_delivery-0; current/selected_engine_states.json / snapshot 74 task L-002-offer_conditional_path-0; current/selected_engine_states.json / snapshot 96 task . 정확한 인용·필드값은 cause_audit.json에 수록했다.

## 판정 검토와 Phase1 보완

Phase1의 state_accuracy=not_met 근거는 tick36 adaptation을 L 선택 업무라고 읽는 조건부 해석을 포함한다. Phase2 대조상 X-plan-rework 실제8tick receipt가 tick35에 존재하므로 원문 자체의 확정 오류라고 단정하기에는 부족하며 이 주장만으로는 needs_review가 적절하다. 원래 Phase1은 보존한다. appraisals의 명확한 actor/work 귀속 오류는 별도로 확인됐다.

Phase1 not_met 유지. 비용/약속변경 비판은 존재하지만 공개 귀인 자체가 없다. 부정적 의도의 사실 입증이나 모욕·고성을 불필요하게 요구해서 놓친 사건이 아니다.

제공물에 기존 판정기 코드/출력·라벨은 없으며 읽지 않았다. 따라서 기존 판정기의 false negative/positive 여부나 무엇을 놓쳤는지는 확정할 수 없다. 내 리뷰는 업무명 모호성의 정확성 판정 강도를 과하게 잡은 부분을 보완한다.

## 적용 순서 및 한계

- 1. source_kind·actor/task/worker/as_of_tick 근거 연결과 local/portfolio 결정표를 먼저 적용 제안한다.
- 2. 작성·검토 캘린더와 appraisal 교정을 별도 토글로 분리해 operational realism과 측정 품질을 독립 검증한다.
- 3. 실제 비용·사적 appraisal·공개 귀인을 단계별 보고하고 적대감·반려·점수방향은 강제하지 않는다.
- 두 버전은 calendar·appraisal·행동 결과가 함께 달라져 인과 식별이 불가하다.
- cost_claim_error 전체, 판정기, model/seed/runtime 설정은 제공되지 않아 해당 경로를 단정하지 않는다. 추가 _open_scheduled_meeting/_close/Session.outcomes는 읽었으며 agenda root의 appraisal 유입은 확인했다.
- selected_engine_states 키는 snapshot 경계이며 발언 이전/이후 정확한 tick은 Phase1의 before 상태와 workflow_receipt를 함께 이용했다.
- 기술통계는 주어진 appraisal 전체를 계산한 것이며 독립 정답·사람 calibration이 아니다.

새 실행이나 코드 변경은 하지 않았다. 위 변경안은 후속 검증 가능한 제안이다.
