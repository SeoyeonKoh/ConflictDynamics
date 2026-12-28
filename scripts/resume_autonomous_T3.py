# ruff: noqa: E501  (recovery audit descriptions)
"""Resume the same T3 sample after a proven pre-dispatch input-length rejection.

No prompt truncation, model change, new intervention, or replay across experimental arms.
Completed responses from the interrupted tick may be reused once for byte-identical requests.
"""

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import run_autonomous_interventions as trial
from run_executable_allocation_window import RecordingGuard

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_levels import level_setup
from conflict_sim.intervention_trial import (
    SharedBudget,
    atomic,
    digest,
    load,
    measure,
    public_posts,
    save_boundary,
)
from conflict_sim.llm import SharedRateGate
from conflict_sim.models import Config
from conflict_sim.nightly import KST, family_budget
from conflict_sim.usage_audit import current_context

REPO = trial.REPO
KEEP_AWAKE = trial.KEEP_AWAKE
ROOT = REPO / "runs/autonomous-interventions-20261227"
FOLDER = ROOT / "branches/T3"


def request_key(q):
    ctx = q.get("context", {})
    return digest(
        [
            ctx.get("agent"),
            ctx.get("tick"),
            q.get("system"),
            q.get("prompt"),
            q.get("model"),
            q.get("temperature"),
            q.get("schema"),
        ]
    )


def proof():
    paused = load(FOLDER / "paused.json")
    cfg = load(FOLDER / "resolved_config.before_resume.json") or load(
        FOLDER / "resolved_config.json"
    )
    if paused.get("tick") != 70 or not paused.get("reason", "").startswith(
        "Input exceeds max_input_chars"
    ):
        raise ValueError("This recovery is only for the documented local length rejection at70")
    requests = list(trial.safe_rows(FOLDER / "requests.jsonl"))
    failed = [
        q
        for q in requests
        if q.get("error_type")
        and q.get("context", {}).get("tick") == 70
        and q["context"].get("agent") == "HDS-002"
    ]
    if len(failed) != 1:
        raise ValueError("Ambiguous failed request")
    q = failed[0]
    events = [
        a
        for a in trial.safe_rows(FOLDER / "llm_audit.jsonl")
        if a.get("agent") == "HDS-002"
        and a.get("tick") == 70
        and a.get("call_type") == "act"
        and a.get("event") in ["transport_attempt", "transport_response", "completion"]
    ]
    if events:
        raise ValueError("Cannot release a possibly transmitted request reservation")
    bound = (
        len((q["system"] + q["prompt"]).encode())
        + max(cfg["max_tokens_decide"], cfg["max_tokens_speak"])
        + 4096
    )
    reservation = load(FOLDER / "budget_reservations.before_resume.json") or load(
        FOLDER / "budget_reservations.json"
    )
    if list(reservation.get("in_flight", {}).values()) != [bound]:
        raise ValueError("Unexpected reservation")
    maxima = {}
    for arm in ["C0", "T1", "T2"]:
        maxima[arm] = max(
            len(q["system"]) + len(q["prompt"])
            for q in trial.safe_rows(ROOT / "branches" / arm / "requests.jsonl")
        )
    if any(x > cfg["max_input_chars"] for x in maxima.values()):
        raise ValueError("Other arms also crossed old ceiling")
    return dict(
        cause="local_pre_dispatch_character_ceiling",
        failed_request_sha256=request_key(q),
        old_ceiling=cfg["max_input_chars"],
        new_ceiling=96000,
        failed_request_chars=len(q["system"]) + len(q["prompt"]),
        transport_events_for_failed_request=0,
        resolved_not_sent_reservation=bound,
        completed_arm_max_input_chars=maxima,
        changed_payload_fields=[],
        equivalence="Larger transport-validation ceiling only; no prompt/model/memory/decision-policy changes. Inactive bound in completed arms.",
        scope="Same T3 sample, checkpoint70 to original end80; no completed arm rerun.",
    )


class PartialTickReplay:
    def __init__(self, backend, requests, path):
        self.backend = backend
        self.path = path
        self.saved = defaultdict(deque)
        self.lock = threading.Lock()
        for index, q in enumerate(requests):
            if q.get("context", {}).get("tick") == 70 and q.get("response"):
                self.saved[request_key(q)].append((index, q["response"]))

    def __getattr__(self, key):
        return getattr(self.backend, key)

    def complete(self, **kw):
        q = dict(
            context=current_context(),
            system=kw["system"],
            prompt=kw["prompt"],
            model=kw["model"],
            temperature=kw.get("temperature"),
            schema=kw["schema"].__name__ if kw.get("schema") else None,
        )
        with self.lock:
            values = self.saved.get(request_key(q))
            if values:
                index, response = values.popleft()
                with self.path.open("a") as stream:
                    stream.write(
                        json.dumps(
                            dict(
                                event="recovered_same_tick_response",
                                source_request_index=index,
                                request_sha256=request_key(q),
                                response_sha256=hashlib.sha256(response.encode()).hexdigest(),
                            )
                        )
                        + "\n"
                    )
                return response
        return self.backend.complete(**kw)

    def embed(self, texts):
        return self.backend.embed(texts)


def run():
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid guard required")
    pr = load(ROOT / "execution_protocol.json")
    if datetime.now(KST) >= datetime.fromisoformat(pr["deadline_kst"]):
        raise ValueError("Original deadline passed")
    p = proof()
    atomic(ROOT / "RECOVERY_PROOF.json", p)
    for path in [
        FOLDER / "budget_reservations.json",
        ROOT / "budget_reservations.json",
        ROOT / "budget_uncertainty.json",
        ROOT / "STATUS.json",
        ROOT / "PID.json",
        FOLDER / "resolved_config.json",
        FOLDER / "paused.json",
    ]:
        target = path.with_name(path.stem + ".before_resume" + path.suffix)
        if not target.exists():
            shutil.copy2(path, target)
    archive = FOLDER / "recovery_archive"
    archive.mkdir(exist_ok=True)
    from conflict_sim.intervention_trial import backup_memory

    if not (archive / "memory_before_resume.sqlite").exists():
        backup_memory(FOLDER / "memory.sqlite", archive / "memory_before_resume.sqlite")
    for source in [
        FOLDER / "events.jsonl",
        FOLDER / "frames.jsonl",
        FOLDER / "inspect.jsonl",
        FOLDER / "checkpoints/day-999999.json",
    ]:
        target = archive / source.name
        if source.exists() and not target.exists():
            shutil.copy2(source, target)
    atomic(
        FOLDER / "budget_reservations.json",
        dict(in_flight={}, aggregate_token_cap=pr["actual_per_arm_token_cap"]),
    )
    atomic(ROOT / "budget_reservations.json", dict(in_flight={}, aggregate_token_cap=trial.CAP))
    atomic(
        ROOT / "budget_uncertainty.json",
        dict(reserved_tokens=0, justification="RECOVERY_PROOF.json"),
    )
    cfg = Config.model_validate(load(FOLDER / "resolved_config.json")).model_copy(
        update={"max_input_chars": p["new_ceiling"]}
    )
    atomic(FOLDER / "resolved_config.json", cfg.model_dump())
    trial.CALL_COUNTS.update(load(ROOT / "CALL_COUNTS.json")["counts"])
    previous = load(ROOT / "STATUS.before_resume.json")
    records = {arm: dict(record) for arm, record in previous["runs"].items()}
    records["T3"] = {"status": "running", "recovery": "local_input_ceiling_only"}
    stop = threading.Event()
    caches = []
    start = time.monotonic()
    gate = SharedRateGate(4)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    for sig in [signal.SIGTERM, signal.SIGINT]:
        signal.signal(sig, lambda *args: stop.set())
    atomic(
        ROOT / "PID.json",
        dict(
            pid=os.getpid(),
            ppid=os.getppid(),
            started_kst=datetime.now(KST).isoformat(),
            stage="T3_resume",
        ),
    )
    print(json.dumps(dict(stage="T3_resume_started", pid=os.getpid(), proof=p)), flush=True)

    def heartbeat():
        while not stop.wait(15):
            if datetime.now(KST) >= datetime.fromisoformat(pr["deadline_kst"]):
                stop.set()
            atomic(
                ROOT / "HEARTBEAT.json",
                dict(
                    pid=os.getpid(),
                    kst=datetime.now(KST).isoformat(),
                    records=records,
                    usage=trial.usage_in(ROOT),
                    stop=stop.is_set(),
                ),
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    budget = SharedBudget(
        FOLDER,
        pr["actual_per_arm_token_cap"],
        pr["actual_per_arm_token_cap"],
        empty_response_attempts=1,
    )
    old_requests = list(trial.safe_rows(FOLDER / "requests.jsonl"))

    def backend(raw, c, d):
        trial.install_http_limit(raw, ROOT)
        recorded = RecordingGuard(
            trial.CallLimiter(budget.wrap(raw, c, d), ROOT), d / "requests.jsonl"
        )
        replay = PartialTickReplay(recorded, old_requests, d / "resume_replay.jsonl")
        cache = trial.ExactCache(replay, ROOT / "shared_exact_embeddings.sqlite")
        caches.append(cache)
        return cache

    initial = load(FOLDER / "PRE_TREATMENT.json")
    treatment_tick = pr["actual_intervention_tick"]

    def observe(loop, events, retrievals):
        save_boundary(loop, FOLDER)
        with (FOLDER / "state_window.jsonl").open("a") as stream:
            stream.write(
                json.dumps(
                    dict(
                        tick_exclusive=loop.tick_now + 1,
                        agents={a.name: a.state.snapshot() for a in loop.agents},
                        tasks={
                            t.id: dict(
                                owner=t.owner,
                                due=t.due,
                                worked=t.worked,
                                worked_by=dict(t.worked_by),
                                done_tick=t.done_tick,
                                lifecycle=t.lifecycle,
                            )
                            for t in loop.env.org.tasks.values()
                        },
                    )
                )
                + "\n"
            )
        atomic(
            FOLDER / "progress.json",
            dict(tick_exclusive=loop.tick_now + 1, usage=trial.usage_in(FOLDER)),
        )
        print(
            json.dumps(
                dict(
                    stage="T3_resume",
                    tick_exclusive=loop.tick_now + 1,
                    usage=trial.usage_in(FOLDER),
                )
            ),
            flush=True,
        )
        if loop.tick_now == loop.last_tick:
            atomic(
                FOLDER / "FINAL.json",
                loop.checkpoint(include_live=True) | {"tick": loop.tick_now + 1},
            )
            atomic(
                FOLDER / "outcomes.json",
                measure(
                    loop,
                    initial["agents"],
                    treatment_tick,
                    ["HDS-002", "HDS-005"],
                    "Q-reconcile",
                    "Q-existing",
                ),
            )
            atomic(
                FOLDER / "evidence.json",
                dict(
                    public_posts=[x for x in public_posts(loop) if x["tick"] >= treatment_tick],
                    allocation=[
                        e
                        for e in trial.safe_rows(FOLDER / "events.jsonl")
                        if e["tick"] >= treatment_tick
                        and e["kind"] in ["intervention", "allocation", "allocation_proposal"]
                    ],
                ),
            )

    family = SimpleNamespace(
        budget_parent=str(trial.PARENT),
        approved_family_token_cap=50000000 - 26958,
        aggregate_token_cap=trial.CAP,
        revision="v23_same_sample_T3_resume",
    )
    try:
        with family_budget(ROOT, family):
            result = run_scenario(
                cfg.scenario.id,
                FOLDER,
                backend=cfg.backend,
                resume=True,
                allow_repeated=True,
                resolved_config=cfg,
                max_total_tokens=pr["actual_per_arm_token_cap"],
                workers=4,
                flex=True,
                flex_fallback=False,
                retrieval_cache=False,
                record_tape=False,
                stop=stop,
                rate_gate=gate,
                configure_backend=backend,
                configure_loop=level_setup(
                    "T3", treatment_tick, FOLDER, load(ROOT / "COMMON_SOLUTION.json")["solution"]
                ),
                on_tick=observe,
            )
        records["T3"] = dict(
            status=result.get("run_status", "unknown"),
            seconds=previous["runs"]["T3"].get("seconds", 0) + time.monotonic() - start,
            recovery="Input ceiling raised without prompt removal; same sample resumed",
            resume_seconds=time.monotonic() - start,
        )
    except Exception as exc:
        records["T3"] = dict(status="failed", error_type=type(exc).__name__, error=str(exc)[:600])
        atomic(FOLDER / "RESUME_FAILURE.json", records["T3"])
    finally:
        stop.set()
        for cache in caches:
            cache.close()
        held = {}
        for path in ROOT.rglob("budget_reservations.json"):
            if path.parent == ROOT:
                continue
            held.update(
                {
                    str(path.relative_to(ROOT)) + ":" + k: v
                    for k, v in load(path, {}).get("in_flight", {}).items()
                }
            )
        atomic(
            ROOT / "budget_reservations.json", dict(in_flight=held, aggregate_token_cap=trial.CAP)
        )
        atomic(ROOT / "budget_uncertainty.json", dict(reserved_tokens=sum(held.values())))
        trial.collect(ROOT, pr, records)
        report = load(ROOT / "RESULTS.json")
        report["complete"] = True
        report["recovery"] = p
        atomic(ROOT / "RESULTS.json", report)
        atomic(
            ROOT / "STATUS.json",
            dict(
                status="finished",
                runs=records,
                all_arms_completed=all(records[a]["status"] == "completed" for a in records),
                usage=trial.usage_in(ROOT),
                finished_kst=datetime.now(KST).isoformat(),
                recovery=p,
            ),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    if args.launch:
        proof()
        if (ROOT / "RESUME_LAUNCH.json").exists():
            raise ValueError("Do not auto-launch recovery twice")
        if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
            raise PermissionError("Paid guard required")
        command = [
            *KEEP_AWAKE,
            str(REPO / ".venv/bin/python"),
            "-u",
            str(Path(__file__).absolute()),
            "--worker",
        ]
        with (ROOT / "resume_worker.log").open("ab", buffering=0) as stream:
            child = subprocess.Popen(
                command,
                cwd=REPO,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
        atomic(
            ROOT / "RESUME_LAUNCH.json",
            dict(pid=child.pid, started_kst=datetime.now(KST).isoformat(), command=command),
        )
        print(json.dumps(dict(pid=child.pid)))
    elif args.worker:
        run()
    else:
        print(json.dumps(proof(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
