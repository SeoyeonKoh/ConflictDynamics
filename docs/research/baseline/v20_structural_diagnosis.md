# v20 구조 진단

현재 결론은 **출처 귀속 오류의 재현·수정은 확인했으며, 실제 LLM 에이전트 행동이나 공개 관계갈등의 개선은 아직 확인하지 못했다**는 것이다. 공개 관계갈등이 없다는 결과 자체를 구현 실패로 두지 않았다. 적격하지 않은 상태에서 개입을 시작하지 않았다.

## 조사 범위와 보존

수정 전 브랜치는 `experiment/handoff-baseline`, HEAD는 `90b11d0`, working tree는 clean이었다. 이 커밋이 원상 복구·비교 기준이다. 추가로 `/tmp/conflictdynamics-before-v20-90b11d0.tar`를 만들었다. 원본 실행·프롬프트 설정·오류 이력은 변경하지 않았다. 기존 실행 프로세스는 없고 장기간 실행 중인 `caffeinate -dimsu`만 있어 건드리지 않았다.

전체 `runs/`를 먼저 조사했다. 기존 manifest 89개는 completed 50, checkpoint_recovered 23, paused 14, 상태 필드 없음 2개다. events와 memory DB 각각 89개, LLM audit66개, resolved config87개, tape45개다. 복제된 체크포인트를 독립 표본으로 세지 않았다.

심층 비교 대상으로 현재 연구 설계의 모든 완료된 v16~v19 베이스라인 7회(시드 1400/1401/1402)를 선정했다. 초기 factorial·이전 개입·중단 디버그 실행은 설계와 조건이 달라 같은 효과 비교 표본에 합치지 않았다. **89개 전체의 의미 판정을 완료했다는 뜻은 아니다.** 선정한 7회의 모든 이벤트·기억·검색·공개/비공개 corpus·상태 관찰·호출 audit을 스크립트로 읽고 틱별로 연결했다. 공개 발언 320건, appraisal1,411건, 검색 940건이며 검색 ID가 실제 기억에 없는 경우는 0이다.

분석 단위는 `실행×tick×agent×session×task`다. 선정한 지표는 실제 수락된 작업 tick/작업자, 도착→작업→review→승인/반려 시각, 결정 주체·작업 주체, 발언 출처, appraisal 근거·방향, 관계delta, 스트레스·bias, 검색된 기억 ID, 오류/재시도다. 갈등 발생량·음수 점수·반려 수를 성공 지표로 삼지 않았다.

원문 전체를 한꺼번에 LLM에 넣지 않았다. `scripts/analyze_causal_logs.py`가 로컬 DB를 읽기 전용으로 열고 정규화한 `timeline.jsonl`, `tasks.json`, 이상 사례와 집계를 만든다. 원문 의미 검토는 기존 독립 검토를 출발점으로 삼되 주요 귀속 오류와 가까운 음성 사례를 다시 대조했다. 320건에 대한 새로운 맹검 모델/사람 평가를 했다고 주장하지 않는다.

## 실험 간 비교

|실행|시드|생성 공개 발언|appraisal (+/0/−)|그 세션에 생성 발언이 없는 사람 평가|이 중 비영 관계delta|
|---|---:|---:|---:|---:|---:|
|v16 첫째|1400|50|35/160/1|1|0|
|v16 둘째|1401|49|53/163/0|1|1|
|v16 셋째|1402|43|35/162/0|2|0|
|v17 pilot1|1400|42|20/191/2|1|0|
|v17 pilot2|1401|59|53/157/4|1|1|
|v18|1401|34|179/2/5|1|1|
|v19|1401|43|126/59/4|1|0|

동일 시드는 동일 API 응답을 뜻하지 않는다. v18→v19에는 캘린더와 appraisal 지침이 함께 바뀌었으며, 위 분포 차이로 교정 정확도나 원인 효과를 추정할 수 없다. v19에서 반려 0·수정 0인 점은 유지한다. `rework`라는 task ID는 반려 후 수정의 증거가 아니다.

## 확인한 문제와 인과 연결

### 1. 행정 의제가 개인의 실제 발언으로 귀속됨 — 직접 확인·수정

**관찰 → 증거:** 최초로 확정 가능한 출처 오염은 7회 모두 23틱 `meeting:interteam_reply_0:0`이다. v19 `HDS-005:43`은 “HDS-002’s latest message … agreement and interpretation remain mine”을 평가한다. 그 세션에는 생성 발언이 0건이다. v16 seed1402에는 91틱 같은 유형이 한 번 더 있어 총 8건이다. v16 seed1401, v17 pilot2, v18에서는 valence+0.1과 실제 outcome `relation_delta=+0.015`가 연결된다. v19 사례는 valence0/delta0이므로 비영 수치 오염으로 세지 않았다.

**메커니즘 → 근본 원인:** `_open_scheduled_meeting`이 시나리오 agenda를 organizer의 `Utterance` root로 만든다. `_close`가 전체 thread를 `Agent.appraise`에 넘기고, appraise는 source 구분 없이 speaker를 평가 대상으로 수집한다. 이후 평가 설명이 observation 기억에 쓰이고 점수가 `AgentState.apply_outcome`으로 들어간다. meeting_notes 역시 의제를 발언처럼 전달한다. 행정 문맥과 관측된 행위가 같은 자료형/출처로 취급된 것이 원인이다.

**수정 → 검증:** `Utterance.source_kind`, 사람이 읽는 대화의 행정 표지, 실제 발언만 대상으로 하는 appraisal·회의록, corpus metadata 출처 보존을 추가했다. 기존 checkpoint는 세션의 명시적인 agenda metadata가 있을 때 root를 분류한다. 진짜 talk root는 보존한다. 저장된 모델 응답을 고정한 출처 단독 ablation에서 1,411→1,403건: 잘못된 8건만 제외, 나머지 대상·점수 유지, 재생 불가능 사례 0이다. 의제만 있는 세션은 LLM을 호출하지 않는다.

**반증·한계:** 8개 오류 기억은 이후 검색 로그에서 재검색 0회이며 reflection의 명시적 evidence 인용도 0회다. 또한 8건 모두 arousal>0이다. v19의 0점 사례도 arousal0.08, w_arousal0.1이므로 `AgentState._press`에 0.008의 입력을 주고 실제 stress 증가분은 0.008×직전 headroom이다. 따라서 관계delta0을 모든 상태 영향 0으로 해석하면 안 된다. 정확한 직전 stress와 틱 내 다른 갱신을 고정한 전실험 효과크기는 추정하지 않았다. 관계delta3건 및 이 stress 입력 경로를 넘어 후속 대사로 전파됐다는 직접 증거는 없다. 다른 입력 채널의 영향까지 없었다고 증명하지도 않았다. 이 버그가 공개 갈등 부재의 주원인이라는 가설은 지지 부족이다.

### 2. 평가 대상·행동 주체·비용 부담자의 혼동 — 입력/검증 개선, 의미 정확성 미확인

**관찰 → 증거:** v19 37틱 `HDS-002:90`은 about HDS-003인데 이유에는 “Soyeon cited…”라고 쓴다. `HDS-006:77`은 기획 담당자가 수행한 8틱을 “my effort”로 읽는다. 두 사례의 valence는 각각 −0.12,−0.1이다. 부정 평가 자체를 오류라고 한 것이 아니라 화자/작업자 귀속을 문제로 삼았다.

**메커니즘 → 근본 원인:** 기존 `Appraisal`은 person/valence/arousal/reason만 받고 존재하는 사람을 빠짐없이 평가했는지만 검사한다. 원문ID·화자·실제 작업자·시점 연결이 없다. 정확한 worker-linked receipt가 있어도 자유 서술에서 바꿔 읽을 수 있다.

**수정 → 검증:** 별도 `GroundedAppraisals`가 utterance evidence IDs, task/affected_worker/as_of_tick, 증분 효과 유형과 이전 평가ID를 받는다. 실제 발화자 일치, 의제/미존재/미래 발언 배제, 받은 receipt의 정확한 시점·실제 performer, 같은 대상에 대한 과거 평가ID를 검사한다. ID는 memory evidence에, 상세 응답은 기존 audit에 저장한다. 타인 이름·미존재 ID·행정 텍스트·미수행 owner·틀린 tick 인용을 거부하는 통제 테스트가 통과했다. 음수/0/양수 점수는 그대로 통과한다.

**반증·한계:** v19 74틱 담당자의 8+5틱 설명은 실제 수락된 작업과 맞는다. 36틱 “eight ticks”는 X-plan-rework 실제8틱일 수 있어 확정 거짓이 아니다. 새 검증은 **참조의 신원 정확성**을 검증한다. 올바른 ID를 인용하면서 reason에서 다른 이름을 쓰는 오류, 의미 왜곡, 작업 근거 자체를 생략하는 오류까지 해결하지 못한다. 실제 LLM의 오류율 감소는 미측정이다.

### 3. 로컬 결정·배분·실행의 경계가 전달 중 다시 섞임 — 구조화했으나 행동 효과 미확인

**관찰 → 증거:** v19 20틱 Engineering Lead는 bounded validation을 진행하겠다고 하면서 “allocation decision … before I name owners”라고 한다. 22틱 실제 기록은 `protect_existing_delivery`; 36틱에도 같은 입장을 밝히면서 owner 제안을 배분 이후로 미룬다. 같은 회의에서 Team Manager는 구체적인 displaced work와 owners가 있어야 배분한다고 한다. 40틱 Planning Lead는 전날의 validation 약속 변경을 지적한다. 이는 일정 상태와 권한이 얽힌 대기 경로다. 이미 한 유지 선택을 미결정으로 부르는 것과, 아직 안 된 cross-team allocation은 구분해야 한다.

**메커니즘 → 근본 원인:** 기존 v17 scope 문장/v18 role ledger가 있어도 local choice·문서 승인·배분·owner 후보·수락을 독립 상태로 보존하지 않는다. `loop.local_choices`는 있으나 일반 대화에서는 receipt나 자유 기억에 의존한다. 원래 직접 전달 대상에 HDS-001도 없다. 관리자가 다른 경로로 정보를 들을 수 있으므로 완전한 정보 단절이라고 단정할 수는 없다.

**수정 → 검증:** 로컬/배분/출시의 action type·authority·needed_inputs를 구분한 결정표와 실제 전달된 결정 기록을 넣었다. `already_decided_as_of`, response task owner, proposed/accepted operational owner의 미확정 상태를 분리한다. 로컬 결정은 관련 4인과 실제 배분권자에게만 기록으로 전달하고 checkpoint에 보존한다. 이때 담당자 후보를 제안하는 것과 인력을 확정하는 것을 구분한다. 실제 승인·배분·고객 동의는 만들어내지 않는다. 통제 테스트에서 유지 결정의 전달·중복 방지·checkpoint 복원·비수신자 비노출을 확인했다.

**반증·한계:** 현재 큐를 유지하거나 증거를 기다리는 것은 타당한 선택일 수 있다. 새 표가 교착을 줄이는지는 실제 LLM 행동 실험 없이 확인할 수 없다. 기존 `Environment.apply`의 권한 검증은 계속 최종 적용 지점이다.

### 4. 문서 작성·승인을 실행 진척으로 오해할 위험 — 자료형 경계 일부 개선

**관찰 → 증거:** v18 개발 후속 제안은 47틱 작업 시작,91틱 review,94틱 반려, 반려 후 실제 수정 0이다. v19는 두 후속 제안을 22틱 시작하고 35/38틱 review,46/47틱 승인한다. 하지만 문서는 proposal이며 검증 결과·지원 인력·고객 동의가 생긴 것은 아니다. v19 `L-005-protect_existing_delivery-0`의 실제 담당자 작업은 57틱 시작해 69틱 완료한다. 빠른 문서 작성이 모든 후속 실행을 앞당기지는 않았다.

**메커니즘 → 근본 원인:** 일반 task 완료/승인과 실제 operational commitment의 상태 표현이 충분히 구분되지 않는다. 문서 내용의 필수 수치 보존 검사는 실행 가능성을 보증하지 않는다.

**수정 → 검증:** artifact schema에 proposal/decision_record/execution_result를 구분할 수 있게 하고 이번 시나리오의 X 문서만 명시적으로 proposal로 지정했다. receipt에는 document-only approval scope를 전달한다. 캘린더와 incremental appraisal은 각각 독립 옵션으로 분리했다. 2×2 설정 검사에서 작업량·reviewer·bias가 유지되고 두 요소를 독립적으로 바꿀 수 있음을 확인했다. 승인/반려/보류 자유는 유지한다.

**반증·한계:** 미확정 사항을 명시한 proposal 승인은 유효하다. 실제 과업의 `next_operational_action`을 LLM이 구조화해 실행까지 연결하는 일반 워크플로는 아직 없다. schema 지원만으로 모든 기존 문서를 execution result로 재분류하지 않았다.

### 5. 반복 약속·통상 조율 가점과 원인 식별의 혼선 — 관측 구조 개선, 교정 미완료

**관찰 → 증거:** v19 `HDS-002:113`(43틱,+0.2)의 acknowledgment+후속 약속과 `HDS-002:301`(91틱,+0.25)의 비슷한 미이행 약속이 있다. 후자는 실행한 도움이 아니다. `HDS-003:321`(93틱,+0.1)은 reason에 “rather than new help or pressure”라고 한다. 반대로 `HDS-005:330`은 0, `HDS-002:321`은 실제 제약을 근거로 −0.25다.

**메커니즘 → 근본 원인:** v18 person attribution 지침이 기본 routine-neutral 문장을 교체하고 v19가 복구 문단을 추가했으나 과거 credited 사건과 신규 효과의 구조적 연결이 없다. 지침 변경과 실제 행동·캘린더까지 함께 달라 단순 양수 비율 비교가 교정 품질을 말하지 못한다.

**수정 → 검증:** new_effect_type와 이전 appraisalID, prior appraisal 근거·점수를 같은 호출에 제공하고 저장한다. 존재·동일 대상 검증만 수행하며 점수방향/특정 표현에 따른 강제0점/중복감점은 하지 않는다. 과거ID의 잘못된 대상 인용은 거부하고 긍정/중립/부정은 보존하는 테스트가 통과했다.

**반증·한계:**43틱 acknowledgment 자체가 새로운 정보/책임 인정이라 긍정일 수 있다. 모든 미실행 약속이나 모든 +점수를 오류로 선언하면 안 된다. 인간 라벨/의미 판정 없이 중복 보상 감소나 이유-수치 정합성 개선을 주장할 수 없다. 이번에는 그 진단에 필요한 근거를 보존하도록 한 것이다.

## 부담·기억·공개 표현의 분기

v19 기획 담당자는 상대 리드 선택이 만든 8틱과 자기 리드 선택이 만든 5틱을 수행했다. 합계 13틱 모두를 상대 팀 탓으로 세지 않는다. 그 부담은 74틱 공개 대화에 등장한다. v17 pilot2에는 같은 Engineering 유지 선택이 두 round에서 총 14틱을 발생시켰다. v18 이후 동일 완료 범위 중복 생성이 방지되므로 비용을 비교할 때 설계 변경도 함께 봐야 한다.

스트레스·bias 부재 가설도 지지되지 않는다. v19 전체 최고 stress는약 0.938, 최종 기획 담당자 0.391, 기획 리드 0.095, 개발 리드 0.037이다. 리드 bias activation은 1.0, 담당자는 0.8625였고 93틱 private appraisal−0.25도 있다. 업무 부담→사적 부정 반응까지는 존재하나 공개 부정적 태도/의도 귀인으로 이어졌다는 증거는 없다.40틱 약속 변경 지적은 가까운 음성 사례이고, 상대가 이를 인정하는 상호작용도 있었다. 협력적 보류는 현실적으로 허용되는 결과다.

현재 공개 귀인 기준을 낮추거나 CRAFT0.570617로 대체하지 않았다. 적격 상태 0이라는 기존 결론을 바꿀 새 확실한 공개 원문은 발견하지 못했다. 이는 새 사람 라벨링이나 7회의 재교정된 판정 정확도를 뜻하지 않는다.

## 대안 비교와 선택

|대안|효과 가능성|비용/부작용|결정|
|bias·불신·반려 의무를 높임|원하는 대사/점수 발생 가능|가설이 입증되지 않았고 결과 유도·연구 타당성 훼손|배제|
|자유 프롬프트 주의문만 추가|작고 저렴한 변경|기존 v17~v19에서 반복된 출처/상태 혼동을 검증할 수 없음|단독 해법으로 배제|
|출처·근거·권한 기록을 분리하고 결정은 모델에 남김|여러 귀속·관측 문제를 동시에 다룸|입력 길이/검증 재시도 비용, 의미 오류는 잔존|이번 구현으로 선택|
|전면 state-machine/규칙 기반 협상 재작성|운영 상태를 강하게 통제 가능|기존 연구와 비교성 약화, 모델 선택이 규칙으로 대체될 위험|현 증거로는 보류|
|즉시 새 96틱 유료 baseline 반복|종합 행동 결과 관찰|원인 분리 없이 다시 약 223만 토큰 규모 소비, 결과가 달라도 원인 불명|이번 검증에는 실행하지 않음|

토글은 source_grounding/appraisal_evidence_grounding/operational_decision_context/early_calendar/incremental_appraisal이다. source 처리 단독 재생과 전체 통합 smoke를 구분했다. 기존 v19 기본값은 유지하고 `configure_v20`과 실행기의 `--design v20`을 추가했다. 기존 완료 v19를 resume하거나 원래 설정을 바꾸지 않았다.

## 검증과 현재 한계

신규 테스트의 검사 조건은 첫 실행 전에 테스트 코드에 정의했다: 행정 자료 평가 0, 실제 발언 보존, 인용 신원·작업자·시점 검증, 점수 자유, 수신 범위, checkpoint 복원, 캘린더/측정 분리, 두 시드의 96틱 완주. 외부 사전등록된 통계 실험이라고 부르지 않는다.

1. 기존 관련 119개 테스트 통과.
2. 신규 16개 테스트 통과. 첫 실행에서는 6개 실패했다.5개는 잘못 만든 테스트 thread/root와 디렉터리였고 1개는 새 checkpoint 결정 dict의 참조 공유 문제였다. 테스트 입력과 snapshot 복사를 수정한 후 통과했다.
3. 실제 저장 자료에 대한 출처 단독 재생: 잘못된 평가 8→0, 나머지 1,403개 평가·점수 유지, 재생불가 0. 발언 자체를 삭제하거나 원본 관계값을 사후 덮어쓰지 않았다.
4. 기존 `Batch.run_job`으로 v19/v20 × seed1400/1401 =4회의 무료 96틱 엔진 통합 실행을 저장했다. source metadata와 결정 checkpoint를 확인했다. **고정 fixture 응답이므로 실제 LLM 행동 개선·효과크기·일반화의 증거가 아니다.**
5. 최종 관련 회귀 suite와 lint 결과는 동봉된 `v20_validation.json` 및 JUnit에 기록한다.

새 유료 API 호출 0회다. 이번에 확정한 출처 버그는 저장 로그 단독 실험으로 판별 가능하여 전체 유료 실행은 하지 않았다. 재계산한 확인 사용 40,189,648토큰, 불확실 예비 66,531토큰(v17 26,958 + v19 39,573), 잔여 9,743,821토큰이다. 원래 v19 종료시각은 만료됐으며 새 실행 시 그대로 복사하면 안 된다. 예비분을 실제 청구로 표시하거나 지우지 않았다.

## 후속 검증 설계

다음 유료 검증의 목적은 “갈등을 만들기”가 아니라 **정확한 source/actor/task grounding이 유지되는가, 권한·owner 후보 혼동이 실제 판단에서 줄어드는가**다. 먼저 저장된 20/36/43/74/91/93틱 대화와 당시 받은 receipt만으로 소규모 측정 감사를 한다. 미래 기록을 입력하지 않고, 동일 context를 old/new 스키마에 주며 prompt/config/model/hash와 원문을 저장한다. 점수 일치가 아니라 인용 정확성·잘못된 이름/작업자·약속/이행 구분·합리적 반증 보존을 라벨링한다. 실패하면 원인 가설을 재검토하고 96틱으로 확대하지 않는다.

행동 효과는 이 측정 감사와 별개다. 그때에만 저장된 같은 적격 runtime/RNG/환경/기억 상태에서 source와 권한 토글을 개별 분기하고, 여러 시드에서 owner 후보 제안→실제 배분→수행까지 연결되는지 비교한다. 원래 사회적 선택은 확률적이므로 한 시드 성공을 일반화하지 않는다. 공개 관계갈등 발생 여부와 적절한 합의도 함께 보고한다. 적격하지 않은 시작 상태에서 C0/T1/T2/T3 개입은 실행하지 않는다.

연구 설계 자체의 한계도 남는다. `local_decisions.WORK`는 선택별 상대 작업/effort를 연구자가 고정한 절차적 비용이다. 실제 작업 시간은 stress/work_rate에 따라 달라지지만 비용의 종류가 전부 에이전트 협상에서 출현하는 것은 아니다. 이것을 자연 발생 업무비용의 경험적 모델로 주장할 수 없다. 독립 업무량·보호 캘린더·필수 문서·고정 회의의 민감도와, 자율 협상 환경에서도 같은 현상이 나오는지는 별도 연구 과제다. 이번에 근거 없이 이 구조까지 재작성하지 않았다.

## 산출물과 재현

- 구조화 근거: `docs/research/baseline/v20_structural_diagnosis.json`.
- 실행/원문 참조/틱별 연결/통합 실행: `runs/diagnostic-v20-offline-20261226/`.
- 원본 해시와 comparison: 위 디렉터리의 `historical/comparison.json`.
- 출처 단독 재생: `source_replay.json`, `scripts/replay_source_audit.py`.
- 전체 로그 분석: `scripts/analyze_causal_logs.py`.
- 새 구현: `agent/grounding.py`, `agent/agent.py`, `agent/workflow.py`, `agent/human.py`, `loop.py`, `models.py`, `storage.py`, `local_decisions.py`, `scripts/run_adaptive_baseline.py`.
- 검사 조건: `tests/test_v20_grounding.py`.

```bash
.venv/bin/python scripts/analyze_causal_logs.py --repo . --out /tmp/cd-audit-reproduction
.venv/bin/python scripts/replay_source_audit.py --repo . --audit /tmp/cd-audit-reproduction --out /tmp/cd-source-replay.json
.venv/bin/python -m pytest tests/test_v20_grounding.py -q -p no:cacheprovider
```

해결 완료: 행정 의제를 새 개인 행위로 평가하는 경로, 출처 저장, 사실 참조 검증 장치, 전달된 결정 상태 보존, 캘린더/평가 토글 분리. 미완료: 자유 서술의 의미 정확성, 반복 보상 교정, 실제 LLM의 권한 혼동·교착 감소, 공개 갈등의 인과적 설명, 개입 효과 검증. 이번 변경을 “갈등 베이스라인 확보 성공”으로 보고하지 않는다.
