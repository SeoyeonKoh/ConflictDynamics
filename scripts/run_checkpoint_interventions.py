"""Four exploratory arms forked from one reviewed public-conflict checkpoint.

No automatic hostility classifier. A separate evidence-backed gate is required.
"""

import argparse
import gzip
import json
import math
import os
import shutil
import signal
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_trial import (
    ARMS,
    SharedBudget,
    atomic,
    backup_memory,
    clone_start,
    digest,
    load,
    measure,
    save_boundary,
    treatment_setup,
)
from conflict_sim.llm import SharedRateGate
from conflict_sim.models import Config
from conflict_sim.storage import truncate_run


def first_free_tick(cfg, start, people, last_available):
    span = cfg.ticks_per_day + cfg.overtime_ticks_per_day
    lunch = cfg.weekly_operations.lunch_start_tick if cfg.weekly_operations else 16
    calendar = list(cfg.scenario.meetings)
    if cfg.weekly_operations:
        calendar += list(cfg.weekly_operations.blocks)
    for tick in range(start, last_available + 1):
        day, within = divmod(tick, span)
        if within + 2 > cfg.ticks_per_day or any(
            lunch <= t < lunch + 4 for t in (within, within + 1)
        ):
            continue
        if any(
            b.day == day
            and set(b.participants) & set(people)
            and b.tick < within + 2
            and within < b.tick + b.duration_ticks
            for b in calendar
        ):
            continue
        return tick
    raise ValueError("No common observed two-tick intervention slot after the trigger")


def prepare(baseline, root, gate):
    if not isinstance(gate, dict):
        raise ValueError("A review gate file is required")
    if gate.get("status") != "passed_public_relationship_conflict_criterion" or not gate.get(
        "eligible_for_intervention"
    ):
        raise ValueError("A passed public semantic review and eligibility gate are required")
    if gate.get("critical_state_error_affects_trigger") is not False:
        raise ValueError("Trigger factual grounding must be reviewed explicitly")
    run = baseline / "replicate-1"
    cfg = Config.model_validate(load(run / "resolved_config.json"))
    if load(run / "manifest.json").get("status") != "completed":
        raise ValueError("Baseline must be complete before retrospective checkpoint selection")
    posts = [
        json.loads(line) for line in (run / "corpus/utterances.jsonl").read_text().splitlines()
    ]
    utterance = next((u for u in posts if u["id"] == gate.get("trigger_utterance_id")), None)
    conversations = load(run / "corpus/conversations.json")
    if not utterance or not conversations[utterance["conversation_id"]]["meta"].get("public"):
        raise ValueError("Trigger is absent or private")
    if utterance["reply-to"] is None and not utterance["conversation_id"].startswith("talk:"):
        raise ValueError("A supplied meeting agenda cannot be the generated trigger")
    if (
        gate.get("trigger_quote") != utterance["text"]
        or gate.get("trigger_tick") != utterance["timestamp"]
    ):
        raise ValueError("Reviewed quote/tick must exactly match the original public utterance")
    parties = gate.get("parties", ["HDS-002", "HDS-005"])
    if len(parties) != 2 or set(parties) != {"HDS-002", "HDS-005"}:
        raise ValueError("This pilot requires the two reviewed Planning/Engineering leads")
    manager = "HDS-001"
    available = max(
        int(p.name.split("-")[-1].split(".")[0])
        for p in (baseline / "fork_points").glob("*.json.gz")
    )
    fork = first_free_tick(cfg, utterance["timestamp"] + 1, [manager, *parties], available)
    with gzip.open(baseline / "fork_points" / f"next-tick-{fork:03d}.json.gz", "rt") as stream:
        state = json.load(stream)
    if state["tick"] != fork:
        raise ValueError("Checkpoint tick mismatch")
    source = root / "source_state"
    recovery = None
    if any("runtime_context" not in a for a in state["agents"].values()):
        from conflict_sim.historical_checkpoint import recover_at_tick

        recovery = recover_at_tick(run, source, fork, state)
        state = recovery["state"]
    else:
        source.mkdir(parents=True)
        atomic(source / "selected_checkpoint.json", {"scenario": cfg.scenario.id, "state": state})
        backup_memory(run / "memory.sqlite", source / "memory.sqlite")
        shutil.copy2(run / "events.jsonl", source / "events.jsonl")
    for name in ("frames.jsonl", "inspect.jsonl"):
        if (run / name).exists():
            shutil.copy2(run / name, source / name)
    truncate_run(source, keep_below_tick=fork)
    for name in ("frames.jsonl", "inspect.jsonl"):
        path = source / name
        if path.exists():
            kept = [
                line
                for line in path.read_text().splitlines()
                if isinstance(json.loads(line).get("tick"), int) and json.loads(line)["tick"] < fork
            ]
            path.write_text("".join(line + "\n" for line in kept))
    end = fork + 96
    cfg = Config.model_validate(
        cfg.model_dump()
        | {
            "flex": True,
            "flex_fallback": False,
            "max_total_tokens": 9_000_000,
            "end_tick_exclusive": end,
            "max_days": math.ceil(end / (cfg.ticks_per_day + cfg.overtime_ticks_per_day)),
            "trial_safe_plans": True,
            "trial_strict_work_adjustment": True,
        }
    )
    hashes = [clone_start(source, root / "branches" / arm, cfg, None) for arm in ARMS]
    if len(set(hashes)) != 1 or hashes[0] != digest(state):
        raise ValueError("Initial states, including RNG, must be byte-equivalent")
    atomic(
        root / "fork_provenance.json",
        {
            "baseline": str(baseline),
            "trigger": gate,
            "fork_next_tick": fork,
            "offline_runtime_recovery": {k: v for k, v in recovery.items() if k != "state"}
            if recovery
            else None,
            "trigger_to_fork_ticks": fork - utterance["timestamp"],
            "initial_state_sha256": digest(state),
            "followup_ticks": 96,
            "end_tick_exclusive": end,
            "arms": list(ARMS),
            "selection": "earliest calendar-free observed checkpoint after reviewed trigger",
            "strict_T3_scope": (
                "authorized non-noop internal deadline/priority adjustment; no owner reassignment"
            ),
            "interpretation": (
                "one common state, one run per arm; exploratory, no significance claim"
            ),
        },
    )
    return cfg, state, fork, manager, parties


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--gate", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--resume", action="store_true")
    args = p.parse_args()
    root = args.output.absolute()
    if args.resume:
        previous = load(root / "fork_provenance.json")
        if (
            not previous
            or previous["baseline"] != str(args.baseline.absolute())
            or previous["trigger"] != load(args.gate)
        ):
            raise ValueError("Resume must use the same baseline and reviewed gate")
        cfg = Config.model_validate(load(root / "branches/C0/resolved_config.json"))
        state = load(root / "source_state/selected_checkpoint.json")["state"]
        fork, manager = previous["fork_next_tick"], "HDS-001"
        parties = previous["trigger"].get("parties", ["HDS-002", "HDS-005"])
    else:
        if root.exists():
            raise FileExistsError("Use a fresh output directory; do not overwrite trial evidence")
        cfg, state, fork, manager, parties = prepare(
            args.baseline.absolute(), root, load(args.gate)
        )
    if not args.execute:
        print(json.dumps(load(root / "fork_provenance.json"), ensure_ascii=False, indent=2))
        return
    if os.getenv("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid experiment guard is required")
    budget = SharedBudget(root, 36_000_000, 9_000_000)
    rate = SharedRateGate(8)
    stop = threading.Event()

    def job(arm):
        folder = root / "branches" / arm
        if load(folder / "manifest.json").get("status") == "completed":
            return {
                "arm": arm,
                "status": "completed",
                "skipped_existing": True,
                "fidelity": load(folder / "treatment.json", {}).get("fidelity"),
            }
        if not (folder / "paused.json").exists():
            boundary = load(folder / "checkpoints/day-999999.json")
            if not boundary:
                raise ValueError("No safe checkpoint for interrupted branch")
            atomic(
                folder / "paused.json",
                {
                    "status": "paused",
                    "tick": boundary["tick"],
                    "reason": "resume from persisted safe boundary",
                },
            )

        def observe(loop, events, retrievals):
            save_boundary(loop, folder)
            if loop.tick_now == loop.last_tick:
                atomic(
                    folder / "outcomes.json",
                    measure(loop, state["agents"], fork, parties, "Q-reconcile", "Q-existing"),
                )

        result = run_scenario(
            cfg.scenario.id,
            folder,
            backend=cfg.backend,
            allow_repeated=True,
            resolved_config=cfg,
            resume=True,
            record_tape=False,
            max_total_tokens=9_000_000,
            flex=True,
            flex_fallback=False,
            rate_gate=rate,
            stop=stop,
            on_tick=observe,
            configure_backend=budget.wrap,
            configure_loop=treatment_setup(
                arm, fork, manager, parties, folder, cfg.backend == "demo"
            ),
        )
        return {
            "arm": arm,
            "status": load(folder / "manifest.json")["status"],
            "fidelity": load(folder / "treatment.json", {}).get("fidelity"),
            "result_status": result.get("run_status"),
        }

    previous_handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in previous_handlers:
        signal.signal(sig, lambda signum, frame: stop.set())
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(job, ARMS))
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
    atomic(
        root / "RESULTS.json",
        {"runs": results, "followup_ticks_each": 96, "do_not_infer_significance": True},
    )
    print(json.dumps(results, ensure_ascii=False))
    return 0 if all(r["status"] == "completed" for r in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
