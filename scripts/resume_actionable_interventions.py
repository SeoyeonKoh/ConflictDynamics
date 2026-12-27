# ruff: noqa: E501
"""One same-sample recovery after proven concurrency-only reservation refusal."""

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import run_actionable_interventions as study
import run_autonomous_interventions as base
from resume_autonomous_T3 import PartialTickReplay, request_key
from run_executable_allocation_window import RecordingGuard
from utterance_alias_repair import normalize

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_levels import level_setup
from conflict_sim.intervention_trial import SharedBudget, atomic, backup_memory, load, save_boundary
from conflict_sim.llm import SharedRateGate
from conflict_sim.models import Config
from conflict_sim.nightly import KST, family_budget
from conflict_sim.usage_audit import current_context


class SameTickReplay(PartialTickReplay):
    def __init__(self, backend, requests, path, tick):
        super().__init__(backend, [], path)
        self.identities = {}
        for index, q in enumerate(requests):
            if q.get("context", {}).get("tick") == tick and q.get("response"):
                key = request_key(q)
                self.saved[key].append((index, q["response"]))
                self.identities[key] = (
                    q["context"].get("agent"),
                    tick,
                    q["context"].get("call_type"),
                )

    def complete(self, **kw):
        ctx = current_context()
        identity = (ctx.get("agent"), ctx.get("tick"), ctx.get("call_type"))
        q = dict(
            context=ctx,
            system=kw["system"],
            prompt=kw["prompt"],
            model=kw["model"],
            temperature=kw.get("temperature"),
            schema=kw["schema"].__name__ if kw.get("schema") else None,
        )
        pending = [
            key for key, owner in self.identities.items() if owner == identity and self.saved[key]
        ]
        if pending and request_key(q) not in pending:
            raise ValueError(
                "Completed same-actor response exists but prompt changed; no new API call"
            )
        return super().complete(**kw)


def proof(root, alias_repair=False):
    status = load(root / "STATUS.json")
    if status.get("status") != "finished":
        raise ValueError("Wait for the independent original batch to finish")
    if load(root / "budget_reservations.json", {}).get("in_flight"):
        raise ValueError("Ambiguous charges cannot be released")
    cases = {}
    for arm in study.ARMS:
        folder = root / "branches" / arm
        if status["runs"][arm]["status"] != "paused":
            continue
        paused = load(folder / "paused.json")
        if alias_repair and paused.get("reason", "").startswith("Invalid appraisal"):
            changes = []
            for q in base.safe_rows(folder / "requests.jsonl"):
                if q.get("context", {}).get("tick") == paused["tick"]:
                    _, fixed = normalize(q)
                    changes.extend(fixed)
            if not changes:
                raise ValueError("No uniquely recoverable evidence alias")
            cases[arm] = dict(
                tick=paused["tick"],
                alias_repairs=changes,
                repair_only_evidence_identity=True,
                scores_and_reasons_unchanged=True,
                aggregate_cap=study.CAP,
            )
            continue
        if paused.get("reason") != "Reserved token ceiling reached; no new API call":
            continue
        if load(folder / "budget_reservations.json").get("in_flight"):
            raise ValueError("Unsettled request in paused arm")
        requests = list(base.safe_rows(folder / "requests.jsonl"))
        failures = [
            q
            for q in requests
            if q.get("error_type") and q.get("context", {}).get("tick") == paused["tick"]
        ]
        if not failures:
            raise ValueError("Missing pre-dispatch failure evidence")
        audit = list(base.safe_rows(folder / "llm_audit.jsonl"))
        cfg = load(folder / "resolved_config.json")
        bounds = []
        for q in failures:
            c = q["context"]
            matching = [
                e
                for e in audit
                if e.get("tick") == c["tick"]
                and e.get("agent") == c.get("agent")
                and e.get("call_type") == c.get("call_type")
                and e.get("event") in ("transport_attempt", "completion")
            ]
            if matching:
                raise ValueError("The failed request might have been sent")
            bounds.append(
                len((q["system"] + q["prompt"]).encode())
                + max(cfg["max_tokens_decide"], cfg["max_tokens_speak"])
                + 4096
            )
        spent = base.usage_in(folder)["total"]
        if spent + max(bounds) > study.ARM_CAP:
            continue
        cases[arm] = dict(
            aggregate_remaining=study.CAP - base.usage_in(root)["total"],
            administrative_policy="Unused arm quota pooled under unchanged aggregate cap; primary endpoints first; one request at a time",
            tick=paused["tick"],
            spent=spent,
            remaining=study.ARM_CAP - spent,
            refused_request_bounds=bounds,
            pre_dispatch=True,
            changed_fields=["workers:4->1 (transport concurrency only)"],
            same_models_prompts_candidates_state_and_horizons=True,
        )
    return cases


def run(root, alias_repair=False):
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid guard required")
    pr = load(root / "protocol.json")
    deadline = datetime.fromisoformat(pr["deadline_kst"])
    if datetime.now(KST) >= deadline:
        raise ValueError("Original frozen deadline elapsed")
    cases = proof(root, alias_repair)
    if not cases:
        raise ValueError("No proven recoverable concurrency-only pause")
    for path, sha in load(root / "implementation_hashes.json").items():
        if hashlib.sha256((study.REPO / path).read_bytes()).hexdigest() != sha:
            raise ValueError("Frozen implementation changed")
    attempt = datetime.now(KST).strftime("%H%M%S")
    if (root / "RECOVERY_PROOF.json").exists():
        shutil.copy2(
            root / "RECOVERY_PROOF.json", root / ("RECOVERY_PROOF_before_" + attempt + ".json")
        )
    atomic(root / ("RECOVERY_PROOF_" + attempt + ".json"), cases)
    atomic(root / "RECOVERY_PROOF.json", cases)
    original = load(root / "STATUS.json")
    records = json.loads(json.dumps(original["runs"]))
    for name in ["STATUS.json", "PID.json", "RESULTS.json"]:
        shutil.copy2(root / name, root / (name + ".before_recovery_" + attempt))
    for arm in cases:
        folder = root / "branches" / arm
        archive = folder / ("reservation_recovery_archive_" + attempt)
        archive.mkdir()
        backup_memory(folder / "memory.sqlite", archive / "memory.sqlite")
        for name in [
            "events.jsonl",
            "frames.jsonl",
            "inspect.jsonl",
            "paused.json",
            "resolved_config.json",
            "checkpoints/day-999999.json",
        ]:
            source = folder / name
            if source.exists():
                shutil.copy2(source, archive / source.name)
    base.CALL_COUNTS.clear()
    base.CALL_COUNTS.update(load(root / "CALL_COUNTS.json")["counts"])
    base.CALL_LIMITS = study.LIMITS
    stop = threading.Event()
    gate = SharedRateGate(1)
    active_stop = []
    budget = SharedBudget(root, study.CAP, study.CAP, empty_response_attempts=1)
    lock = threading.RLock()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)

    def request_stop(*args):
        stop.set()
        for event in active_stop:
            event.set()

    for sig in [signal.SIGTERM, signal.SIGINT]:
        signal.signal(sig, request_stop)
    atomic(
        root / "PID.json",
        dict(pid=os.getpid(), ppid=os.getppid(), stage="same_sample_reservation_recovery"),
    )
    atomic(root / "STATUS.json", dict(status="recovering", runs=records))
    for arm in cases:
        records[arm] = dict(status="running", recovery="sequential reservation")

    def monitor():
        while not stop.wait(15):
            if datetime.now(KST) >= deadline:
                stop.set()
                for event in active_stop:
                    event.set()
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

    threading.Thread(target=monitor, daemon=True).start()
    context = load(root / "candidate_context.json")
    common = load(root / "COMMON_SOLUTION.json")["solution"]
    initial = load(Path(pr["source"]) / "FINAL.json")

    def job(arm, boundary):
        if stop.is_set():
            return records[arm]
        local_stop = threading.Event()
        active_stop[:] = [local_stop]
        folder = root / "branches" / arm
        cfg = Config.model_validate(load(folder / "resolved_config.json"))
        saved = list(base.safe_rows(folder / "requests.jsonl"))
        if alias_repair:
            normalized = []
            fixes = []
            for q in saved:
                if q.get("context", {}).get("tick") == load(folder / "paused.json")["tick"]:
                    q, changes = normalize(q)
                    fixes.extend(changes)
                normalized.append(q)
            saved = normalized
            atomic(folder / ("EVIDENCE_ALIAS_REPAIR_" + attempt + ".json"), fixes)
        caches = []

        def backend(raw, c, d):
            base.install_http_limit(raw, root)
            wrapped = base.ExactCache(
                SameTickReplay(
                    RecordingGuard(
                        base.CallLimiter(budget.wrap(raw, c, d), root), d / "requests.jsonl"
                    ),
                    saved,
                    d / "resume_replay.jsonl",
                    load(folder / "paused.json")["tick"],
                ),
                root / "shared_exact_embeddings.sqlite",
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
                    study.endpoint(initial, state, cfg, context["common_facts"]["task"]),
                )
            if boundary == 72 and loop.tick_now + 1 == 72:
                local_stop.set()
            print(
                json.dumps(dict(arm=arm, tick_exclusive=loop.tick_now + 1, recovery=True)),
                flush=True,
            )

        began = time.monotonic()
        try:
            result = run_scenario(
                cfg.scenario.id,
                folder,
                backend=cfg.backend,
                resume=True,
                allow_repeated=True,
                resolved_config=cfg,
                max_total_tokens=study.ARM_CAP,
                workers=1,
                flex=True,
                flex_fallback=False,
                retrieval_cache=False,
                record_tape=False,
                stop=local_stop,
                rate_gate=gate,
                configure_backend=backend,
                on_tick=observe,
                configure_loop=level_setup(arm, 60, folder, common, candidate_context=context),
            )
            record = dict(
                status="primary_complete"
                if boundary == 72 and (folder / "PRIMARY.json").exists()
                else result.get("run_status", "unknown"),
                seconds=records[arm].get("seconds", original["runs"][arm].get("seconds", 0))
                + time.monotonic()
                - began,
                recovery="Same sample; sequential local reservation; exact completed response replay",
            )
        except Exception as exc:
            record = dict(status="failed", error_type=type(exc).__name__, error=str(exc)[:600])
        finally:
            for cache in caches:
                cache.close()
        with lock:
            records[arm] = record
            study.collect(root, pr, records)
        return record

    family = SimpleNamespace(
        budget_parent=str(base.PARENT),
        approved_family_token_cap=50000000 - 26958,
        aggregate_token_cap=study.CAP,
        revision="v24_same_sample_reservation_recovery",
    )
    try:
        with family_budget(root, family):
            for boundary in (72, 76):
                for arm in cases:
                    if boundary == 76 and records[arm].get("status") != "primary_complete":
                        continue
                    job(arm, boundary)
    finally:
        stop.set()
        held = {str(k): v for k, v in budget.reservations.items()}
        for p in root.rglob("budget_reservations.json"):
            if p.parent != root:
                held.update(
                    {
                        str(p.relative_to(root)) + ":" + k: v
                        for k, v in load(p, {}).get("in_flight", {}).items()
                    }
                )
        atomic(
            root / "budget_reservations.json", dict(in_flight=held, aggregate_token_cap=study.CAP)
        )
        atomic(root / "budget_uncertainty.json", dict(reserved_tokens=sum(held.values())))
        study.collect(root, pr, records)
        atomic(
            root / "STATUS.json",
            dict(
                status="finished",
                runs=records,
                all_primary_endpoints=all(
                    (root / "branches" / a / "PRIMARY.json").exists() for a in ["C0", *study.ARMS]
                ),
                all_new_arms_completed=all(
                    records.get(a, {}).get("status") == "completed" for a in study.ARMS
                ),
                usage=base.usage_in(root),
                finished_kst=datetime.now(KST).isoformat(),
                recovery=cases,
            ),
        )
        subprocess.run(
            [
                str(study.REPO / ".venv/bin/python"),
                str(study.REPO / "scripts/analyze_actionable_interventions.py"),
                str(root),
            ],
            check=False,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--proof", action="store_true")
    p.add_argument("--alias-repair", action="store_true")
    p.add_argument("--wait", action="store_true")
    args = p.parse_args()
    if args.proof:
        print(json.dumps(proof(args.root, args.alias_repair), ensure_ascii=False, indent=2))
    else:
        if args.wait:
            deadline = datetime.fromisoformat(load(args.root / "protocol.json")["deadline_kst"])
            while load(args.root / "STATUS.json", {}).get("status") != "finished":
                if datetime.now(KST) >= deadline:
                    raise ValueError("Original deadline elapsed while waiting; no new API call")
                time.sleep(5)
        run(args.root, args.alias_repair)
