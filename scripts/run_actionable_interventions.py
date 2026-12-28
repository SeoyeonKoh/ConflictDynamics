# ruff: noqa: E501  (protocol and report text)
"""A minimal additional comparison with prevalidated substantive candidates.

Reuses the unchanged historical C0 prefix. New T1/T2/T3 share the exact initial state,
candidate dossier, models and policy. Primary endpoint12 ticks; secondary16 ticks.
"""

import argparse
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import statistics
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import run_autonomous_interventions as base
from audit_actionable_candidates import OLD, audit
from run_executable_allocation_window import RecordingGuard

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_levels import level_setup
from conflict_sim.intervention_trial import (
    SharedBudget,
    atomic,
    clone_start,
    digest,
    load,
    save_boundary,
)
from conflict_sim.llm import SharedRateGate
from conflict_sim.models import Config
from conflict_sim.nightly import KST, family_budget

REPO = base.REPO
CAP = 2300000
ARM_CAP = CAP // 3
LIMITS = {"completion": 300, "embedding": 150, "http": 600}
ARMS = ["T1", "T2", "T3"]


def endpoint(initial, final, cfg, task_id):
    start = {a: s["state"] for a, s in initial["agents"].items()}
    end = final["agents"]

    def relation(states, a, b):
        return states[a].get("relations", {}).get(b, {}).get("relation", 0)

    task = final["tasks"][task_id]
    old = initial["env"]["org"]["tasks"][task_id]
    by = {p: n - old.get("worked_by", {}).get(p, 0) for p, n in task.get("worked_by", {}).items()}
    work = {
        p: sum(
            t.get("worked_by", {}).get(p, 0)
            - initial["env"]["org"]["tasks"][tid].get("worked_by", {}).get(p, 0)
            for tid, t in final["tasks"].items()
        )
        for p in end
    }
    diff = [
        relation(end, a, b) - relation(start, a, b)
        for a, b in [("HDS-002", "HDS-005"), ("HDS-005", "HDS-002")]
    ]
    return dict(
        tick_exclusive=final["tick_exclusive"],
        observed_ticks=final["tick_exclusive"] - initial["tick"],
        relation_ab_change=diff[0],
        relation_ba_change=diff[1],
        relation_mean_change=statistics.mean(diff),
        stress_mean_change=statistics.mean(end[p]["stress"] - start[p]["stress"] for p in end),
        stress_change_by_person={p: end[p]["stress"] - start[p]["stress"] for p in end},
        affected_relation_to_manager_change={
            p: relation(end, p, "HDS-001") - relation(start, p, "HDS-001")
            for p in ["HDS-005", "HDS-014", "HDS-015"]
        },
        target_task=dict(
            id=task_id,
            owner_before=old["owner"],
            owner_after=task["owner"],
            due_before=old["due"],
            due_after=task["due"],
            completed=task["done_tick"] is not None,
            done_tick=task["done_tick"],
            actual_worker_ticks=by,
            worked_effort_delta=task["worked"] - old["worked"],
        ),
        actual_worker_ticks=work,
        queue_work_by_actor={
            p: {
                tid: t.get("worked_by", {}).get(p, 0)
                - initial["env"]["org"]["tasks"][tid].get("worked_by", {}).get(p, 0)
                for tid, t in final["tasks"].items()
                if t.get("worked_by", {}).get(p, 0)
                - initial["env"]["org"]["tasks"][tid].get("worked_by", {}).get(p, 0)
                > 0
            }
            for p in end
        },
        scale="Simulation states and accepted work; not calibrated human psychological accuracy",
    )


def collect(root, pr, records):
    report = []
    for arm in ["C0", *ARMS]:
        folder = root / "branches" / arm
        tx = load(folder / "treatment.json", {})
        report.append(
            dict(
                arm=arm,
                status=records.get(arm, {}),
                primary=load(folder / "PRIMARY.json"),
                secondary=load(folder / "SECONDARY.json"),
                treatment=tx,
                usage=base.usage_in(folder),
            )
        )
    actual = base.usage_in(root)
    atomic(
        root / "RESULTS.json",
        dict(
            protocol=pr,
            runs=report,
            usage=actual,
            all_treatment_arms_completed=all(
                records.get(a, {}).get("status") == "completed" for a in ARMS
            ),
            control_reused=True,
        ),
    )
    lines = [
        "# 실행 가능한 대안의 추가 비교",
        "",
        "이전과 동일한60틱 상태를 사용했다. C0는 같은 코드·입력 정책의 기존 궤적에서 동일 관찰 구간을 재사용한 역사적 참고이며 새로운 동시 표본이 아니다. 새 T1/T2/T3는 동시에 실행한다. 자연 발생 관계갈등이나 통계적 인과효과를 전제하지 않는다.",
        "주요 평가는12틱(60~71), 부차 평가는16틱(60~75)이다. 모두 상태를 바꾸는 안전한 대안을 포함하지만 당사자의 수락·수행·감정 방향은 강제하지 않는다.",
        "",
        "|조건|상태|주요 구간 완료|담당자|기한|실제 수행 ticks|관계 변화 평균|",
        "|---|---|---|---|---|---|---|",
    ]
    for row in report:
        p = row["primary"] or {}
        t = p.get("target_task", {})
        lines.append(
            f"|{row['arm']}|{row['status'].get('status', 'not_started')}|{p.get('observed_ticks', 'NA')}|{t.get('owner_after', 'NA')}|{t.get('due_after', 'NA')}|{json.dumps(t.get('actual_worker_ticks', {}))}|{p.get('relation_mean_change', 'NA')}|"
        )
    lines += [
        "",
        f"새 확인 사용량: {actual['total']:,}토큰 / 최대 {CAP:,}. C0의 기존 비용을 다시 지출로 세지 않았다.",
        "",
        "담당자 변경·마감 변경·실제 수행은 별도 지표다. 대상은 기존2 effort tick의 정보 확인 업무이며 성능 검증 결과나 지원 가능 인력을 만들어내는 개입이 아니다. UNKNOWN은 관측 없이 확정 사실로 바꾸지 않는다.",
        "",
        "## 실제 처치·수용·업무 변화",
    ]
    for row in report:
        tx = row["treatment"]
        effect = tx.get("implementation", {})
        lines += [
            "",
            f"### {row['arm']}",
            "당사자 선택: " + json.dumps(tx.get("positions", {}), ensure_ascii=False),
            "실제 반영/거절: " + json.dumps(effect, ensure_ascii=False),
        ]
        for u in tx.get("utterances", []):
            if u["speaker"] in ["HDS-002", "HDS-005"]:
                lines.append(f"- {u['id']} / tick{u['timestamp']} / {u['speaker']}: {u['text']}")
                break
    (root / "PRESENTATION_SUMMARY.md").write_text("\n".join(lines) + "\n")
    atomic(root / "token_audit.json", base.token_audit([root]))


def prepare(root):
    if (root / "LAUNCH.json").exists() or any(root.rglob("llm_audit.jsonl")):
        raise ValueError("Never overwrite an executed comparison")
    root.mkdir(parents=True, exist_ok=True)
    catalog = audit()
    state = load(OLD / "bridge/FINAL.json")
    oldcfg = Config.model_validate(load(OLD / "branches/C0/resolved_config.json"))
    # last_tick can affect deferral revisions. There are none in this actual source.
    if oldcfg.weekly_operations.revisions:
        raise ValueError("Historical C0 prefix needs a horizon-dependency review")
    original = load(OLD / "implementation_hashes.json")
    if isinstance(original, dict) and "sha256" in original:
        original = original["sha256"]
    changed = []
    for path, sha in original.items():
        if (
            path.startswith("src/")
            and hashlib.sha256((REPO / path).read_bytes()).hexdigest() != sha
        ):
            changed.append(path)
    if changed != ["src/conflict_sim/intervention_levels.py"]:
        raise ValueError(f"Unreviewed engine changes prevent C0 reuse: {changed}")
    old_hash = load(OLD / "initial_equivalence.json")["checkpoint_hash"]
    if old_hash != digest(state):
        raise ValueError("Different initial state")
    context = dict(
        common_facts=catalog["common_facts"],
        candidates=[dict(id=c["id"], solution=c["solution"]) for c in catalog["candidates"]],
        selected_id=catalog["selected_id"],
    )
    atomic(root / "candidate_audit.json", catalog)
    atomic(root / "candidate_context.json", context)
    atomic(
        root / "COMMON_SOLUTION.json",
        dict(
            solution=catalog["selected_solution"],
            sha256=digest(catalog["selected_solution"]),
            selection="Deterministic preregistered feasibility and completion ranking, not effect outcomes",
        ),
    )
    before = base.family_usage()
    if before["remaining"] < CAP:
        raise ValueError("Remaining family budget insufficient")
    prior_calls = load(OLD / "CALL_COUNTS.json")["counts"]
    for k, limit in LIMITS.items():
        if prior_calls.get(k, 0) + limit > load(OLD / "CALL_COUNTS.json")["limits"][k]:
            raise ValueError("Combined prior-approved call bound exceeded")
    if base.usage_in(OLD)["total"] + CAP > 5500000:
        raise ValueError("Combined prior-approved token bound exceeded")
    pr = dict(
        version="v24_actionable_candidates",
        source=str(OLD / "bridge"),
        source_checkpoint_sha256=digest(state),
        control_reuse=str(OLD / "branches/C0"),
        control_role="Historical frozen prefix only; not a new concurrent replicate",
        start=60,
        implementation_tick=62,
        primary_end_exclusive=72,
        end_exclusive=76,
        primary_ticks=12,
        secondary_ticks=16,
        arms=["C0", *ARMS],
        new_api_arms=ARMS,
        replicates=1,
        selected_candidate_id=catalog["selected_id"],
        selection_rule=catalog["rule"],
        candidate_sha256=digest(context),
        independent_variable="manager solution decision involvement",
        same_candidate_T2_T3=True,
        candidate_changes="Existing bounded clarification owner HDS-005 to HDS-014, internal due88 to74; no new tasks/staff/effort or measured facts",
        additional_token_cap=CAP,
        per_arm_cap=ARM_CAP,
        logical_call_limits=LIMITS,
        prior_call_counts=prior_calls,
        combined_token_max=base.usage_in(OLD)["total"] + CAP,
        family_cap=50000000,
        expected_additional_tokens=[1600000, 2200000],
        expected_completion_calls=[180, 260],
        model="gpt-6-luna",
        embedding_model="text-embedding-3-small",
        endpoint="api.openai.com",
        flex=True,
        flex_fallback=False,
        transmission="Existing virtual personas, own generated memories and dialogue, factual actual work queues/owners/skills/calendar/dependencies, equally disclosed pre-intervention dossier and candidate alternatives, same fixed T2/T3 solution, intervention instructions. No credentials/source files in prompts.",
        deadline_kst=(datetime.now(KST) + timedelta(minutes=45)).isoformat(),
        original_deadline_status="The earlier14:00 preparation goal has elapsed; this is a separately recorded additional comparison requested afterwards.",
        control_compatibility=dict(
            initial_state_hash=old_hash,
            unchanged_engine_modules_except_optin_intervention=changed,
            control_path_receives_no_candidate_dossier=True,
            no_horizon_sensitive_revisions=True,
            old_control_max_chars=62822,
            new_transport_ceiling=96000,
            other_differences_only="end_tick_exclusive and inactive token/input ceilings; no agent observation reads these bounds",
        ),
        outcomes=[
            "actual native owner/deadline mutation",
            "accepted worker ticks and remaining workload",
            "accept/reject/modify and factual role consistency",
            "stress and directed relations",
            "subsequent messages/help/cooperation events",
        ],
        no_forced_outcomes=True,
        failure_policy="Complete independent arms; preserve safe checkpoints, unknown charges and partial horizons; no automatic retries of ambiguous calls.",
    )
    atomic(root / "protocol.json", pr)
    atomic(root / "BUDGET_BEFORE.json", before)
    atomic(
        root / "plan.json",
        dict(
            budget_parent=str(base.PARENT),
            approved_family_token_cap=50000000,
            aggregate_token_cap=CAP,
            revision=pr["version"],
        ),
    )
    atomic(
        root / "implementation_hashes.json",
        {
            str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [
                *(REPO / "src/conflict_sim").rglob("*.py"),
                Path(__file__).absolute(),
                REPO / "scripts/audit_actionable_candidates.py",
            ]
        },
    )
    cfg = oldcfg.model_copy(
        update={"end_tick_exclusive": 76, "max_input_chars": 96000, "max_total_tokens": ARM_CAP}
    )
    for arm in ARMS:
        clone_start(OLD / "bridge", root / "branches" / arm, cfg, None)
    control = root / "branches/C0"
    control.mkdir(exist_ok=True)
    for item in base.safe_rows(OLD / "branches/C0/state_window.jsonl"):
        if item["tick_exclusive"] in (72, 76):
            atomic(
                control / ("PRIMARY.json" if item["tick_exclusive"] == 72 else "SECONDARY.json"),
                endpoint(state, item, cfg, catalog["common_facts"]["task"]),
            )
    atomic(
        control / "REUSE.json",
        dict(source=str(OLD / "branches/C0"), checkpoint_hash=old_hash, new_api_calls=0),
    )
    atomic(root / "resolved_config.json", cfg.model_dump())
    collect(root, pr, {"C0": {"status": "reused_historical_prefix"}})
    print(
        json.dumps(
            dict(
                selected=catalog["selected_id"], solution=catalog["selected_solution"], protocol=pr
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


def run(root):
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid guard required")
    pr = load(root / "protocol.json")
    deadline = datetime.fromisoformat(pr["deadline_kst"])
    if datetime.now(KST) >= deadline:
        raise ValueError("Frozen deadline elapsed")
    for path, sha in load(root / "implementation_hashes.json").items():
        if hashlib.sha256((REPO / path).read_bytes()).hexdigest() != sha:
            raise ValueError("Implementation differs from final preflight")
    base.CALL_COUNTS = Counter()
    base.CALL_LIMITS = LIMITS
    stop = threading.Event()
    rate = SharedRateGate(8)
    records = {"C0": {"status": "reused_historical_prefix"}}
    lock = threading.RLock()
    context = load(root / "candidate_context.json")
    common = load(root / "COMMON_SOLUTION.json")["solution"]
    initial = load(OLD / "bridge/FINAL.json")
    cfg = Config.model_validate(load(root / "resolved_config.json"))
    cache = root / "shared_exact_embeddings.sqlite"
    with (
        sqlite3.connect(f"file:{OLD / 'shared_exact_embeddings.sqlite'}?mode=ro", uri=True) as a,
        sqlite3.connect(cache) as b,
    ):
        a.backup(b)
    for sig in [signal.SIGINT, signal.SIGTERM]:
        signal.signal(sig, lambda *args: stop.set())
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    atomic(
        root / "PID.json",
        dict(pid=os.getpid(), ppid=os.getppid(), started_kst=datetime.now(KST).isoformat()),
    )
    print(json.dumps(dict(stage="actionable_started", pid=os.getpid())), flush=True)

    def heartbeat():
        while not stop.wait(15):
            if datetime.now(KST) >= deadline or shutil.disk_usage(root).free < 1073741824:
                stop.set()
            with lock:
                atomic(
                    root / "HEARTBEAT.json",
                    dict(
                        pid=os.getpid(),
                        kst=datetime.now(KST).isoformat(),
                        records=records,
                        usage=base.usage_in(root),
                        stop=stop.is_set(),
                    ),
                )

    threading.Thread(target=heartbeat, daemon=True).start()

    def job(arm):
        folder = root / "branches" / arm
        started = time.monotonic()
        caches = []
        budget = SharedBudget(folder, ARM_CAP, ARM_CAP, empty_response_attempts=1)
        with lock:
            records[arm] = {"status": "running"}
            collect(root, pr, records)

        def backend(raw, c, d):
            base.install_http_limit(raw, root)
            wrapped = base.ExactCache(
                RecordingGuard(
                    base.CallLimiter(budget.wrap(raw, c, d), root), d / "requests.jsonl"
                ),
                cache,
            )
            caches.append(wrapped)
            return wrapped

        def observe(loop, events, retrievals):
            save_boundary(loop, folder)
            state = dict(
                tick_exclusive=loop.tick_now + 1,
                agents={a.name: a.state.snapshot() for a in loop.agents},
                tasks={t.id: t.snapshot() for t in loop.env.org.tasks.values()},
            )
            with (folder / "state_window.jsonl").open("a") as f:
                f.write(json.dumps(state) + "\n")
            atomic(
                folder / "progress.json",
                dict(tick_exclusive=loop.tick_now + 1, usage=base.usage_in(folder)),
            )
            if loop.tick_now + 1 in (72, 76):
                atomic(
                    folder / ("PRIMARY.json" if loop.tick_now + 1 == 72 else "SECONDARY.json"),
                    endpoint(initial, state, cfg, context["common_facts"]["task"]),
                )
            print(
                json.dumps(
                    dict(arm=arm, tick_exclusive=loop.tick_now + 1, usage=base.usage_in(folder))
                ),
                flush=True,
            )

        try:
            result = run_scenario(
                cfg.scenario.id,
                folder,
                backend=cfg.backend,
                resume=True,
                allow_repeated=True,
                resolved_config=cfg,
                max_total_tokens=ARM_CAP,
                workers=4,
                flex=True,
                flex_fallback=False,
                retrieval_cache=False,
                record_tape=False,
                stop=stop,
                rate_gate=rate,
                configure_backend=backend,
                on_tick=observe,
                configure_loop=level_setup(arm, 60, folder, common, candidate_context=context),
            )
            record = dict(
                status=result.get("run_status", "unknown"), seconds=time.monotonic() - started
            )
        except Exception as exc:
            record = dict(status="failed", error_type=type(exc).__name__, error=str(exc)[:600])
            atomic(folder / "FAILURE.json", record)
        finally:
            for c in caches:
                c.close()
        with lock:
            records[arm] = record
            collect(root, pr, records)
        return record

    family = SimpleNamespace(
        budget_parent=str(base.PARENT),
        approved_family_token_cap=50000000 - 26958,
        aggregate_token_cap=CAP,
        revision=pr["version"],
    )
    try:
        with family_budget(root, family):
            records.update(base.independent_map(ARMS, job, workers=3))
    except Exception as exc:
        atomic(root / "FAILURE.json", dict(error_type=type(exc).__name__, error=str(exc)[:600]))
    finally:
        stop.set()
        held = {}
        for path in root.rglob("budget_reservations.json"):
            if path.parent != root:
                held.update(
                    {
                        str(path.relative_to(root)) + ":" + k: v
                        for k, v in load(path, {}).get("in_flight", {}).items()
                    }
                )
        atomic(root / "budget_reservations.json", dict(in_flight=held, aggregate_token_cap=CAP))
        atomic(root / "budget_uncertainty.json", dict(reserved_tokens=sum(held.values())))
        collect(root, pr, records)
        atomic(
            root / "STATUS.json",
            dict(
                status="finished",
                runs=records,
                all_primary_endpoints=all(
                    (root / "branches" / a / "PRIMARY.json").exists() for a in ["C0", *ARMS]
                ),
                all_new_arms_completed=all(
                    records.get(a, {}).get("status") == "completed" for a in ARMS
                ),
                usage=base.usage_in(root),
                finished_kst=datetime.now(KST).isoformat(),
            ),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    root = args.output.absolute()
    if args.prepare:
        prepare(root)
        return
    if args.launch:
        if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
            raise PermissionError("Paid guard required")
        if (root / "LAUNCH.json").exists():
            raise ValueError("Never launch the same paid comparison twice")
        if datetime.now(KST) >= datetime.fromisoformat(
            load(root / "protocol.json")["deadline_kst"]
        ):
            raise ValueError("Deadline elapsed")
        with (root / "worker.log").open("ab", buffering=0) as stream:
            child = subprocess.Popen(
                [
                    "/usr/bin/caffeinate",
                    "-i",
                    str(REPO / ".venv/bin/python"),
                    "-u",
                    str(Path(__file__).absolute()),
                    "--worker",
                    "--output",
                    str(root),
                ],
                cwd=REPO,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
        atomic(root / "LAUNCH.json", dict(pid=child.pid, started_kst=datetime.now(KST).isoformat()))
        print(json.dumps(dict(pid=child.pid)))
        return
    if args.worker:
        run(root)
        return
    parser.error("Choose prepare, launch or worker")


if __name__ == "__main__":
    main()
