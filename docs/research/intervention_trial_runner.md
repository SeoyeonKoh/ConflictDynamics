# 갈등 개입 반복 실험 실행·재개

2026-12-19 사용자 요청에 따른 실행 사양. 새롭게 검증된 개입 효과를 기술하는 문서가 아니다.

## 실행

저장소 루트에서 다음 단일 명령을 사용한다. API 키는 기존 `.env`를 사용하며 출력하지 않는다.

```bash
ALLOW_PAID_API_EXPERIMENTS=1 .venv/bin/python -m conflict_sim.intervention_trial \
  --config conf/experiments/intervention_trial.yaml \
  --output runs/intervention-trial-20261219 --execute
```

`--execute`를 생략하면 구성 및 해시를 저장하는 dry run만 한다. 재개는 같은 명령이며,
완료 run/세트는 건너뛴다. SIGTERM은 API 대기를 중단하고 마지막 안전한 tick 경계부터 재개한다.
설정이 달라지면 같은 출력 폴더에서 재개를 거절한다. 설정을 바꾼 pilot은 별도 폴더를 사용한다.
동일 폴더 동시 실행은 파일 lock으로 막는다.

## 동결한 연구 설계

- 첨부 요청이 명시한 원래 `handoff_base_en`: 대시보드 인수·순매출·환불 귀속 공방.
  후속 `release_quality_base_en` 출시 범위·성능 책임과 섞지 않는다.
- 생성 seed 191200–191204, 최대 다섯 번만 생성. 다른 업무 접점에서 같은 쟁점의 명시적
  미해결 발언이 다시 관찰되고 양측이 참여한 첫 tick 경계를 선택한다.
- 공개 대화의 보수적인 규칙 기반 **판정 후보**다. 인간 검증을 마친 유효 갈등이라는 뜻은 아니다.
  공개 태도·의도 부정 해석은 별도 후보로 기록한다. 정해진 적대 발언·감정은 주입하지 않는다.
- 독립 출발 상태 다섯 개가 확보되지 않으면 이유를 남기고 중단한다. 성공할 때까지 재생성하지 않는다.
- 상태당 3반복 × C0/T1/T2/T3 = 60회. 같은 반복에서 scheduling RNG가 같다.
  실제 LLM 출력의 완전한 결정론은 보장하지 않는다.
- 원래 시나리오의 절대 관찰 종료 tick 95를 네 조건에서 유지한다. checkpoint별 잔여 관찰 길이가
  다르므로 checkpoint 내 paired 비교를 사용한다. 상태에 따라 짧은 후속 관찰의 한계를 보고한다.
- T1/T2/T3 동일 관리자, 실제 양측 발언자, 2 ticks(30분), 최대 12발언 기회.
  침묵·거절·책임 인정 거부가 가능하다. 개입마다 기존 Session prompt에 절차만 추가한다.
- C0는 별도 세션이 없으며 통상적인 관리 활동은 유지된다. C0에 attention-placebo가 없어서
  개입과 30분 추가 관심/시간 비용이 함께 비교되는 설계임을 해석에 반영한다.
- T1/T2는 관리자 업무 배정을 금지한다. 자연스럽게 다른 직원이 바꾼 업무는 별도 기록한다.
  T3는 실제 `Environment.apply`로 배정 권한을 검증하고, 기한 변경도 기존 assign 권한을 확인한다.
  기존 담당자가 있는 task의 재배정은 현 엔진이 거절하므로 우회하지 않는다.
- 처치 충실도는 절차 및 발언의 규칙 기반 proxy이며 의미적 인간 검토가 필요하다.
  첫 세트나 후속 세트에서 처치 검증 실패 시 전부 보존하고 추가 지출을 중단한다.

## 비용과 실패

- 기존 **run당 9,000,000 tokens** 상한 및 Flex-only/no-standard-fallback 유지.
- 유한한 5회 생성+60회 분기의 이론적 총 상한은 585,000,000 tokens다.
  이는 예상 소비량도, 달러 예산 증액도 아니다. 기존 별도 달러 상한은 설정에서 확인되지 않았다.
- 호출 전 UTF-8 길이와 고정 최대 출력량에 보수적인 예약을 더해 process 전체 token cap을 지킨다.
  네트워크 실패로 과금 여부가 불명확하면 예약을 보존하며 자동 재개에서 확인 없이 지우지 않는다.
- 성공 호출의 audit 토큰과 예약을 구분한다. 비용은 기존 프로젝트 tariff의 추정치이고 청구액 확정이 아니다.
- transient timeout/connection/502/503/520은 안전한 checkpoint에서 최대 한 번 재시도한다.
  모델·조건·관찰 기간은 재시도 때문에 변경하지 않는다. 예산·schema·처치 실패는 재생성하지 않는다.
- 세트 단위 3개 run까지, shared gate 최대 12 in-flight. 첫 세트 검증 후 나머지로 진행한다.
- `caffeinate -i`가 실행 중인 동안 idle sleep을 억제할 수 있다. 전원 종료·덮개 닫힘·프로세스 강제종료까지
  방지하는 기능은 아니며, checkpoint 재개가 별도로 필요하다.

## 산출물

`runs/intervention-trial-20261219/`:

- `experiment_plan.json`, `execution_manifest.json`, `checkpoint_manifest.json`: 동결 설정·seed·배정·해시·근거.
- `states/state-*/selected_checkpoint.json`: live session/순서/agent/관계/stress/메모리 메타 상태.
  같은 폴더 `memory.sqlite`에 실제 메모리와 vector 보존.
- `branches/state-*/repeat-*/C0|T1|T2|T3/`: 원본 events/frames/inspect/memory/audit 및 처치·결과.
  baseline audit를 복사하지 않아 분기별 과금 이중 계산을 막는다.
- `progress.json`, `progress.jsonl`, `set_times.json`: 진행률·KST ETA·9시 경고·시간·사용량.
- 각 실행 `request_times.jsonl`: API 대기·재시도 포함 실제 시간. `llm_audit.jsonl`에 transport 시도/응답 기록.
- `treatment.json`: 세션 전달·참가·발언·관리자 결정의 적용 및 거절·금지 행동 검사.
- `conflict_candidates.json`, `public_posts.json`: 인간 검토용 원문과 자동 후보 근거.
- `craft.json`: 공개 발언별 점수·세션 peak/상승/crossing/final·같은 세션 내 전후 변화.
  agenda root는 제거하고 reply chain을 재구성한다. 로컬 Cornell weights만 사용, API 추가 지출 없음.
- `run_results.csv`, `condition_summary.csv`, `checkpoint_comparisons.csv`, `per_protocol_summary.csv`.
- `statistics.json`, `effects.png`, `REPORT.md`.
- 실패 시 `STOPPED.json`: 실제 중단 이유. 없는 결과를 성공으로 보고하지 않는다.

`--analyze-only` 또는 `--craft-only`로 생성/개입 재실행 없이 후처리한다.

## 지표와 해석 한계

업무: 인수 task 완료까지 시간(미해결은 restricted follow-up + censor flag), 완료율,
미완료 기한 초과 수, 기존 결제 미완료, task rejection에 따른 재작업 proxy.
인수가 checkpoint 전에 이미 완료된 경우 해결시간은 null로 두고 baseline 완료 flag를 기록한다.
이 문서 완료를 안정적인 상호 합의로 부르지 않는다.

관계: A→B/B→A/평균 변화, 부정적 의도 해석 발언 후보, stress 변화.
안정적인 합의·협업 요청 수락·실제 교착 재발·추가 업무량·전가 부담처럼 현 로그로 신뢰성 있는
operational definition이 없는 지표는 null로 공개한다. 0 또는 성공으로 채우지 않는다.

분석: 같은 checkpoint/반복의 C0 대비 차이, 평균/중앙값/SD, 계층 bootstrap,
checkpoint 단위 exact sign-flip, 주요 3검정 Holm 보정. 독립 상태 5개이면 양측 exact p의 최솟값이
.0625이므로 유의성 입증을 약속하지 않는다. 12/15·4/5 방향 재현과 CI 및 충실도를 각각 공개한다.
처치 성공만의 조건부 결과는 별도로 기록하며 인과효과로 해석하지 않는다.

CRAFT는 온라인 토론의 미래 공격 예측 모델이다. 자동 trigger나 관계 회복 정답이 아니다.
인간 정답 라벨이 없으므로 false-positive/false-negative를 확정할 수 없으며 후보 대조만 한다.

## 2026-12-19 02시 재개: 사용자 승인한 혼합 모드

- 목표 시각을 08:30 KST로 변경. 조건 수·모델·관찰 기간·토큰 상한은 유지한다.
- 시작 상태 생성과 첫 비교 세트는 Standard. 이후에는 Standard 실측 시간과 남은 시간으로
  다음 세트에 Flex를 쓸 여유가 있는지 판단하고, 부족하면 Standard를 사용한다.
- 동일 세트 네 조건의 tier는 동일. Flex capacity 부족 시 Standard fallback 허용.
- 시작 상태 최대 4개 병렬 생성, 첫 비교 세트 검증 후 최대 2세트 병렬 진행.
  세트당 최대 4개 run, run당 worker 2개, 공통 API gate 최대 12요청을 유지한다.
- 호출 audit의 실제 service_tier로 비용을 계산한다. 처리 정책을 조건의 효과로 해석하지 않는다.
- API 대기 때문에 목표 시각은 보장하지 않는다. 완료 예상이 늦어져도 조건을 축소하지 않는다.

## v8 이력 재사용과 판정 수정 (03시)

- 새 환불 시나리오 5회는 한국어 발언으로 영어 판정기 누락 발생. 원본과 실패 상태 보존.
- 동일 설정 v8의 seed 1400–1404 다섯 개를 재사용, v7은 진단용으로만 사용.
- 저장 응답만 재생해 tick 9 상태 복원; 이벤트·메모리 DB가 원본 prefix와 완전 일치하는지 검사.
- 영어 곡선 따옴표, 한국어 명시적 미합의, 제3자 발언 오탐, 비차단 표현 오탐을 수정.
- 업무 갈등 적격성은 개인적 적대감 적격성과 다름. 효과가 감정 회복을 입증한다고 해석하지 않음.
- 새 사양: `conf/experiments/intervention_v8_reuse.yaml`, 출력 `runs/intervention-v8-reuse-20261219`.
- 인수 문서 지표를 v8의 Q-reconcile에 대응; 실제 안정적인 합의로 해석하지 않음.
- 한국어 규칙 판정과 영어 v8 재사용은 번역 API 0회. CRAFT에 필요한 한국어 발언만
  observer 단계에서 batch 번역하며 원문·번역·추가 비용 보존. 기존 agent 기록은 변경하지 않음.
- 한국어 공개 발언 629개/48,644자에 대한 번역 전체 비용은 대략 Standard $0.02–0.08,
  Flex $0.01–0.04의 거친 분량 추정. 실제 토큰 측정 견적이 아님. 이번 v8 시작 상태에는 불필요.
- 결과는 기존 앱의 summary/frames/inspect/events/CRAFT 파일을 app_results_index.json으로 모음.
