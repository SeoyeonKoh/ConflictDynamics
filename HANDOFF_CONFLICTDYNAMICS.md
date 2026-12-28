# ConflictDynamics 세션 handoff

> **과거 기록이다. 더 이상 고치지 않는다.** 현재 상태는 `~/Desktop/고려대학교/KUBIG/02_컨퍼런스/실험현황.md`에 있다.

## 현재 최우선 — 2026-12-27 v24 최종 완료

이 절이 아래 v23 실행 전/v22/v19 당시 기록보다 최신이다. 아래의 ‘미실행·다음 작업·남은 예산’은 당시 기록으로 읽는다. **v23/v24를 중복 실행하지 말 것.**

먼저 [인수인계 읽기 안내](docs/research/HANDOFF_READING_GUIDE.md), [v24 설계·결과](docs/research/v24_actionable_interventions.md), [최종 전체 보고서](runs/actionable-interventions-v24-final-20261227/FINAL_RESEARCH_REPORT.md)를 읽는다. 안내 문서에 v9~v24 목적·검토 보고서·원자료 읽기 순서가 있다.

- v24 최종 실제 폴더: runs/actionable-interventions-v24-final-20261227. 동일60틱 상태의 주요12틱/부차16틱 완료. C0는 기존 궤적 재사용, 새 T1/T2/T3 각1회.
- T1 무변경·미완료, T2 원담당자+기한74 대안·66틱 완료, T3 실제 QA 이전/수행 후 관리자 철회·65틱 완료. C0는70틱 완료. 개입 우열·전체 갈등 해소를 입증하지 않았다.
- 신규 API2,201,251. 전체 확인49,155,037 + 불확실성 예약66,531, 잔여778,432/5천만. 추가 $5에도 상한 유지. 현재 v24 미정산0.
- 15:30:01 KST 종료. 유료 실행 PID72041/73712/74249 종료 확인. 과거 PID를 현재 진행으로 해석하지 않는다.
- 무료37건/lint 통과. 실제 재배분과 후속 철회는 관찰했지만 실제 비용 이후 심리·관계 인과 고리는 미확증. 별도 심리요인 실험은 여전히 미실행/승인 필요.
- 원문·실패·복구·이전 코드 보존. 남은 예산만으로 새 유료 실험을 시작하지 않는다.

### 완료된 실행과 완료 후 무료 수정의 구분

|버전|완료 범위|의의와 한계|API 토큰|
|---|---|---|---|
|v23|새 C0/T1/T2/T3 각20틱,11:23:25 KST 완료|현행 유지 공통안이라 추가 배분 효과 평가 불가; 동일 T3 기술 복구 완료|3,175,505|
|v24|새 T1/T2/T3 각16틱,기존 C0 재사용; 주요12/부차16틱,15:30:01 KST 완료|실제 기한·배분·수행·반대·철회 관찰; 개입 우열·실제 부담 이후 심리 인과는 미확증|2,201,251|

합계5,376,756/승인5,500,000토큰. v23/v24 CRAFT 점수는 미산출이다. 버전별 완료 보고서는 docs/research/v23_autonomous_interventions.md, v23_T3_recovery.md, v24_actionable_interventions.md다.

그 뒤 커밋3cec6d3에서 추가된 기본 OFF 기한 상태 표시·잔여 진척 재계획은 무료 검증만 했다. docs/research/v24_followup_deadline_and_replan.md를 확인한다. 기록된 v23/v24 데이터에 적용된 변경이 아니며 실제 LLM 개선으로 보고하지 않는다. 현재 작성 중인 docs/research/final_report/ 자료와도 구분한다.

---

## 역사적 기록 — v23 실행 전 승인된 관리자 개입 수준 비교

`docs/research/v23_autonomous_interventions.md`, `conf/research/v23_managerial_levels.yaml`,
`runs/autonomous-interventions-20261227`를 먼저 확인한다. 사용자는 자연 갈등 gate 없이
C0/T1촉진/T2비구속권고/T3구속결정 각1회·20틱 실행을 명시 승인했다. T2/T3 후보는 동일.
최대550만 토큰, completion800/embedding400/HTTP1600, 기존5천만 내에서 실행한다.
기존 책임 인정/복구 T2와 별도32회 심리요인 실험은 실행하지 않는다.
독립 worker의 PID/로그/HEARTBEAT/STATUS가 실제 진행의 기준이며 중복 실행하지 말 것.


## 역사적 기록 — v22 실행 후 인과 감사

이 절이 아래 v19 시점의 역사적 handoff보다 최신이다. 먼저
`docs/research/v22_causal_review.md`, `v22_causal_validation.json`,
`v22_appraisal_factor_protocol.json`을 읽는다. 수정 전 v22는 `b471d92`에 보존했다.

- 승인된 실제 v22: `runs/executable-v22-20261227`,32~47틱 완료,744,993토큰/88 completion,
  gpt-6-luna/Flex only. 실제 proposal/allocation0이나 **47틱 raw proposal1회**가
  people→target 변환 누락으로 거절돼 retry work로 바뀜. 모델의 제안 의도 부재로 해석하지 말 것.
- 현재 변경: 단일 후보 변환/공통 plan-act 행동 계약, 실제 배분 actor와 전이 시점의 작업자별
  이력, owner 변경의 중립 기억/의미 변경 재검토, 기본OFF `causal_state_context`.
  마지막 것은 appraise/choose 공통 JSON에 현재 자신의 상태만 전달한다.
- 무료295개 검사/Ruff 통과. 실제 실패 응답 NoAPI 재생 성공. 재생의 후속 assign/work는
  검사자가 넣은 기능 입력이며 실제 모델 행동이 아니다. 수정 후 실제 행동 개선은 미입증.
- v21+v22 수용 appraisal272건/요청79회/운영 선택6회를 결합. 원응답→기억 점수와
  관계delta 재구성 불일치0. v22는 positive16/zero43/negative1, none/비영2건.
  같은 발언 ID 중복 가점0. 의미적 반복/약속-수행 혼동은 남고 인간 타당성은 검증되지 않음.
- 후속32회 지침×과거 해석 이력 비교는 최대250,000토큰으로 본 v22와 합994,993≤100만,
  전체5천만 이내로 준비했으나 **자동 승인 검토가 별도 유료 API 실험이라며 거절**했다.
  실제 호출0, `runs/v22-appraisal-factors-20261227`는 생성되지 않음. 사용자에게 별도
  명시 승인을 요청했다. 새 명시 승인이 도착하기 전 재시도/간접 실행하지 말 것.
- 확인 사용43,778,281 / 불확실 예비66,531 / 잔여6,155,188토큰. v17 별도26,958과
  v19 39,573을 보존하고 새 세션에서 재계산한다. 기존 기준의 유효 baseline/개입은 미확보.


## 역사적 기록 — v19 시점 새 세션 첫 요청

이 파일과 아래 핵심 문서를 먼저 읽고 기존 로컬 작업을 이어가라. 현재 사용자는 새 에이전트의 v19 원인 감사까지 완료한 상태에서 세션을 옮겼다. **v20 수정·실행은 아직 하지 않았다.** 과거 실행/설정/원문/실패 이력을 덮어쓰지 말고, 현재 프로세스·브랜치·미커밋 변경부터 확인하라.

## 저장소와 작업 환경

- 로컬: `/Users/user/.codex/visualizations/2026/11/06/01a1b1bc-4538-7d61-af9f-427433c38b59/ConflictDynamics`
- GitHub: https://github.com/SeoyeonKoh/ConflictDynamics
- 브랜치: `experiment/handoff-baseline`
- handoff 작성 직전 HEAD: `c04b13b` — 독립 원인 감사 보관. 당시 working tree clean. 이 handoff 커밋은 그 다음이다.
- Python: 저장소의 `.venv/bin/python`. detached 실행 시 이 경로를 `.absolute()`로 사용하고 symlink를 resolve하지 말 것.
- 실행 도구가 ENOENT를 내면 실제 존재하는 workdir, `shell=/bin/zsh`, `login=false`를 명시한다. 기본 cwd는 다른 스터디 저장소일 수 있다.
- `.env`에 기존 API 키가 있다. 내용/키를 출력하지 말 것.
- `AGENT.md`, `AGENTS.md`, `CLAUDE.md` 실행 규칙을 읽는다. Stacklit query/impact 지침, 검증 후 의미 있는 단위 커밋, AI coauthor trailer 금지.
- 현재까지 최신 v19는 완료·종료 상태다. 새 유료 실행을 시작하지 않은 상태로 handoff한다. 사용자의 기존 다른 서버나 caffeinate를 임의 종료하지 말 것.

## 연구 목적·사용자 선호

- 기획–개발의 **출시 범위·성능 불확실성·품질 책임/인수인계 공방**이 실제 업무 선택과 비용을 통해3일 동안 고조되는 베이스라인을 만든다.
- 고객 오픈은 business day7, 기존 payment는 day5. 시뮬레이션3일 끝은 개입 시작 상태를 확보하는 시점이며 오픈 마감과 혼동하지 않는다.
- 300 concurrent staff, p95≤500ms, error rate<1%, day7/8 named incident support가 요구사항이다. 측정된 결과·확정 인력·고객 동의가 아니다. 정확한 수치는 각 resolved config의 required_document_facts를 따른다.
- 대사·반려·적대감·관계 점수 방향을 강제하지 않는다. 타당한 승인·합의·보류도 허용한다. 실험 결과를 성공처럼 꾸미지 않는다.
- 역할은 이름+직책으로 표현하고 ‘관리자’라는 일반 호칭을 남발하지 않는다. 영어 시뮬레이션을 유지한다.
- 짧고 쉬운 **한국어**로 상태를 알린다. 작업 요청은 실제 착수하며 제안/착수를 혼동시키지 않는다.
- 사용자는 여러 번 ‘끝나면 로그 검토→기준 통과 시 동일 체크포인트에서 개입까지 자동 실행’을 승인했다. 다만 무효 체크포인트·예산 초과·종료시각 무시는 허용하지 않았다.
- 이번 마지막 요청은 **새 에이전트+오픈소스 스킬로 원인 분석**이었고 완료했다. 그 분석을 바탕으로 한 새 코드 수정이나 새 API 실험은 아직 없다.

## 갈등 판정 기준: 바꾸지 말 것

- 공개 생성 발언에서 기획/개발의 식별 가능한 상대 개인·팀에 **부정적 태도·의도·지속적인 대인 성향을 귀인한 첫1회**가 임계점이다.
- 욕설/증오/반복2회까지 요구하지 않는다. 간접적인 corporate language도 맥락상 해당하면 인정한다.
- ‘그 선택 때문에 우리에게 비용이 남았다’는 결과 지적만으로는 부족하다. ‘우리 부담을 알면서도 계속 무시한다’ 같은 태도 귀인은 후보지만 실제 원문·맥락이 있어야 한다.
- 상대의 나쁜 의도가 객관적으로 참임을 증명해야 하는 것은 아니다. **공개 귀인 발언이 실제 존재해야 한다.** 사실 오류와 해석/의견을 구분한다.
- private appraisal/관계값/표정/스트레스만으로 공개 트리거를 만들지 않는다.
- CRAFT0.570617은 별도 예측 임계값이며 위 판정의 대체 기준이 아니다.
- 모델 검토는 사람 검증/교정된 정확도로 표시하지 않는다. not_met / not_observable / needs_review를 구분한다.

## 개입 설계

- C0 무개입 / T1 상호이해 중재 / T2 책임 인정·관계 복구 촉진 / T3 팀장 실제 업무 조정.
- 같은 실제 체크포인트의 기억·관계·업무·runtime·RNG를 복제해 분기하고 각 조건96틱을 관찰한다.
- 현재 자동 실행은 **1개 시작 상태×4조건×1회 탐색 파일럿**이다. 정식5상태×4조건×3회=60회와 혼동하지 않는다.
- 현재 v17 2회 + v18 1회 + v19 1회 완료 중 적격 상태 **0/4**. v18 종료시각 만료로 API0회였던 시도는 표본에서 제외한다. 이들로 개입은 시작하지 않았다.

## 완료된 실행과 결과

|실행|경로|결과|
|---|---|---|
|v16 3회|`runs/release-quality-v16-flex-20261225`|선택12개 중11개 증거 대기. 공개 관계 갈등 없음. 이전 독립 검토0후보.|
|v17 pilot1|`runs/adaptive-v17-flex-20261225/baselines/pilot-1`|96틱, 실제 반려0, 상대 선택 유발 기획 작업15분. 공개 관계 갈등 없음.|
|v17 pilot2 seed1401|같은 루트 `baselines/pilot-2`|96틱, 반려56틱/실제 수정90분, 상대 선택 유발 기획 작업210분(같은 선택의 두 round 포함). 공개 관계 갈등 없음.|
|v18 seed1401|`runs/adaptive-v18-flex-20261226-r1/baselines/pilot-1`|96틱. 역할 구분 개선. 상대 선택 유발 기획 작업120분. 개발 후속 제안 시작47틱→review91틱→반려94틱, 실제 수정0분. 공개 관계 갈등 없음.|
|v19 seed1401|`runs/adaptive-v19-flex-20261226/baselines/pilot-1`|96틱. 후속 제안 둘 다22틱 시작, 개발review35/기획38, 기획46/개발47틱 승인. 반려0/수정0. 공개 관계 갈등 없음.|

- v19는13틱 필수 출시 문구 누락,26틱 HTTP400 invalid_prompt로 중단 후 각각 동일 경계에서 재개했다. 마지막 재개 후 추가 transport_error 없이 완주했다. 이력을 없애거나 처음부터 무오류였다고 표현하지 않는다.
- v19 task ID의 `rework` 이름을 반려 후 수정으로 세지 않는다. X 후속 제안 각각9틱은 최초 adaptation 작성이다.
- v18→v19 기획 리드→개발 리드 최종 관계+0.2175→+0.09, 담당자→개발 리드+0.0825→+0.0375. 상승 폭이 줄었다고 평가 정확성이 확보된 것은 아니다.

## 지금까지 코드 변경

- v16: 중복 human task label 식별, 실제 worker별 수정 비용, local lead 선택과 실제 작업 활성화, 로컬 CRAFT 자산+공개 발언만 점수화.
- v17: `decision_scope_grounding`, `decision_recheck_min_tick`. 로컬 준비/기존업무 유지와 오픈 승인 구분, 첫 작업 완료 후 두 번째 기존 선택 호출(추가 호출 없음), 실제 작업·추정 effort·round ledger.
- v18: `person_attribution_context`. 담당자 직접 경험·동일 기존 편향값, 역할 ledger, 누적 관계 appraisal 맥락, 반복 동일 범위 작업 생성 방지. 관계를 직접 낮추지는 않는다.
- v19: `incremental_appraisal_calibration` 및 후속 제안의 실제 작성·검토·수정 캘린더. routine 업무=중립, 실제 새로운 도움=긍정 취지를 복구했으나 모델의 근거/점수 불일치는 남았다.
- 핵심 파일: `src/conflict_sim/local_decisions.py`의 configure_v16~v19, `agent/agent.py`의 appraise/summarize, `agent/workflow.py`, `agent/human.py`, `nightly_design.py`, `loop.py`, `models.py`.
- 신규6개 + 당시 기존106개 검증 후 v19 시작. 이후 불확실 비용 회계 추가 검증52개 통과. 테스트의 가상 반려는 실험 관찰이 아니다.

## 새 에이전트 독립 검토: 최우선으로 읽기

1. `docs/research/v19_independent_review_summary.md` — 짧은 핵심 요약.
2. `docs/research/v19_independent_cause_audit.md` 및 `.json` — 새 에이전트의 상세 근거·최소 수정·조절변수·검증법.
3. `docs/research/v19_vs_v18_final_log_review.md` — 이전 원문 비교.

방법:
- 새 에이전트 `/root/v19_independent_cause_review`, 부모 이력 전달 없음.
- 스킬 `/Users/user/.codex/skills/eval-llm-judge/SKILL.md` 및 `references/conflict-semantic-review.md`. Calibre-Labs/reforge-ai-evals에서 설치·현 도메인에 적응한 버전.
- Phase1: 기존 판정·CRAFT·관계값·코드 없이 공개43건+당시 업무 상태만 읽음. 업무 갈등/반복/부담met, 공개 부정적 귀인not_met. 원문 근거21건 부모 재검증.
- Phase2: Phase1 고정 후 v18/v19 raw appraisals·업무·관계 기록·선택 코드 발췌를 추가로 읽은 **비맹검 원인 감사**. 기존 연구자 보고서는 제공하지 않음.
- 전체 입력·결과·방법은 `runs/adaptive-v19-flex-20261226/independent_review_a/`에 보존. 임시 원본 `/private/tmp/cd-v19-independent-review-a`, `/private/tmp/cd-cause-phase2-a`.
- Phase1의36틱 ‘eight ticks’ 오류 판단은 X 업무의 실제8틱일 수도 있어 확정 오류보다 작업 지시대상 모호성(needs_review)까지 지지됨을 Phase2에서 보완. 원본은 보존했다.

### 새 검토의 상위 원인과 다음 수정 순서

1. **로컬/배분/오픈 결정의 순환대기**: 리드는 팀장이 배분해야 담당자를 정한다 하고, 팀장은 영향 업무·제안 담당자를 먼저 요구한다. 이미 현행 유지 결정이 완료된 상황도 ‘미결정’처럼 말한다. action_type·authority_owner·needed_inputs·proposed_owner/accepted_owner·already_decided_as_of를 구분하는 작은 결정표를 제안했다. 정당한 유지/보류를 막지 않는다.
2. **인물·업무·행정 의제 귀속 오염**: `HDS-002:90`은 HDS-003 발언 평가에 Soyeon 이름을 붙였고, `HDS-006:77`은 기획 비용을 자기 노력처럼 해석했다. `HDS-005:43`은 회의 의제를 상대의 실제 메시지처럼 평가했다. `_open_scheduled_meeting`의 organizer agenda root가 전체 thread와 함께 appraise에 들어가는 경로가 확인됐다. 해당 의제 사례 valence는0이므로 그 사례 자체가 비영 관계delta를 만들었다고 주장하지 않는다.
3. **문서 승인과 실무 실행의 단절**: v19 작성·검토는 빨라졌으나 승인 범위는 제안이고 실제 실행 담당·배분·지원은 계속 미확정이다. proposal/decision_record/execution_result·next_operational_action을 구분한다. 유효한 문서 승인을 억지로 막지 않는다.
4. **반복 약속/통상 조율 가점**: 43틱 약속+0.2,91틱 같은 취지의 미이행 약속+0.25. ‘새 도움이 아니다’는 reason에도+0.1. evidence_ids·new_effect_type·previously_credited_event_id·performed_vs_promised로 증분 근거를 검증하되 점수 방향은 강제하지 않는다.
5. **단계 구분**: 일반 부하/상대가 만든 비용/자기 선택 비용, 실제 부담/private appraisal/public attribution을 분리한다. 편향 activation은 이미 리드1.0·담당자0.8625였으므로 단순히 더 높이는 것을 우선 해법으로 삼지 않는다.

우선 **근거(source/actor/task/worker/as_of_tick) 연결과 권한 결정표**부터. 캘린더와 appraisal 변경은 별도 토글로 분리해 측정 감사와 새 행동 실험을 혼동하지 말 것. 현재 최종 사용자에게는 이 수정 순서를 추천한 상태이며 구현은 아직 안 했다.

## 실행기와 재개

- 기존 독립 실행기를 재사용: `scripts/run_adaptive_baseline.py`, 기반 `src/conflict_sim/nightly.py`/`intervention_trial.py`.
- `--design v17|v18|v19`, `--max-baselines`, `--execute`, `--resume` 사용. 실제 config는 각 run의 plan.json/design.json/pilot_config.json/resolved_config.json에 고정된다.
- v19 config: `conf/research/v19_early_adaptation_flex.yaml`. **종료 시각은 과거 값일 수 있으니 새 실행 전 로컬 시각과 대조할 것.** 무심코 만료된09시 값을 복사해 실행하지 말 것.
- 임의로 현재 v19 완료 설정을 변경해 resume하지 말고, 새 수정은 새 버전·새 root·새 config로 보존한다.
- 실행은 `ALLOW_PAID_API_EXPERIMENTS=1`, **OpenAI Flex only / Standard fallback 금지**. 모델은 현재 config의 `gpt-6-luna` decide/speak 및 `text-embedding-3-small`이다.
- detached `caffeinate -i <absolute venv python> -u ...`, stdin DEVNULL, 로그 새 파일, start_new_session=True. 기존 절전 방지 프로세스를 건드리지 않는다. 사용자는 전원 연결·덮개 열어두기 안내를 받은 상태다.
- 매 실행 종료 요약은 NOTES.md/NOTES.json과 macOS 알림. 백그라운드 채팅 자동발송은 지원되지 않는다고 설명했다.
- 실제 진행은 ADAPTIVE_STATUS.json/NOTES.md 기준. 재사용 Batch의 STATUS/RESULTS에는 구식63/72회 분모와 잘못된 대규모 투영 경고가 남아 있으므로 이번 pilot 진행률로 해석하지 말 것.
- 공개 의미 판정은 기존 Flex 모델의1차+긍정 후보 문맥 확인2차이며 미교정 모델 관찰이라고 표시한다. 정확한 공개ID/원문·당시 상태 검증 후에만 분기한다. gate의 trigger_quote는 원문 전체여야 기존 checkpoint prepare가 수용한다.

## 예산: 절대 임의 증액 금지

사용자가 전체 **50,000,000토큰** 상향을 명시 승인했다. 마지막 확인:

|실행 root|확인 사용 토큰|
|---|---:|
|factorial-night-20261224|23,958,872|
|release-quality-v16-flex-20261225|6,705,777|
|adaptive-v17-flex-20261225|5,056,105|
|adaptive-v18-flex-20261226 (만료 시작)|0|
|adaptive-v18-flex-20261226-r1|2,236,340|
|adaptive-v19-flex-20261226|2,232,554|
|합계|**40,189,648**|

- 불확실 비용 예비분 **66,531** = v17 안전 정지 때26,958 + v19 HTTP400 때39,573.
- 실제 확인량과 예비분을 제외한 잔여 **9,743,821토큰**. 새 세션에서 반드시 재계산.
- v17 원래 예비분: `CONSERVATIVE_CHARGE_RESERVE.json`에 있고 당시 child cap에서 이미 별도 차감했다. v19 예비분은 `budget_uncertainty.json`으로 SharedBudget.previous 및 후속 family_budget의 사용 가능량에서 차감한다. **v17의 별도26,958을 다음 예산 계산에서 잊지 말 것.** 중복 차감도 피한다.
- `usage_in`은 확인 사용량이며 불확실 예비분을 실제 청구처럼 표시하지 않는다. 예비분을 기록 없이 없애지 않는다.
- child budget은 기존 root를 부모로 묶고 family lock/이전 audit/형제 실행을 계산한다. 예산 이력을 초기화하거나 새 root라는 이유로 새 전체 한도를 쓰지 않는다.
- 남은 예산은 새 베이스라인+4조건96틱 전부에 부족할 수 있다. 기존 실행기는4×베이스라인 사용량으로 보수적으로 사전 추정하고 부족하면 체크포인트만 보존한다. 통과 상태도 없이 개입을 실행하거나 임의 증액하지 않는다.

## 처음 해야 할 일

1. 위 로컬 repo에서 branch/status/현재 프로세스/예산을 확인한다. 최신 결과를 덮어쓰지 않는다.
2. 독립 검토 요약·상세를 읽고, 다음 사용자의 요청을 확인한다. handoff 자체를 v20 유료 실행 승인으로 해석하지 않는다.
3. 수정 요청이 오면 source_kind와 actor/task evidence 연결, 권한 결정표를 우선 구현·무료 검증하고 버전 고정한다. 대사/적대감 유도와 사실 오류 교정을 구분한다.
4. 승인 범위 내 새 Flex 실행 시 실제 호출과 진행을 확인한 뒤 ‘시작했다’고 말한다. 오류로 멈추면 정확한 원인과 완료/미완료를 구분하고 사용자가 물을 때까지 몰랐던 것처럼 방치하지 않도록 실행기 예외 처리도 검토한다.
