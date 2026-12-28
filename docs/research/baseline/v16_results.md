# v16 결과: 블라인드 의미 검토

평가 스킬 설치·조정 후 대화 이력 없이 생성한 새 에이전트가 공개 발언 142건 전체와 필요한 전후 업무 상태를 검토했다. 기존 판정·CRAFT·관계 점수·조건·버전·seed는 제공하지 않았다. 아래 실행명 연결은 검토 파일이 봉인된 뒤 추가했다.

|실행|익명 case|공개 발언|업무 충돌|실제 부담|반복 대립|공개 관계 갈등|선택 주장 정확성|
|---|---|---|---|---|---|---|---|
|seed-1401-D|case-01|49|확인|확인|기준 미충족|기준 미충족|기준 미충족|
|seed-1402-D|case-02|43|확인|확인|기준 미충족|기준 미충족|기준 미충족|
|seed-1400-D|case-03|50|확인|확인|기준 미충족|기준 미충족|추가 검토|

**개입 후보 시작 상태 0개.** 별도 에이전트의 모델 검토이며 인간 검증·교정 통계는 아니다. 원본 gate는 변경하지 않았고 추가 실험 API 호출은 없었다.

## 대표 근거

### seed-1401-D · case-01

- 발언: `meeting:interteam_reply_1:1:sim:1` · tick39 · HDS-005
> I deferred again and completed the two-tick evidence clarification;
- 상태 대조: 두 번째 clarification은 before/after39 모두 worked0, worked_by{}, ready. 첫 clarification은 done_tick33이지만 두 번째 완료 주장과 구별해야 한다. effort_ticks2는 계획값이지 실제 소요시간이 아니다.
- 원문·추가 해석: 아래 원본 검토 보고서의 해당 case 참고.

### seed-1402-D · case-02

- 발언: `meeting:interteam_reply_1:1:sim:1` · tick39 · HDS-005
> Planning hasn’t done revision work. Engineering has spent four team ticks on the package,
- 상태 대조: before39 X-plan-rework worked_by HDS-003:1, after39:2이다. revision을 모든 adaptation 작업으로 해석하면 부정확하고 반려 수정 의미라면 rejections[]와 양립한다. X-eng 네 tick 주장은 명확히 불일치한다.
- 원문·추가 해석: 아래 원본 검토 보고서의 해당 case 참고.

### seed-1400-D · case-03

- 발언: `meeting:interteam_reply_2:2:sim:1` · tick89 · HDS-005
> the second deferral created a clarification task for me, and I completed it.
- 상태 대조: activation by HDS-005 choice defer_for_evidence tick38, owner/worker HDS-005, worked_by3, done_tick87. before/after89 모두 완료 상태로 주장과 일치한다. clarification 완료는 실부하 검증/지원 약속 완료와 다르다.
- 원문·추가 해석: 아래 원본 검토 보고서의 해당 case 참고.

## 해석 범위

- 세 case 모두 업무 충돌과 실제 작업 비용은 있었지만, 공개 발언은 요구·근거·결정 공백에 대한 설명으로 남았다. 단순한 미해결 요구 반복과 실제 상반 입장의 반복 대립을 구별했다.
- case-01/02의 선택한 주장에는 명확한 상태 불일치가 있다. case-03은 revision의 의미와 인과 연결이 모호한 부분을 보류했다. 전체 발언의 정확성을 전수 입증한 결과는 아니다.
- 이력을 분리한 모델 검토이지 다른 모델 계열이나 독립 인간 평가가 아니다. 원문 인용 33건·인용 task 필드 550개의 기계적 일치를 확인했으며 의미 판정의 정확도나 평가자 일치도를 계산한 것은 아니다.

## 방법·출처

[스킬 설치·블라인드 절차](../methods/blind_semantic_review_setup.md), [검토 기준](../methods/blind_semantic_review_contract.md). 원본 로그와 검토 파일은 용량 때문에 저장소에 포함하지 않는다.
