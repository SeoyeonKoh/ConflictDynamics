# 커밋 해시 대조표

2026-12-29에 공개 이력에서 개인 이메일과 컴퓨터 경로를 지웠습니다. 커밋의 내용, 작성자, 날짜, 순서는 그대로지만 해시가 모두 바뀌었습니다. 그 전에 쓴 분석 계획, 보고서, 실행 기록에는 옛 해시가 남아 있으므로 아래 표로 찾습니다. 고정한 분석 계획은 고치지 않았습니다.

바뀐 파일은 `conf/research/`의 v16, v17, v18, v19, v25 설정에 있던 폴더 경로의 사용자 이름뿐입니다(옛 버전의 문서 두 개도 같음). 코드와 결과 파일은 바뀌지 않았습니다.

| 기록에 적힌 해시 | 지금 해시 | 날짜 | 커밋 | 적힌 곳 |
|---|---|---|---|---|
| `76d6e9e` | `b9c5961` | 2026-09-15 | docs: report persona placement experiment | `docs/ARCHITECTURE.md`, `docs/company-world-plan.md` |
| `97327d4` | `d879729` | 2026-09-16 | Clarify simulation project overview | `docs/research/baseline_v9_v12_status_20261220.md` |
| `b65401f` | `a1a9232` | 2026-09-24 | fix: calibrate appraisals to a neutral work exchange; w_valence 0.1 | `docs/company-world-plan.md` |
| `9cf0f16` | `deef0c4` | 2026-09-24 | fix: a relation moves with the listener's appraisal, not the speaker's mood | `docs/company-world-plan.md` |
| `61beb3c` | `e69c8f8` | 2026-09-27 | feat: add validated C-14 20-agent company preset | `docs/research/C_TRACK_OVERNIGHT_REPORT.md` |
| `d52756f` | `69d6a4f` | 2026-09-27 | test: validate 20-agent company integration | `docs/research/C_TRACK_OVERNIGHT_REPORT.md` |
| `5ae4347` | `85cbdb2` | 2026-09-27 | chore: prepare C-16 experiment protocol | `docs/research/C_TRACK_OVERNIGHT_REPORT.md` |
| `2b5b088` | `2cf8051` | 2026-09-27 | feat: implement C-13 company engine extensions | `docs/research/C_TRACK_OVERNIGHT_REPORT.md` |
| `c808a81` | `8211111` | 2026-10-01 | fix: record and bound C-16 API pilot | `docs/research/token_efficiency_audit.md` |
| `a6d2071` | `a22add1` | 2026-10-03 | perf: cut 20-agent API input — fewer reflections, fewer stalled judgements, cacheable prompts | `docs/research/token_efficiency_audit.md` |
| `86891e7` | `4ea1452` | 2026-10-04 | docs: ConflictDynamics explainer page | `docs/research/token_efficiency_audit.md`, `docs/research/token_efficiency_hypothesis_analysis.md` |
| `a410ec0` | `72780ce` | 2026-10-05 | perf: reuse exact retrieval embeddings in C16 runner | `docs/research/intervention_framework_proposal.md` |
| `c620905` | `cce4e26` | 2026-10-05 | chore: measure prompt repetition retry amplification and retrieval reuse | `docs/research/token_efficiency_h3_cache.md` |
| `45893f2` | `3b2a4c5` | 2026-10-05 | chore: audit 20-agent LLM usage without changing behavior | `docs/research/token_efficiency_hypothesis_analysis.md`, `results/token_efficiency/hypothesis_analysis.json` 외 1곳 |
| `47167de` | `b5a09be` | 2026-10-09 | docs: real runs of the human style, r10 v6 and r10_midweek | `docs/research/enterprise_weekly_operations.md` |
| `9eedbe5` | `a2501c0` | 2026-10-09 | docs: sync README with prompt version, company pilot view, and CLI entry points | `results/stale_context/README.md` |
| `7a90f83` | `84f3969` | 2026-11-03 | fix(human): a work block on no task of mine is time of my own, not a bad reply | `results/stale_context/README.md` |
| `2d761a4` | `c89b141` | 2026-11-03 | fix(human): a work action on no task of mine is rest too | `results/stale_context/README.md` |
| `a43d840` | `0e22f0e` | 2026-11-10 | conf: generated rude-feedback variant of r10_human (HDS-014) | `docs/superpowers/specs/2026-11-10-claude-subscription-route-design.md` |
| `a2f9acf` | `e4707db` | 2026-11-11 | fix(claude): openai embeddings default to their model name; server resume uses the claude cap | `docs/research/approval_delegation_experiment_design.md` |
| `d7ca584` | `4d27e57` | 2026-11-19 | feat(exp): add approval delegation experiment design, S/D/M scenarios, and tests | `docs/research/token_cost_investigation.md`, `runs/exp_auth_delegation_pilot/` |
| `d984de3` | `8523519` | 2026-11-20 | docs: update README, CLAUDE.md, and AGENT.md for Flex, parallel batches, and summary/viewer updates | `docs/research/final_report/data/runs.csv`, `runs/exp_auth_delegation_main_n10/` |
| `30ea48b` | `87ccf05` | 2026-11-20 | feat(exp,llm): add single-process parallel batch runner with SharedRateGate and stop-aware Flex waits | `runs/exp_auth_delegation_main_n10/` |
| `750fac7` | `0e73ad3` | 2026-11-20 | feat(exp): add --allow-repeated opt-in for multi-replicate paid experiments | `runs/exp_auth_delegation_main_n10/` |
| `ef385fc` | `a377e62` | 2026-11-24 | Prepare English release readiness baseline and parse next-day plan times | `docs/research/baseline_v9_v12_status_20261220.md` |
| `de04aa1` | `dee24ba` | 2026-11-30 | Ground release conflict in explicit demands and specialist workload trade-offs | `docs/research/final_report/data/runs.csv` |
| `61b1b8e` | `07ec970` | 2026-11-30 | Revise release conflict formation scenario and move opening to day seven | `docs/research/final_report/data/runs.csv` |
| `1845224` | `96eca08` | 2026-11-30 | Separate final-day internal and public review calendar slots | `docs/research/final_report/data/runs.csv` |
| `dc80ccc` | `0749327` | 2026-12-01 | Freeze reviewed v8 candidate for five-run reproducibility assessment | `docs/research/design_and_artifact_index.md`, `docs/research/final_report/data/runs.csv` |
| `3265f5a` | `385ee51` | 2026-12-01 | Restore scenario-selectable appraisal and reviewed reciprocal conflict sessions | `docs/research/final_report/data/runs.csv` |
| `22d0dce` | `6192c54` | 2026-12-01 | Prepare v6 record-based follow-up tasks after v5 pilot review | `docs/research/final_report/data/runs.csv` |
| `d5106fa` | `f9ee051` | 2026-12-19 | Preserve observed dialogue across days in opt-in v10 baseline and enforce Flex trials | `docs/research/final_report/data/runs.csv` |
| `c172610` | `0141e34` | 2026-12-19 | Draft v9 formation scenario and agreed intervention revisions | `docs/research/final_report/data/runs.csv` |
| `8cba498` | `2517dd1` | 2026-12-19 | Add deadline-aware mixed processing and parallel trial scheduling | `docs/research/final_report/data/runs.csv` |
| `c670d71` | `2b4e20f` | 2026-12-19 | Connect reciprocal peer review to actual work costs and validate fixed customer facts | `docs/research/final_report/data/runs.csv` |
| `7b321e6` | `24b0e09` | 2026-12-20 | Freeze v13 baseline with actor-linked revision evidence and bounded factual validation | `docs/research/final_report/data/runs.csv` |
| `6193de5` | `a6eeb0e` | 2026-12-20 | Track received workflow state and reciprocal proposal decisions with fork-safe histories | `docs/research/final_report/data/runs.csv` |
| `de985eb` | `fd6c7e1` | 2026-12-20 | Map design and implementation contributions and diagnose GitHub attribution | `docs/research/final_report/data/runs.csv` |
| `35b4b3d` | `5e73625` | 2026-12-20 | Record completed v13 comparison and distinguish workload appraisal from public hostility | `docs/research/github_contribution_visibility.md` |
| `16156c7` | `e0b9d69` | 2026-12-24 | Automate bounded local factorial batches with grounded pressure and reviewed forks | `docs/research/final_report/data/runs.csv` |
| `46dc33d` | `2323575` | 2026-12-24 | Add project-local Stacklit navigation and document active coding skills | `docs/research/final_report/data/runs.csv` |
| `f6cc1c9` | `053538c` | 2026-12-25 | Ground task identity and worker costs, restore offline CRAFT and test local choice burdens | `docs/research/final_report/data/runs.csv` |
| `b471d92` | `1a798c9` | 2026-12-26 | Record real v21 outcomes and connect proposals to validated ownership and work | `docs/research/HANDOFF_CONFLICTDYNAMICS.md`, `docs/research/v22_causal_review.md` 외 2곳 |
| `c04b13b` | `a27e194` | 2026-12-26 | Archive independent skill-based v19 semantic and causal audit | `docs/research/HANDOFF_CONFLICTDYNAMICS.md` |
| `e0dff3a` | `832d948` | 2026-12-26 | Refresh expired operating deadline for newly requested v18 execution | `docs/research/final_report/data/runs.csv` |
| `8159909` | `e43f559` | 2026-12-26 | Advance real adaptation work and calibrate incremental relationship appraisals | `docs/research/final_report/data/runs.csv` |
| `90b11d0` | `f16f71e` | 2026-12-26 | Add session handoff with independent audit and remaining budget | `docs/research/final_report/data/runs.csv`, `docs/research/v20_structural_diagnosis.json` 외 1곳 |
| `7576fa2` | `9fbb8ed` | 2026-12-26 | Record explicit budget revisions without altering frozen experimental settings | `docs/research/final_report/data/runs.csv` |
| `ca4b1eb` | `e830f4d` | 2026-12-26 | Ground local decision scopes and automate reviewed checkpoint intervention pilots | `docs/research/final_report/data/runs.csv` |
| `a0b044e` | `c46f28c` | 2026-12-26 | Integrate received dialogue and decision opportunities after system-wide causal review | `docs/research/v21_actual_results.json`, `docs/research/v21_v22_followup.md` 외 1곳 |
| `ce3f1cb` | `3fb0932` | 2026-12-26 | Run bounded real LLM paired comparison and record identity contract failure | `docs/research/v21_validation.json` |
| `3cec6d3` | `ffa2f49` | 2026-12-27 | Separate recorded, proposed and implemented deadlines and re-plan unfinished work, both opt-in | `docs/research/HANDOFF_CONFLICTDYNAMICS.md`, `docs/research/HANDOFF_READING_GUIDE.md` 외 2곳 |
| `aef6fd8` | `05de055` | 2026-12-27 | Validate actionable existing-work candidates and automate minimal intervention comparison | `docs/research/HANDOFF_READING_GUIDE.md`, `docs/research/v24_actionable_interventions.md` |
| `7f92da7` | `38983eb` | 2026-12-27 | Report completed actionable intervention outcomes, causal limits, and audited budget | `docs/research/HANDOFF_READING_GUIDE.md` |
| `f0636bb` | `d617de7` | 2026-12-27 | Resume the same T3 sample after verified local input ceiling rejection | `docs/research/HANDOFF_READING_GUIDE.md` |
| `27f3bb1` | `99a1e4d` | 2026-12-27 | Refresh Claude handoff entrypoint and version-by-version research reading guide | `docs/research/v24_followup_deadline_and_replan.md` |
| `67d7e64` | `546cb53` | 2026-12-28 | v26: the manager records the allocation in every arm; only whose choice it is differs | `docs/research/v26_통계/README.md`, `docs/research/v26_통계/analysis_plan.json` 외 3곳 |
| `e64c93e` | `6e64a63` | 2026-12-28 | docs(results): add the experiment 1 run records (approval authority, S/D/M) | `docs/research/보강분석_20261228/실험1/보강분석_보고서.md`, `docs/research/보강분석_20261228/실험1/분석계획.md` |
