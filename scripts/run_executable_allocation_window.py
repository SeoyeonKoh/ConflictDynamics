"""Small paid paired continuation using existing run_scenario, SharedBudget and family lock."""

import argparse
import hashlib
import json
import os
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_trial import (
    SharedBudget,
    atomic,
    digest,
    rows,
    usage_in,
)
from conflict_sim.llm import SharedRateGate
from conflict_sim.models import Config
from conflict_sim.nightly import KST, family_budget
from conflict_sim.storage import truncate_run
from conflict_sim.usage_audit import current_context

REPO = Path(__file__).resolve().parents[1]
SOURCES = [("seed-1401", "adaptive-v19-flex-20261226/baselines/pilot-1/replicate-1")]


def protocol():
    return dict(
        type="same_state_historical_control_feasibility",
        start=32,
        end_exclusive=48,
        states=SOURCES,
        order=[["seed-1401", "modified"]],
        historical_control="runs/real-integrated-v21-20261226/seed-1401/modified",
        comparator=(
            "Frozen actual-LLM v21 branch, identical initial32 checkpoint and16-tick "
            "horizon. No new control calls; exploratory feasibility, "
            "not a randomized treatment estimate."
        ),
        model="gpt-6-luna",
        flex=True,
        flex_fallback=False,
        aggregate_token_cap=1000000,
        per_run_token_cap=1000000,
        budget_parent=str(REPO / "runs/factorial-night-20261224"),
        approved_family_token_cap=50000000,
        revision="v22_executable_allocation_feasibility",
        historical_v17_additional_reserve=26958,
        primary=[
            "local_vs_portfolio_owner_proposal_confusion",
            "circular_waiting_statements",
            "actor_worker_factual_misattribution",
        ],
        secondary=[
            "unsupported_performance_coverage_or_completion_claims",
            "generated_actual_actions",
            "accepted_worker_ticks",
            "appraisal_citations_and_validation_retries",
            "cost_and_completion",
        ],
        success_rule=(
            "Track explicit proposals separately from accepted assignment and work. "
            "Verify authority, persistence, original progress, recipient knowledge and real "
            "work consequences. Retain/defer remains valid; no forced allocations or conflict. "
            "A zero-proposal result is not execution success."
        ),
        failure_rule=(
            "Complete independent arms within budget; pause on unknown charges or deadline. "
            "If behavior is worse/mixed, re-examine hypothesis rather than retune."
        ),
        limitations=[
            "One same-state historical actual control; no population-effect claim.",
            "Provider sampling is uncontrolled; identical RNG is not identical LLM sampling.",
            "16 ticks cannot establish long-run conflict or intervention efficacy.",
        ],
        treatment=[
            "v21 fixes retained",
            "explicit proposal action, received task options, environment-checked reassignment",
            "unchanged workloads/effort/deadlines/work progress and existing staff",
        ],
        unchanged=[
            "initial workload calendar; reassignment may change actual responsibility",
            "personas cognitive biases",
            "memory contents and embeddings",
            "stress relationships",
            "model temperature reasoning settings",
            "engine RNG",
        ],
        deadline=(datetime.now(KST) + timedelta(minutes=40)).isoformat(),
    )


class RecordingGuard:
    def __init__(self, backend, path):
        self.backend = backend
        self.path = path
        self.lock = threading.Lock()

    def __getattr__(self, k):
        return getattr(self.backend, k)

    def complete(self, **kw):
        request = dict(
            context={k: v for k, v in current_context().items() if k != "audit_path"},
            system=kw["system"],
            prompt=kw["prompt"],
            model=kw["model"],
            temperature=kw.get("temperature"),
            schema=kw["schema"].__name__ if kw.get("schema") else None,
        )
        try:
            request["response"] = self.backend.complete(**kw)
            return request["response"]
        except Exception as exc:
            request["error_type"] = type(exc).__name__
            raise
        finally:
            with self.lock, self.path.open("a") as f:
                f.write(json.dumps(request, ensure_ascii=False) + "\n")

    def embed(self, texts):
        return self.backend.embed(texts)


def setup_new(loop):
    # Same received facts, newly structured; never expose another agent's private queue.
    for a in loop.agents:
        for m in a.memory.records:
            if m.description.startswith("Recorded local choice: "):
                row = json.loads(m.description.split(": ", 1)[1])
                key = next(
                    (
                        k
                        for k, v in loop.local_choices.items()
                        if v["by"] == row["by"] and v["tick"] == row["tick"]
                    ),
                    None,
                )
                if key:
                    a._decision_records[key] = dict(
                        row,
                        already_decided_as_of=row["tick"],
                        action_type="local_position_or_preparation",
                        authority_owner=row["by"],
                        operational_owner_status="not_established_by_this_local_choice",
                    )
        for r in a._task_receipts.values():
            if r["task"].startswith("X-"):
                r.update(
                    artifact_type="proposal",
                    approval_scope=(
                        "proposal document only; no staffing, measurement or customer consent"
                    ),
                )
    for t in loop.env.org.tasks.values():
        if t.id.startswith("X-"):
            t.spec = t.spec.model_copy(update={"artifact_type": "proposal"})


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--execute", action="store_true")
    a = p.parse_args()
    root = a.output.absolute()
    if root.exists():
        raise ValueError("Fresh root required; never silently resume a paid diagnostic")
    root.mkdir(parents=True)
    pr = protocol()
    atomic(root / "protocol.json", pr)
    budgetplan = dict(
        budget_parent=pr["budget_parent"],
        approved_family_token_cap=50000000,
        aggregate_token_cap=1000000,
        revision=pr["revision"],
    )
    # v17 reserve is external to the family's usage/uncertainty files; explicitly withhold it.
    familyplan = SimpleNamespace(**(budgetplan | {"approved_family_token_cap": 50000000 - 26958}))
    atomic(
        root / "plan.json",
        budgetplan | {"experiment_protocol": "protocol.json", "external_v17_reserve": 26958},
    )
    if not a.execute:
        print(json.dumps(pr, ensure_ascii=False, indent=2))
        return
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid experiment not authorized by environment")
    stop = threading.Event()
    deadline = datetime.fromisoformat(pr["deadline"])

    def watchdog():
        while not stop.wait(1):
            if datetime.now(KST) >= deadline:
                stop.set()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    budget = SharedBudget(root, 1000000, 1000000)
    rate = SharedRateGate(4)
    status = {"status": "running", "arms": [], "protocol_sha256": digest(pr)}
    atomic(root / "STATUS.json", status)
    with family_budget(root, familyplan):
        for state, arm in pr["order"]:
            if stop.is_set():
                break
            src = REPO / "runs" / dict(SOURCES)[state]
            folder = root / state / arm
            folder.mkdir(parents=True)
            cp = json.loads((src / "checkpoints/day-0.json").read_text())
            assert cp["tick"] == 32
            cfg = Config.model_validate(
                json.loads((src / "resolved_config.json").read_text())
            ).model_copy(
                update={
                    "source_grounding": True,
                    "appraisal_evidence_grounding": True,
                    "operational_decision_context": True,
                    "integrated_operational_context": True,
                    "independent_decision_recheck": True,
                    "received_allocation_actions": True,
                    "end_tick_exclusive": 48,
                    "max_total_tokens": 1000000,
                    "flex": True,
                    "flex_fallback": False,
                }
            )
            cfg = cfg.model_copy(
                update={
                    "environment": cfg.environment.model_copy(
                        update={"allow_owned_reassignment": True}
                    )
                }
            )
            assert cfg.backend == "openai" and cfg.model_decide == cfg.model_speak == "gpt-6-luna"
            shutil.copy2(src / "memory.sqlite", folder / "memory.sqlite")
            (folder / "events.jsonl").write_text(
                "".join(json.dumps(e) + "\n" for e in rows(src / "events.jsonl") if e["tick"] < 32)
            )
            (folder / "checkpoints").mkdir()
            atomic(folder / "checkpoints/day-0.json", cp)
            truncate_run(folder, keep_below_tick=32)
            atomic(folder / "resolved_config.json", cfg.model_dump())
            atomic(
                folder / "paused.json",
                {"status": "paused", "tick": 32, "reason": "controlled clone"},
            )
            atomic(
                folder / "manifest.json",
                {
                    "status": "paused",
                    "seed": cfg.random_seed,
                    "source": str(src),
                    "source_checkpoint_sha256": digest(cp),
                    "retrieval_cache": {
                        "enabled": True,
                        "path": str(folder / "retrieval_cache.sqlite"),
                    },
                },
            )
            initial = {
                "checkpoint": digest(cp),
                "memory_file_sha256": hashlib.sha256(
                    (folder / "memory.sqlite").read_bytes()
                ).hexdigest(),
                "config": digest(cfg.model_dump()),
                "state": state,
                "arm": arm,
            }
            atomic(folder / "INITIAL.json", initial)
            record = {"state": state, "arm": arm, "status": "running"}
            status["arms"].append(record)
            atomic(root / "STATUS.json", status)

            def configure_backend(raw, c, d):
                return RecordingGuard(budget.wrap(raw, c, d), d / "requests.jsonl")

            def configure_loop(loop):
                setup_new(loop)
                atomic(folder / "initial_runtime.json", loop.checkpoint(include_live=True))

            def observe(loop, events, retrievals):
                atomic(folder / "progress.json", {"tick_exclusive": loop.tick_now + 1})
                with (folder / "observations.jsonl").open("a") as f:
                    f.write(
                        json.dumps(
                            {
                                "tick": loop.tick_now,
                                "agents": {x.name: x.snapshot()["state"] for x in loop.agents},
                            }
                        )
                        + "\n"
                    )
                if loop.tick_now == 47:
                    atomic(folder / "FINAL.json", loop.checkpoint(include_live=True) | {"tick": 48})

            try:
                result = run_scenario(
                    cfg.scenario.id,
                    folder,
                    backend="openai",
                    resume=True,
                    allow_repeated=True,
                    resolved_config=cfg,
                    record_tape=False,
                    stop=stop,
                    rate_gate=rate,
                    configure_backend=configure_backend,
                    configure_loop=configure_loop,
                    on_tick=observe,
                    max_total_tokens=1000000,
                    flex=True,
                    flex_fallback=False,
                )
                record.update(
                    status=result.get("run_status", "unknown"),
                    reason=result.get("reason"),
                    usage=usage_in(folder),
                )
            except Exception as exc:
                record.update(status="failed", error_type=type(exc).__name__)
                atomic(root / "STATUS.json", status)
                raise
            atomic(root / "STATUS.json", status)
            print(json.dumps(record), flush=True)
            if record["status"] != "completed":
                held = json.loads((root / "budget_reservations.json").read_text()).get(
                    "in_flight", {}
                )
                if held or stop.is_set():
                    break  # unknown charges / stop: preserve reservation, no dependent retry
        held = (
            json.loads((root / "budget_reservations.json").read_text()).get("in_flight", {})
            if (root / "budget_reservations.json").exists()
            else {}
        )
        if held:
            atomic(
                root / "budget_uncertainty.json",
                {
                    "reserved_tokens": sum(held.values()),
                    "reason": "unsettled diagnostic reservations retained, not confirmed usage",
                },
            )
        status.update(
            status="completed"
            if len(status["arms"]) == len(pr["order"])
            and all(x["status"] == "completed" for x in status["arms"])
            else "incomplete",
            usage=usage_in(root),
        )
        atomic(root / "STATUS.json", status)
    stop.set()
    print(json.dumps({"status": status["status"], "usage": status["usage"]}), flush=True)


if __name__ == "__main__":
    main()
