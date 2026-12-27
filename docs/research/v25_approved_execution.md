# v25 승인된 독립 실행

사용자가 최종 preflight 후 명시 승인했다. 전체 상한55,000,000토큰, v25 자체4,000,000토큰/$1/180분, completion450/embedding180/HTTP1000, T1/T2/T3 각1회·60~75틱. Completion Flex-only/fallback 금지, embedding standard만 허용한다. 기존 baseline은 재실행하지 않는다.

실행기 `scripts/run_v25_interventions.py`, 실제 폴더 `runs/interventions-v25-approved`. 기존 `run_scenario`, `SharedBudget`, `ExactCache`, `SameTickReplay`, `family_budget`를 재사용하고 검증된 v25 `install`/Flex fence를 연결했다. 원본 설정과 초기 체크포인트·기억은 보존한다. 변경되는 max_total_tokens는 승인한 전송 상한이며 환경/행동 파라미터가 아니다.

최종 무료 gate40건 통과(모의 전송·강제 조건 실패·독립 조건 지속·자동 결과/보고서·복구/디스크 보존 포함), 실제 API0. 합성 검증을 실제 모델 행동 결과로 인용하지 않는다. 기록은 실행 폴더 `FREE_LAUNCH_TESTS.json`/`LAUNCH_GATE.json`이다.

디스크 여유가 약0.54GB로 확인되어 본 작업이 만든 pytest 임시 복제3개만 정리했다. 원본 실험 자료는 삭제하지 않았다. 실제 복구는 최신 두 세대의 엔진/결정/SQLite를 유지하고, 더 오래된 세대는 SQLite만 퇴역시키며 엔진/결정/해시 증거를 보존한다. 디스크1GiB 미만이면 중단한다.

## 독립성·종료·복구

- `caffeinate -i` 아래 `start_new_session=True`, stdin닫기, stdout/stderr 파일 전환. worker는SIGHUP무시. Codex 종료가 부모 세션 종료로 전파되지 않는다.
- worker 자체가3개 조건의 실행/실패 처리/주기적 상태/매 틱 복구/조건별 비용/마지막 집계를 담당한다. 사용자나 Codex가 다음 조건 명령을 내려야 하는 구조가 아니다.
- 실행 시작 시 고정한180분 기한을 재개에도 유지한다. 완료 조건은 재실행하지 않는다. API timeout900초이므로 종료 신호 후 비행 요청의 정리에 최대15분이 추가될 수 있다.
- Mac이 켜져 있고 프로세스·네트워크·API 크레딧·디스크가 유지되면 계속한다. 강제 잠자기/덮개 닫기/재부팅/프로세스 강제 종료/통신·API·한도 오류는 중단 원인이다. `caffeinate -i`는 강제 잠자기를 막는 약속이 아니다.
- `RECOVERY.json`이 가리키는 완전한 세대의 해시·next_tick·원장·SQLite를 함께 복구한다. 부분 pending은 사용하지 않는다. 완료된 동일 틱/행위자/모델/프롬프트/스키마 응답만 재사용한다. 모호한 과금 예약이나 응답 유실은 자동 재전송하지 않는다.
- 특수 선택 호출의 actor/tick 감사 식별자 누락을 전송 경계에서 보완했다. 프롬프트나 심리 점수는 바꾸지 않았다.

## 결과의 기준 파일

`PID.json`은 실제 Python worker, `LAUNCH.json`은 caffeinate supervisor. `worker.log`, `HEARTBEAT.json`, 조건별 `progress.json`/`RECOVERY.json`으로 진행을 확인한다. 종료 여부는 `STATUS.json`/`RESULTS.json`이 기준이다.

조건별 `requests.jsonl`, `llm_audit.jsonl`, `events.jsonl`, `state_window.jsonl`, `v25_state_window.jsonl`, `intervention_contract.json`, `PRIMARY.json`, `SECONDARY.json`, `corpus/`를 저장한다. 종료 후 자동으로 `CAUSAL_EVIDENCE.json`, `V24_REFERENCE.json`, `FINAL_REPORT.md`를 작성한다. 심리/관계는4인 전체, 수직6/수평6방향을 보며 평가 기회 누락을0효과와 구분한다.

비용은 audit 토큰으로 공식 Flex/embedding 요율의 추정치 및 보수적 cache-write 추정치를 병기하며 실제 청구서를 확인했다고 주장하지 않는다. 과금 불확실성 예약은 실제 토큰과 별도 보존한다. 기존 C0/v24는 설계가 달라 역사적 참고이며 동시 대조 반복으로 세지 않는다.

## 초기 틱 중단과 같은 표본 복구

초기 worker8993은 약908초에 세 조건 모두60틱에서 일시 정지했다. 사용285,561토큰/29 completion, HTTP133, 추정$0.00426. 처치 결정까지 도달하지 않았으므로 개입 효과 결과가 아니다. 원인 기록이 없어 disk 감시/외부 signal을 확정 구분하지 못하며, 180분/토큰/호출 상한 도달은 아니다.

T3의 취소 요청은 동일 actor/tick/session/type에서 마지막 완료 이후8 attempt 모두8 Flex capacity refusal이며 마지막도backoff다. 이후 수락/성공/불명 전송 오류가 없고, 정확한 입력+출력여유 예약28,947과 일치했다. `RECOVERY_PROOF.json`에 근거를 저장하고 이 예약만 해제한다. 완료29응답과 기존 embedding 캐시는 같은 틱·동일 요청에만 재사용한다. 원본 요청/응답/감사 로그는 덮어쓰지 않는다.

복구는 세 조건을 순차 진행하여 메모리·디스크 부담을 줄이고 stop 발생 원인과 디스크 여유를 기록한다. 모델/프롬프트/처치/상태/관찰기간과 원래02:48경의 절대 기한은 유지한다. 이전 사용량과 호출 수를 초기화하지 않는다. 초기 중단 보고는 segments/initial-pause에 보존한다.
