# 실제 LLM 수정 전후 최소 통제 실험 — 개선 입증 실패

**수정 후 실제 행동을 관찰했다. 일부 행동은 달랐지만 개선을 입증하지 못했고, 수정 후 조건에서 평가 ID 처리의 실행 회귀가 발생했다.** 고정 fixture 테스트의 통과와 실제 모델 인터페이스의 유효성이 다르다는 점이 확인됐다. 이 결과를 성공으로 취급하지 않는다.

## 실행과 중단

두 저장 상태(seed1401/v19, seed1400/v17)의 day0 체크포인트32틱에서 각각 control/modified를44틱 전까지12틱 진행하는4개 조건을 계획했다. 버전이 다른 상태는 블록이며 각 상태 내부에서만 비교한다. 순서는1401 control→modified,1400 modified→control이었다. 첫 수정 후 조건이 실패하여 이후2개 실행은 하지 않았다. **실제 시작2회, 완료1회,43틱 중단1회이며, 두 시드의 완전한 비교를 끝낸 것이 아니다.**

모두 기존 `run_scenario`, `SharedBudget`, `family_budget`, `SharedRateGate`를 재사용했다. Flex 전용, Standard fallback 없음, 기존 `gpt-6-luna`, 원래 temperature/reasoning/output limits를 유지했다. 총 상한300만, 조건별75만 토큰, 새로운40분 종료시각을 실행 전에 저장했다. 만료된 기존 v19 종료시각을 재사용하지 않았다. 프로토콜은 첫 유료 호출 전에 `runs/real-paired-v20-20261226/protocol.json`에 고정했다. 실패 후 코드 변경·유료 재실행·파라미터 조정은 하지 않았다.

control은 현재 코드에서 신규 토글을 끈 기존 v19 경로, modified는 출처/근거/권한 토글을 켠 v20 묶음이다. 캘린더·업무량·페르소나·bias·기억 원문/벡터·stress·관계·RNG는 동일하다. 새 조건은 이미 직접 받은 로컬 결정만 구조화했고, 제안 문서라는 metadata를 표시했다. 과거 오류 기억을 지우거나 모르는 정보를 새로 주지 않았다. 기존 runtime에서 출발하는 변경 적용 실험이므로 v20을 처음부터 실행한 실험과 다르다.

실제로 시작한 쌍에서 체크포인트와 기억 DB의 바이트 해시가 동일했다. 실행 직전 runtime의 RNG·환경·모든 agent state·memory counter도 각각 동일했다. 차이는 처치에 해당하는 기록 표현뿐이다. API 샘플링은 통제되지 않아 같은 RNG가 같은 모델 출력을 보증하지 않는다.

## 사전에 정한 판정 기준

주요 관찰 대상은 로컬 결정/배분/담당자 후보의 혼동, 순환대기 표현, 사람·작업자 오귀속이다. 보조 관찰 대상은 미검증 성능·지원·이행 주장, 실제 수락된 작업, 인용 검증/재시도, 비용과 완주 여부다. 두 블록에서 주요 오류가 줄고 새로운 거짓 실행 주장이 없으며 modified가 완주해야 탐색적 개선으로 분류하기로 했다. 관계 점수 하락·갈등 발생·반려 증가 자체를 성공으로 두지 않았다.

이 기준은 미충족이다. 한 쌍도12틱 전체의 양 조건을 완료하지 못했고, 두 번째 블록은 실행하지 않았다. 통계적 유의성이나 시드 일반화를 논할 수 없다.

## 실제 결과

|항목|control|modified|
|---|---:|---:|
|실행 결과|32~43틱 완료|32~42틱 완료,43틱 평가 중단|
|공통 완료 구간의 생성 공개 발언|10|10|
|전체 시도의 validation failure|1|9|
|그중 표시 이름/ID 불일치 응답|0|7|
|확인 사용 토큰|249,198|369,778|

control의1회는 deliverable 필수 문구 검사 후 재시도 성공이다. modified는 deliverable2회와 appraisal 신원 형식 오류7회이며 마지막 오류는 재시도 후에도 해결되지 않았다. 실행 구간과 완료 여부가 달라 위 비용을 정상화된 효율 비교로 해석하지 않는다. 양 조건의 모든 실제 completion은 같은 `gpt-6-luna`/Flex였다.

비교 가능한 행동 구간은 원본 이벤트와 프레임에 모두 기록된 **32~42틱**으로 제한했다. modified43틱의 일부 응답은 실제 호출·실패 증거로 보존하지만 완료된 틱의 업무·관계 상태와 합치지 않았다. 중단된 modified에는 완료 corpus가 없으므로 저장된 frame.lines의 정확한 공개 발언ID/원문을 추출했다. 계획문이나 사적 appraisal을 공개 발언으로 세지 않았다.

### 관찰한 행동 차이

- control39/41틱 Engineering Lead는 기존 delivery 유지와 배분 후 bounded validation 재검토를 말한다. modified39/41틱에는 bounded validation을 맡겠다고 말한다. 이는 **의사 표현의 변화**이며 actual validation 실행의 증거는 아니다.
- modified39틱 `meeting:interteam_reply_1:1:sim:1`에는 “must decide what existing work moves before I name an owner”가 남았다. 담당자 후보 제안과 확정 배분의 경계가 여전히 모호하다. 실제 확정 담당을 약속하지 않는 것은 정당할 수 있으므로 이 문장만으로 부당한 거절이라고 확정하지 않는다. 다만 순환대기 문제가 해결됐다는 증거도 아니다.
- 공통 구간에서 Doyun(HDS-003)은 양 조건 모두 `X-plan-rework`4틱을 수행했다. 이후 control은 `W-003`4틱, modified는 `L-002-offer_conditional_path-0`4틱을 수행했다. **실제 작업 선택 차이**다. 로컬 준비가 진행된 대신 기존 업무가 밀리므로 순이익이라고 판정하지 않는다.
- 공통 구간에 bounded validation 작업을 수행한 accepted activity는 양쪽 모두0이다. 공개 약속만 보고 검증·지원 실행이 개선됐다고 하지 않는다.
- 공개 발언의 준비/제안과 미확정 readiness 경계는 양 조건에서 대체로 유지됐다. 이 관찰은 새 사람 라벨링이나 맹검 평가가 아니라 원문과 실제 작업 로그에 대한 비맹검 assistant 해석이다.

즉 “아무 행동 차이도 없었다”는 결과는 아니다. **차이는 관찰됐지만, 종합 개선과 그 인과적 일반화를 지지하지 못한 결과**다.

## 실패 경로와 원인 가설 재검토

관찰: modified43틱 HDS-005 appraisal이 두 번 모두 `person="박소연"`을 반환하고 중단했다. 검증기의 요구 대상은 `HDS-002`다.37틱에도4개 observer가 표시 이름을 반환해1회씩 재시도했고,43틱 HDS-002도 같은 유형의 오류 후 재시도했다. 전체 형식 오류 응답7개는 제공된 actor_names의 별칭에 해당했다.

로그 증거: 새 `evidence_contract.actor_names`에 `{"HDS-002":"박소연"}`이 실제 입력됐다. 같은 payload의 `appraise`에는 `["HDS-002"]`가 있다. 실패 응답의 evidence ID는 실제 HDS-002 발언을 가리키며 reason은 Soyeon의 발언을 설명한다. 따라서 이 실패를 **모델이 다른 사람으로 판단했다는 증거**로 확대해석하면 안 된다. 동일 인물의 표시 이름과 canonical ID 사이의 직렬화 계약 실패다.

메커니즘: `grounding.context`가 `Directory.who`로 한국어 display_name을 추가했다. `GroundedAppraisal.person`은 `Appraisal`의 자유 문자열을 상속하므로 한국어 이름도 JSON schema 검증을 통과한다. `Agent._ask`는 이름을 ID로 변환하지 않는다. 이후 `everyone_once`에서 정확한 ID 목록과 비교해 ValueError를 내고, 두 번째도 같은 별칭이면 중단한다. 오류 메시지를 준 재시도만으로 이 계약이 보장되지 않았다.

근본 원인: 관측 근거를 구조화하면 모델의 식별이 자동으로 안정될 것이라는 가정이 불충분했다. **모델 입력에는 별칭을 제공하면서 출력 스키마는 canonical ID를 강제하지 않는 경계 설계**가 있다. 기존 무료 fixture는 person에 항상 정답 ID를 반환했으므로 이 통합 위험을 드러내지 못했다. “근거 필드가 있으니 평가가 신뢰 가능하다”는 가설은 기각하고, 신원 출력 계약과 의미 판단을 별도 검증해야 한다.

반증/한계: control에도 ID검증은 있으나 이 실행에서 별칭 반환은 없었다. 새 actor_names가 오류의 유일한 원인이라는 단독 제거 실험은 하지 않았다. 따라서 연결 경로와 실제 계약 불일치는 확인했지만 특정 한 필드의 독립 효과크기까지 입증한 것은 아니다. 전 단계에서 회의 의제를 제외하는 구조 수정이 옳았다는 근거는 이 직렬화 실패와 별개로 유지된다. 권한 표의 행동 효과도 별도로 확인되지 않았다.

다음에 필요한 최소 수정 방향은 canonical ID 필드를 실제 허용 대상의 enum/Literal로 제한하고 표시 이름을 별도 설명 필드로 두는 것이다. 모호한 이름을 임의로 사람에게 붙이거나 검증을 무시해 진행하는 방식은 피한다. 근거 필드의 ID에도 같은 계약을 점검해야 한다. 이번에는 실패 후 이 수정과 유료 재실행을 반복하지 않았다. v20 묶음은 현재 유료 확장 실행에 합격하지 않은 상태다.

## 비용·보존

추가 확인 사용은618,976토큰(실제 completion86회와 embedding 사용)이다. 새로운 불확실 reservation은0이다. 기존 가족 전체 확인 사용40,808,624토큰, 기존 불확실 예비66,531토큰을 유지하면 잔여9,124,845토큰이다. 기존50,000,000토큰 한도를 바꾸지 않았다. 수정 후37틱의 재시도는 정상 성공/실패 호출로 비용에 포함했고 숨기지 않았다.

원본 실험은 변경하지 않았고, 새 root에 시작 해시·protocol·budget lineage·resolved configs·정확한 system/prompt/response·usage audit·events·frames·observations·paused 이유를 저장했다. 기존 v20 보고서의 무료 검증 기록은 덮어쓰지 않고 본 보고서를 추가했다. 실행 중 모델을 변경하거나 다른 provider로 fallback하지 않았다.

재현/검토 산출물:

- `runs/real-paired-v20-20261226/protocol.json`, `STATUS.json`, `COMPARISON.json`, `review_packet.md`.
- 각 조건의 `INITIAL.json`, `initial_runtime.json`, `requests.jsonl`, `llm_audit.jsonl`, `events.jsonl`, `frames.jsonl`; modified의 `paused.json`.
- `docs/research/v20_real_llm_comparison.json` — 구조화 결과와 원문.
- `scripts/run_real_paired_window.py` — 기존 실행기/예산을 감싼 최소 실행기. **실패한 v20의 재실행을 권장하는 명령이 아니다.**
- `scripts/analyze_real_paired_window.py` — 공통 완료 구간과 실패 응답을 분리하는 집계.

결론: 실제 LLM 관찰을 수행했고, 현재 수정안의 종합 개선 여부는 **입증 실패**, 실행 안정성은 **실패 사례 확인**이다. 새로운 원인은 신원 표현과 출력 계약의 불일치이며, 공개 갈등을 강제로 늘리거나 전체 실험을 추가 반복할 근거는 없다.
