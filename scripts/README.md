# 실험 스크립트

버전마다 실행기를 따로 남겼습니다. 결과를 만든 코드와 문서에 적힌 명령이 그대로 맞도록 옛 스크립트의 이름과 위치를 바꾸지 않습니다. 새로 쓸 때는 **현재** 줄부터 보세요. 유료 실행에는 승인과 `ALLOW_PAID_API_EXPERIMENTS=1`이 필요합니다([규칙](../CLAUDE.md)).

| 구분 | 스크립트 | 하는 일 |
|---|---|---|
| **현재: 실험 2 (v26)** | `run_v26.py` | C0/T1/T2/T3 반복 실행 |
| | `check_v26_free.py`, `check_t3k_free.py` | 유료 실행 전 무료 점검 |
| | `analysis_plan_v26.json`, `v26_stats_*.json` | 고정한 분석 계획과 저장된 통계 |
| **현재: 앱** | `app.sh` | 서버와 뷰어 실행 |
| | `stacklit` | 코드 지도 도구([안내](../docs/research/local_tools.md)) |
| v25 | `preflight_intervention_v25.py`, `validate_intervention_redesign.py`, `run_v25_interventions.py`, `continue_v25.py` | 재설계 점검, 실행, 이어서 실행 |
| v24 | `audit_actionable_candidates.py`, `run_actionable_interventions.py`, `resume_actionable_interventions.py`, `analyze_actionable_interventions.py`, `replay_remaining_work_replan.py` | 후보 구성, 실행, 복구, 비교, 재계획 재생 |
| v23 | `run_autonomous_interventions.py`, `resume_autonomous_T3.py` | 네 조건 실행, T3 복구 |
| v20~v22 | `run_real_paired_window.py`, `run_integrated_paired_window.py`, `run_executable_allocation_window.py`, `run_v22_appraisal_factors.py`, `replay_v22_proposal.py`, `replay_source_audit.py` | 같은 상태에서 짧게 이어 비교, 저장된 응답 재생 |
| | `analyze_real_paired_window.py`, `analyze_real_window.py`, `audit_causal_chain.py`, `audit_psychology_window.py`, `census_conflict_system.py`, `analyze_causal_logs.py` | 로그의 인과 연결과 전체 실행 점검 |
| v15~v19 | `run_overnight.py`, `run_adaptive_baseline.py`, `audit_baseline_eligibility.py`, `utterance_alias_repair.py` | 야간 2×2 반복, 순차 수정 파일럿, 기록 점검 |
| v9~v14 | `run_release_baseline.py`, `review_release_baseline.py`, `run_checkpoint_interventions.py` | 베이스라인, 공개 근거 추출, 체크포인트 분기 |
| 의미 검토 | `prepare_blind_semantic_review.py` | 조건을 가린 검토 자료 만들기 |
| 비용 | `token_efficiency_analysis.py`, `token_efficiency_h3_cache.py`, `token_efficiency_final_validation.py` | 토큰 사용과 검색 캐시 측정 |
| 주간 업무 | `weekly_operations_validation.py` | 엿새 시나리오를 데모로 점검 |

v20~v25 스크립트 일부는 공개하지 않은 `runs/` 기록이 있어야 돌아갑니다.
