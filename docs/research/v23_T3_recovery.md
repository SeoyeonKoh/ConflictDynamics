# T3 동일 표본 복구 기록

초기 독립 실행은 C0/T1/T2를80틱까지 완료했고 T3만70틱 안전 경계에서 정지했다.
원인은 HDS-002의 system18,052자+prompt46,283자=64,335자가 로컬64,000자 검사를
초과한 것이다. 해당 tick/agent/call_type의 transport_attempt/response/completion은0이다.
그 요청의71,931토큰 예약은 전송 불확실 과금이 아니므로 증거를 남기고 해제했다.
동시에 완료된 다른 두 요청의 과금은 그대로 유지했다.

프롬프트·모델·temperature·기억·공통 해결안·종료80틱·누적 예산/호출 상한을 바꾸지 않고
입력 길이 검증 한도만96,000자로 올렸다. 완료된 C0/T1/T2의 최대 입력은 각각
62,822/61,469/60,669자로 기존 한도 미만이었다. 따라서 이 기술적 한도는 세 완료군의
실제 입력과 호출에 영향을 주지 않는다. 원래 설정과 실패 상태는 before_resume 파일 및
T3/recovery_archive에 보존했다. 최초 코드/프로토콜과 복구 이력을 구분해서 보고해야 한다.

`scripts/resume_autonomous_T3.py`는 같은70틱에서 이어간다. 미완료 tick에서 이미 받은
두 응답은 actor/tick/system/prompt/model/temperature/schema가 같은 요청에만 한 번
재사용했으며 다른 조건이나 새로운 tick의 생성 응답을 캐시하지 않았다. 실제 두 건의
재사용은 T3/resume_replay.jsonl에 남았다. 잘못된 actor/tick/내용과 반복 재사용 거절을
무료 테스트했다. 완료된 세 조건은 다시 실행하지 않았다.

재개 worker PID63243은 부모1의 분리 프로세스로 시작했다. Flex 용량 부족 시 기존
Flex-only 재시도와13시 마감을 유지한다. 최종 결과는 실행기가 원래 STATUS.json,
RESULTS.json, PRESENTATION_SUMMARY.md에 갱신한다. 이 문서의 PID를 현재 실행 여부로
해석하지 말고 PID.json, HEARTBEAT.json, resume_worker.log 및 STATUS.json을 확인한다.

표본 수는 여전히 동일 초기 상태1개×조건별1회다. T2/T3 공통 해결안은 현행 유지이며,
실제 자원 재배분을 통한 갈등 해소 효과로 일반화할 수 없다. T1 수정안의 근거 문구만
달라도 전체 구조의 동일성을 요구하는 합의 판정에서 불일치할 수 있어, 협의의 의미와
실행기 판정을 별도로 검토해야 한다. 이 기록을 유리한 결과를 위한 조건 변경으로 쓰지 않는다.
