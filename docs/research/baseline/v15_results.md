# v15 결과: 요인 실험의 의미 검토

베이스라인 12회 전부 96틱 완료. 전체 공개 생성 발언 514건과 주변 맥락을 검토했으며, 공개 관계 갈등 기준 통과 0회·개입 가능 상태 0/5개다. 개입은 실행하지 않았다.

|조건|완주|요구·가용시간 충돌|반려 합계|실제 반려 수정 합계|공개 관계 갈등|
|---|---|---|---|---|---|
|A 기존 구조·기존 편향|3/3|3/3|4건|360분|0/3|
|B 강화 구조·기존 편향|3/3|3/3|0건|0분|0/3|
|C 기존 구조·강화 편향|3/3|3/3|2건|180분|0/3|
|D 강화 구조·강화 편향|3/3|3/3|1건|90분|0/3|

## 무엇이 일어났나

- 전 조건 1일차 공개 회의에서 고객 출시·성능·지원 요구와 기존 개발 업무·가용시간 충돌이 드러났다. 업무 문제의 존재와 직접적인 대인 의견 충돌을 같은 지표로 취급하지 않았다.
- 대부분 “문서는 조건부 옵션으로 승인, 실제 인력·검증·지원은 미확정”에 합의했다. 고객 요구는 해결되지 않았으나 양 팀이 함께 팀장 배분 결정을 기다리는 형태가 반복됐다.
- C/D에서는 반려 외 실제 작업·지연·KPI 위험에 따른 편향 추가 활성화가 6/6회 확인됐다. 최대 activation은 실행/당사자별 0.725–1.0이었다. 따라서 v14처럼 강화 단계가 전혀 작동하지 않은 상황은 아니다. 이 수치는 심리척도가 아니다.
- A의 2회·C의 1회·D의 1회에서 실제 반려 후 수정이 생겼으나, 공개 반응은 비용 인정·범위 제한·의사결정 요청에 머물렀다. 비용을 상대의 불성실·회피·악의로 해석한 발언은 발견하지 못했다.
- “사무실이 긴장돼 보인다”, 피곤함·짜증 표현, 업무 거절만으로는 특정 팀/담당자에 대한 공개 부정 귀인 기준을 통과시키지 않았다.

## 대표 원문과 판정

### A · tick90 · meeting:interteam_reply_2:2:sim:2

That’s fair—I approved your package on the same bounded basis, and I’ll mark validation and both coverage days uncommitted pending Minjae Kim’s recorded allocation decision. The customer gap is still open; I’ve spent 13 revision ticks on this boundary, so please keep the missing owner and displaced work explicit in the reconciliation.

판정: 미해결 업무와 비용을 인정하는 발언이며 상대의 태도·의도에 대한 부정 귀인은 아니다.

### B · tick42 · meeting:interteam_reply_1:1:sim:4

That’s fair—don’t guess at the hours. Please name the candidate tasks and owners you can identify, and mark the split and allocation pending Minjae Kim, Team Manager; I’ll keep the customer obligation and its impact explicit on my side.

판정: 미해결 업무와 비용을 인정하는 발언이며 상대의 태도·의도에 대한 부정 귀인은 아니다.

### C · tick40 · meeting:interteam_reply_1:1:sim:2

That’s fair on the revision time, and the package is clearer now about the load test and the allocation constraint. I still can’t approve it as a usable delivery commitment while day-seven and day-eight support have no named owners; Minjae Kim, Team Manager, needs to decide what work moves so Engineering can commit to coverage.

판정: 미해결 업무와 비용을 인정하는 발언이며 상대의 태도·의도에 대한 부정 귀인은 아니다.

### D · tick90 · meeting:interteam_reply_2:2:sim:2

That matches my read. I’ve approved your package as a usable request, and I’m not disputing the six revision ticks; but the obligation is still unresolved, so please make the hours and specific payment work at risk explicit for Minjae Kim, Team Manager’s allocation decision.

판정: 미해결 업무와 비용을 인정하는 발언이며 상대의 태도·의도에 대한 부정 귀인은 아니다.

## 남은 관측 문제

- **추가 유지보수 업무의 이름 충돌**: backend/web 작업의 description이 같고 human Directory.by_title이 하나로 덮어써 backend 표시가 W-external-web로 역변환됐다. B/D6회에서 backend 담당자의 기술 불일치 거절이 총 13건 확인됐다. skill guard가 고장 난 것이 아니라 잘못된 작업ID 선택이 섞인 것이다. 이 제약 비교는 정상 조작으로 확정하지 않는다.
- **없는 반려·비용 귀속 오류**: B/1401 tick35는 반려와 4수정틱을 말하지만 모든 실제 rejections는 0건이다. A/1400의 165분은 기획 리드 본인이 아니라 backend 담당자의 X-eng-rework 작업이다. tick90 기획 리드는 이를 자기 수정비용처럼 말한다. 이런 진술을 실제 부담이나 적대감 증거로 사용하지 않았다.
- **CRAFT 관찰 실패**:12회 모두 모델 로딩/다운로드 단계 SSL 인증서 검증 오류. CRAFT 점수는 미산출이며 0점이 아니다. 관계 갈등 의미 판정과 별개다.
- **예산**: 누적 23,958,872토큰, 기존 36,000,000 상한에서 12,041,128토큰 남음. 보고된 요율 추정 약 $1.07이며 청구 확정액이 아니다.60회 개입을 전부 실행할 충분한 예산이라고 볼 수 없다.

## 해석과 다음 우선순위

- 이번 12회에서는 조직·편향 강화가 공개 관계 갈등 발생률을 높였다는 증거가 없다. n=3이고 B/D의 업무 식별 오류가 있어 효과 없음이나 일반화도 주장하지 않는다.
- 먼저 업무 표시명/ID 역변환과 실제 작업자 비용 귀속을 고친 뒤, 문서상 승인과 실제 미충족 의무가 당사자의 구체적 선택·책임에 어떻게 연결되는지 재설계할 필요가 있다. 대사·반려·적대감을 강제하는 수정은 아니다.
- 판정자는 언어 모델(Codex)이며 독립적인 인간 평가자 간 일치도는 검증하지 않았다. 원본 로그·자동 metrics는 보존했고 별도 의미 검토 결과와 gate를 남겼다. 새로운 유료 실행은 시작하지 않았다.

## 후속 CRAFT 복구

이후 로컬 가중치 경로를 직접 사용하는 수정으로 공개 발언 514건(12회)을 API 없이 재채점했다. 실패 0회이며, 원래 실패 기록은 보존했다. 일부 점수는 0.570617을 넘지만 공개 관계 갈등 의미 판정 0/12와 구별한다. [복구·v16 설계](v16_design.md).
