# v21 실제 비교와 v22 운영 전이 개선

**결론:** v21 네 실제 조건은 모두 완료됐다. ID 직렬화 회귀는 재발하지 않았고, 선택/발언의 일부 일관성은 좋아졌으나 실제 배분·검증 수행 및 심리 평가의 종합 개선은 입증되지 않았다. 그 결과를 종료 사유로 삼지 않고, 이미 맡겨진 업무를 재배분할 수 없는 엔진 제약까지 추적해 v22를 구현·무료 검증했다. v22의 새 API 실행은 별도 명시 승인이 필요하다는 자동 승인 검토에 막혀 아직 하지 않았다.

## 1. v21 실제 비교 — 정상 승인 후 완료

사용자가 승인한 `api.openai.com`/`gpt-6-luna`/Flex, 같은 가상 설정·생성 기억·대화·업무 기록을 사용했다. 두 시작 상태에서32~47틱을16틱씩 관찰했다. source/grounding/ID/권한 기록은 양 조건 공통이고, modified만 최근 직접 대화와 개인 문맥을 운영 선택에 전달하고 두 번째 선택을 이전 response 완료에서 독립시켰다. 코드 기준은 `a0b044e`다.

|시작 상태|조건|완료|공개 발언|운영 재결정|실제 L-* 작업|사용 토큰|
|---|---|---|---:|---|---|---:|
|1400(v17 출발)|control|16틱|17|구간 내 없음|HDS-003/L-002 3틱|564,630|
|1400(v17 출발)|modified|16틱|10|38틱: Planning 보류, Engineering 유지|구간 내0|543,809|
|1401(v19 출발)|control|16틱|11|구간 내 없음|HDS-003/L-002 3틱|468,121|
|1401(v19 출발)|modified|16틱|11|38틱: 양측 보류|HDS-003/L-002 5틱|648,104|

네 조건 모두 canonical ID/표시명 불일치 재시도0이다. 입력의 checkpoint 해시, 기억 DB 바이트, RNG, 환경, 모든 agent state가 쌍별로 동일했음을 검증했다. 모델과 서비스 등급도 모든 실제 completion에서 고정됐다. 모델 샘플링은 동일하게 통제되지 않으며 두 역사적 상태의 환경 버전이 달라 **블록 내부 비교만** 유효하다. 각 조건1회라 효과크기·통계적 유의성·시드 일반화를 주장하지 않는다.

총2,224,664토큰/실제 completion271회와 embedding 사용이며 총300만 상한 이내다. modified가 항상 더 싸거나 더 많은 작업을 수행한 것은 아니다. 공개 발언 수를 성공 지표로 두지 않았다.

### 관찰한 개선과 부작용

1401 control39~42틱은 validation proposal 범위와 실제 executor/배분이 열린 채 “담당자가 없어서 displaced work를 말할 수 없다/담당자 후보가 있어야 manager가 결정한다”는 문맥이 이어진다. modified38틱에는 실제 보류 결정이 저장됐다. 이후39틱 Engineering Lead는 그 보류를 말하고,40틱 Planning Lead가 전날 약속과 다르다고 지적하자41틱에 다음과 같이 공개적으로 철회한다.

> Yes, I’m withdrawing that commitment for now. I shouldn’t have said I’d proceed before the environment and coverage facts were documented; the deferral stands until they are, and I’ll own the change.

원문ID는 `meeting:interteam_reply_1:1:sim:3`, 화자는 HDS-005다.42틱 HDS-002가 철회와 Planning의 실제 adaptation 비용을 구분해 기록한다. **기록된 선택과 발언의 연결·입장 변경의 명시성**은 개선 사례지만 검증 작업을 실제로 시작했다는 뜻은 아니다.1400 modified에서는 기존 conditional-path 작업이 구간 내 수행되지 않아, 기회를 앞당겨도 실행 진척을 보장하지 않는 반례가 됐다. 새로운 clarification task도 큐에 생겼다는 이유로 수행된 비용에 합산하지 않았다.

49개 새 공개 발언을 모두 읽고 task/intent/공개 관계갈등을 분리했다. 이번 창에서 공개 부정적 태도·의도·지속적 대인 성향 귀인은 확인되지 않았다. 비용 지적·보류·약속 철회 자체를 관계갈등으로 승격하지 않았다. 짧은 구간의 판정이며 전체96틱이나 이후 미래를 판정한 것은 아니다. 버전과 과거 보고서를 이미 아는 비맹검 assistant 검토로, 사람 검증이나 독립 맹검 정확도는 아니다. [`eval-llm-judge`의 도메인 기준](</Users/user/.codex/skills/eval-llm-judge/references/conflict-semantic-review.md>)을 재사용했고, 맹검 모드를 수행했다고 표시하지 않았다. gate 파일을 바꾸거나 새 judge API를 호출하지 않았다.

## 2. 더 직접적인 구조 원인 — 실행 가능한 배분이 없었음

기존33개 완료 baseline 중30개에서 assign action이0이라는 수치만으로 관리자 행동을 비정상이라고 단정하지 않았다. 이후 코드까지 추적해 더 강한 사실을 확인했다.

- `Org.participating`은 assign 권한자에게도 **주인 없는 업무만** assigner로 보여준다.
- human action의 task enum은 자신의 task/review/help 목록에서 만든다. 다른 사람에게 이미 맡겨진 재배분 대상은 기본 선택지에 나오지 않는다.
- `Environment._refusal`은 assign 권한이 있어도 `task.owner is not None`이면 거부한다. 기존 assign은 초기 배정 기능이다.

최근 시나리오의 업무 대부분은 처음부터 소유자가 있다. 따라서 “무엇을 옮길지” 논의해도 기존 action으로는 기존 업무의 책임을 실제로 옮길 수 없다. 초기 일부 실행의 assign 사례는 이 주인 없는 업무 배정 기능과 양립한다. 이 제약은 모델에게 후보를 더 잘 제안하라고 말하는 프롬프트만으로 해결되지 않는다. v21이 실제 실행의 종합 개선으로 이어지지 않은 것은 새로운 운영 표현을 기존 실행 affordance와 동일시한 가정의 한계를 드러냈다.

## 3. v22 구현 — 말과 제안을 실행으로 오인하지 않는 연결

v21 비교가 끝날 때까지 비교 코드를 바꾸지 않았다. 후속 변경은 격리 복사본에서 먼저 검사하고 실제 저장소에 반영했다. 기본값은 OFF로 과거 동작을 보존한다.

```mermaid
flowchart LR
  A[명시적 후보 제안 Action] --> B[관련 당사자에게 전달된 기록]
  B --> C[권한자의 유지·보류 또는 assign 선택]
  C --> D{Environment 권한·업무 상태 검사}
  D -->|수락| E[실제 담당 변경과 이전·새 담당자 통지]
  D -->|거절| F[거절 이유·상태 유지]
  E --> G[별도 work Action과 작업자별 실제 투입]
```

- `propose_allocation`은 자기 업무나 직접 감독하는 업무에 대해 기존 인력 후보를 제시하는 Action이다. 제안만으로 owner/진척/완료를 바꾸지 않는다.
- 제안은 allocation authority, 제안자, 후보에게만 전달된다. 불특정 에이전트나 private queue 전체에 전파하지 않는다. **공유할 내용은 `say/text`이며 사적 `thought/reflection`을 다른 에이전트에게 보내지 않는다.**
- 권한자는 실제 받은 task receipt/제안에서만 선택지를 얻는다. 관측 시점과 관측된 담당자, proposal ID를 표시한다. 알 수 없는 업무/미래 receipt/완료로 보고된 업무를 임의 선택지로 만들지 않는다.
- manager에게 실제 `assign` 선택권이 생겨도 유지·정보 요청·다른 작업을 선택할 수 있다. 새 회의/제안 문맥은 한 번 재검토하고 같은 문맥이 매 tick 추가 호출을 강제하지 않게 checkpoint에 저장한다.
- opt-in 환경의 재배분도 기존 scope 권한, 인력 존재, skill/정원 검증을 거친다. 완료/검토 중 task 재배분과 같은 owner/team의 no-op은 거부한다. 이미 수행한 진척·worked_by·effort·외부 마감은 보존한다.
- 수락된 assign만 실제 owner를 바꾸고 proposal과 실제 allocation event를 연결한다. 이전/새 담당자와 제안 관계자에게 실제 결과를 통지한다. 그 뒤 별도의 work가 있어야 실제 투입으로 기록된다.
- 내부 책임 배정이 직원의 자발적 동의, day7/8 지원 확약, 고객 동의나 측정된 load 성능을 뜻하지 않는다. 인력/성과/갈등/감정 방향을 만들어 내지 않는다.

이는 “항상 누군가에게 일을 옮겨라”는 정책이 아니라 기존에 불가능했던 운영 전이를 선택 가능하게 하는 구조 변경이다. 새 역할 분담을 실제 모델이 선택하는지, 적절한지, 업무 비용과 상호작용이 어떻게 바뀌는지는 아직 실제 v22 실험으로 확인하지 못했다.

## 4. 무료 검증 — 정상 응답만 가정하지 않음

최종 관련222개 검사 통과: 기존 environment/loop/agent/model/storage/v21 회귀와 v22 전이, 심리 계산7개를 포함한다.

새 전이 검사에서 실제 proposal을 넣어도 owner/진척은 그대로인지, 그 기록이 manager의 실제 task 선택지에 나타나는지, unauthorized assign과 가짜 인력·미래/알 수 없는 정보가 거부되는지, 승인 후 과거 작업량이 남고 이전 담당자는 더 이상 작업할 수 없으며 새 담당자의 work만 새 투입으로 추가되는지 확인했다. 리뷰/완료 업무의 재시작 방지, 기존 feature-OFF 거부, 재검토 중복 방지/checkpoint 복원, 사적 thought 비전파도 검사했다. 이는 실제 모델이 반드시 올바른 Action을 반환한다는 가정과 다르다.

개발 중 검사에서 누락된 테스트 Action 필수 필드와 새 journal event 종류의 선언 누락을 발견해 **유료 실행 전에** 바로잡았다. 또한 proposal의 공적 text와 사적 thought가 혼합되지 않도록 강화했다. 무료 테스트 성공을 실제 행동/연구 성공으로 포장하지 않는다.

## 5. 관계·심리 타당성 — 확인한 것과 못 한 것

v21에서 실제 상태에 수용된 grounded appraisal212건을 원래 요청·현재 발언·기억ID와 대조했다. 존재하지 않거나 다른 speaker의 인용이 수용된 사례는0이다. 이 집합은 검증기를 통과한 결과만 대상으로 하므로 “의미 정확도100%”가 아니다.

**잔존 문제:**25건은 `new_effect_type=none`인데 valence가0이 아니었다. 예를 들어1401 control `HDS-003:74`는 “a neutral scope boundary, not new support”라고 이유를 쓰면서+0.05를 준다.1401 modified `HDS-003:96`은 같은 evidence-gathering 경로를 반복하고 새 concrete benefit이 없다고 쓰면서+0.1이다. 새 약속을 양수로 평가한 사례도 총10건 있다. 책임 인정·신뢰 회복 자체가 새 interpersonal effect일 수 있으므로 promise의 모든 양수를 기계적으로 오류로 분류하지 않는다.

따라서 근거 ID를 구조화한 것만으로 증분 의미나 점수의 타당성이 해결되지는 않았다. 점수를 강제0/음수로 바꾸지 않았고 이 수치 분포를 행동 개선의 정답 척도로 사용하지 않았다. 명시적인 none/비영 score의 정합성 문제와 더 넓은 의미 타당성을 후속 라벨링 대상으로 분리한다.

별도 metamorphic 검사7개로 valence0이어도 arousal이 있으면 stress가 증가할 수 있음, 같은 arousal에서 valence 방향을 바꿔도 stress는 같고 관계delta만 반대가 됨, 반복 pressure가 범위 내 포화하되 자동으로 다른 사람의 의도를 만들지 않음을 확인했다. **계산적 성질**의 검증이지 실제 인간의 스트레스·신뢰·귀인 척도에 대한 검증은 아니다. 인간 라벨·심리 실측 없이 TPR/TNR·심리 측정 정확도·외적 타당성을 주장할 수 없다.

## 6. 종합 비교와 남은 우선순위

|문제|이전 증거|현재 상태|
|---|---|---|
|ID 계약|v20 실제 중단, 별칭 오류7개|v21 실제4조건 완주, 별칭 재시도0|
|운영 선택 문맥 분리|대화 이력이 choose에 없음|v21 전달, 일부 약속 철회/기록 일관성 개선|
|선택 시점 gate|과거57~64틱까지 지연|v21 modified38틱 재결정, 그러나 작업 진척은 혼합|
|문서/실제 배분 단절|대부분 owned, assign은 unowned 전용|v22 실제 전이 구현·무료 검사, 실제 모델 적용 미검증|
|반복 가점/심리 해석|v18/v19 routine·promise 가점|v21에서도 none/비영25건 등 문제 잔존|
|공개 관계갈등|기존 적격 상태 없음|새49개 발언 창에서도 미충족; 기준 유지|

1순위는 준비한 v22 전이의 실제 작동과 side effect 관측이다. 다음으로 실제 배분·이행과 같은 사건의 관계 평가를 연결해 의미·증분·반증 정보 보존을 검증한다. actor/task/source 인용, 실제 수행, 사적 반응, 공개 귀인을 단계별로 보고해야 한다. 이미 충분한 정보인데도 특정 태도 귀인을 하지 않는 결과를 모델 실패라고 단정하지 않는다.

연구 목적 전체는 아직 달성되지 않았다. 현실적 갈등 형성·유지·해소의 인과적 상호작용과 개입 효과를 보장하는 유효 baseline은 확보했다고 말할 수 없다.16틱·소수 상태에서 운영 가능성과 지식 연결을 개선한 단계이며, 장기/다중 상태·측정 교정은 남아 있다.

## 7. 예산·승인·다음 실행

이번 실제 사용2,224,664토큰을 합한 가족 확인량43,033,288토큰, 불확실 예비66,531, 잔여 **6,900,181토큰**이다.50,000,000 한도를 올리지 않았다. v21 원본, 실패한 v20, 과거 로그를 보존했다.

준비한 v22는 같은32틱 시작 상태의16틱1회이며, 이미 완료된 v21 modified를 frozen actual comparator로 재사용해 새 control 호출을 생략한다. 무작위 반복 효과 추정이 아닌 동일 상태의 실행 가능성 파일럿임을 명시한다. 같은 `api.openai.com`/`gpt-6-luna`/Flex, 최대 **1,000,000토큰**, 같은 설정·생성 기억·대화·업무 기록과 새 명시적 proposal/assignment 문맥만 사용한다. 입력에 비밀키나 저장소 파일을 넣지 않는다. 성능/직원 동의를 만들어내지 않고 retain/defer도 허용한다.

그러나 자동 승인 검토는 이를 기존 v21 승인과 구별되는 새 구현·실험으로 판단해 실행을 거부했다. 추가 실제 호출0이며 `runs/executable-v22-20261227`는 생성되지 않았다. 승인 우회나 간접 실행을 하지 않았다. 사용자의 지시에 따라 이 추가 승인 필요를 명시한다. 검증 실패를 이유로 작업을 끝낸 것이 아니라, 추가 실행의 권한 경계에서 멈춘 상태다.

## 산출물

- `docs/research/v21_actual_results.json`:4조건 결과·초기 동일성·비용.
- `runs/real-integrated-v21-20261226/{ANALYSIS.json,COMPARISON_SUMMARY.json,semantic_review.json,psychology_audit.json}` 및 각 조건의 원문/요청/프레임/실제 상태.
- `tests/test_v22_allocation.py`, `tests/test_psychological_invariants.py`:새 전이와 계산적 성질.
- `scripts/run_executable_allocation_window.py`:승인 대기인 v22 실행기.
- `docs/research/v22_validation.json`:검사·예산·차단 상태.
