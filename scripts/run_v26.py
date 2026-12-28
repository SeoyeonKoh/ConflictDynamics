# ruff: noqa: E501
"""v26 batches: C0/T1/T2/T3 x replicates from the C0 tick-64 checkpoint, detached and bounded.

Limits: 100M tokens for the whole project and $10 for this experiment. Flex first; after an hour
without Flex capacity standard processing, back to Flex as soon as it answers. The source runs are
only read, from runs/ of this repository or of the copy named by CONFLICT_MAIN. They are not
published, so the experiment cannot be rerun from a public clone.
"""

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MAIN = Path(os.environ.get("CONFLICT_MAIN", REPO))
KEEP_AWAKE = ["/usr/bin/caffeinate", "-i"] if shutil.which("caffeinate") else []  # macOS only
sys.path.insert(0, str(REPO / "src"))

from conflict_sim import intervention_v26 as v26  # noqa: E402
from conflict_sim import llm as llm_module  # noqa: E402
from conflict_sim.experiment import run_scenario  # noqa: E402
from conflict_sim.intervention_trial import (  # noqa: E402
    SharedBudget,
    atomic,
    clone_start,
    digest,
    load,
)
from conflict_sim.models import Config  # noqa: E402
from conflict_sim.nightly import KST  # noqa: E402
from conflict_sim.usage_audit import current_context  # noqa: E402

C0_RUN = MAIN / "runs/autonomous-interventions-20261227/branches/C0"
CONFIG = MAIN / "runs/actionable-interventions-v24-final-20261227/resolved_config.json"
TOTAL_TOKENS, TOTAL_USD = 100_000_000, 10.0
FLEX_PATIENCE, FLEX_PROBE = 3600.0, 600.0
DISK_FLOOR = 1_500_000_000
END = 95
# USD per million tokens on Flex; standard costs twice as much. List prices of 2026-10-05, with
# uncached input at the cache-write rate. An upper estimate from tokens, not an invoice.
RATE = dict(input=0.0625, cached=0.005, output=0.25, embedding=0.02)


def rows(path):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
            if line.endswith("\n") and line.strip():
                yield json.loads(line)


def usage(root):
    out = Counter()
    for path in root.rglob("llm_audit.jsonl"):
        for r in rows(path):
            if r.get("event") == "completion":
                i, c, o = (
                    r.get(k) or 0 for k in ("input_tokens", "cached_tokens", "output_tokens")
                )
                factor = 1 if r.get("service_tier") == "flex" else 2
                out.update(
                    calls=1, input=i, cached=c, output=o, tokens=i + o, standard_calls=factor - 1
                )
                out["micro_usd"] += factor * (
                    (i - c) * RATE["input"] + c * RATE["cached"] + o * RATE["output"]
                )
            elif r.get("event") == "embedding":
                n = r.get("total_tokens") or r.get("input_tokens") or 0
                out.update(embedding=n, tokens=n)
                out["micro_usd"] += n * RATE["embedding"]
    return dict(out) | dict(usd=round(out["micro_usd"] / 1e6, 4))


def family_prior():
    """Everything the project spent before this work, from the main copy's own audits."""
    parent = MAIN / "runs/factorial-night-20261224"
    roots = {parent} | {
        p.parent
        for p in (MAIN / "runs").glob("*/plan.json")
        if load(p, {}).get("budget_parent") == str(parent)
    }
    return sum(usage(r).get("tokens", 0) for r in roots if "v25-approved" not in r.name)


class TierGate:
    """Flex first. A shortage begins at a refusal and ends only after 20 Flex answers in a row, so
    an occasional answer does not restart the clock. Once a shortage has lasted an hour, a refusal
    sends requests to standard processing for ten minutes; then Flex is tried again and kept for
    as long as it answers. The shortage clock is shared by successive batches."""

    def __init__(self, path, shared=None):
        self.path, self.shared, self.lock = path, shared, threading.Lock()
        self.streak, self.closed_until, self.counts = 0, 0.0, Counter()
        old = load(shared, {}) if shared else {}
        recent = time.time() - (old.get("last_refusal") or 0) < 1800
        self.since = old.get("since") if recent else None

    def choose(self):
        now = time.time()
        with self.lock:
            if self.since is None or now - self.since < FLEX_PATIENCE or now >= self.closed_until:
                return "flex"
            return "default"

    def answered(self, tier):
        with self.lock:
            self.counts[tier] += 1
            if tier == "flex":
                self.streak += 1
                if self.streak >= 20 and self.since is not None:
                    self.since = None
                    self.save(None)

    def refused(self):
        with self.lock:
            now = time.time()
            self.counts["flex_refused"] += 1
            self.streak = 0
            if self.since is None:
                self.since = now
            waited = now - self.since
            if waited >= FLEX_PATIENCE:
                self.closed_until = now + FLEX_PROBE
            self.save(now)
            return waited

    def save(self, now):
        data = dict(since=self.since, last_refusal=now)
        atomic(
            self.path,
            data
            | dict(
                counts=self.counts,
                standard_allowed=bool(self.since and time.time() - self.since >= FLEX_PATIENCE),
            ),
        )
        if self.shared:
            atomic(self.shared, data)


def use_tier_gate(raw, gate):
    """Replace only the transport's waiting policy; prompts, model and sampling are untouched."""
    from openai import RateLimitError

    def waiting(request, options=None):
        refusals = limited = 0
        chat = options is not None and "service_tier" in options
        while True:
            if raw.stop is not None and raw.stop.is_set():
                raise llm_module.CallStopped()
            tier = "default"
            if chat:
                tier = gate.choose()
                options["service_tier"] = tier
                options["timeout"] = llm_module.FLEX_TIMEOUT if tier == "flex" else 120.0
            try:
                llm_module.log_call("transport_attempt", call_count=1)
                with raw.rate_gate.slot(raw.stop):
                    response = request()
                if chat:
                    gate.answered(tier)
                return response
            except RateLimitError as exc:
                if getattr(exc, "code", None) == "insufficient_quota":
                    raise
                if tier == "flex" and llm_module._flex_capacity(exc):
                    refusals += 1
                    if gate.refused() < FLEX_PATIENCE:
                        raw._pause(llm_module._backoff(min(refusals - 1, 6)))
                    continue
                limited += 1
                if limited >= llm_module.RATE_LIMIT_WAITS:
                    raise
                headers = getattr(exc.response, "headers", {}) or {}
                raw._pause(llm_module._retry_after(headers) or llm_module._backoff(limited))

    raw._waiting_out_rate_limits = waiting


class DemoAnswers:
    """Free structural test only: rule-based replies, never a research observation."""

    def __init__(self, demo, salt):
        self.demo, self.salt = demo, salt

    def __getattr__(self, key):
        return getattr(self.demo, key)

    def pick(self, text, n):
        return int(hashlib.sha256(f"{self.salt}{text}".encode()).hexdigest(), 16) % n

    def complete(self, **kw):
        schema = kw.get("schema")
        name = getattr(schema, "__name__", "")
        if name == "Position":
            return json.dumps(
                dict(preferred_option=list(v26.OPTIONS)[self.pick(kw["prompt"], 3)], reason="demo")
            )
        if name == "Probe":
            return json.dumps(
                {
                    k: 1 + self.pick(kw["prompt"] + k, 7)
                    for k in v26.Probe.model_fields
                    if k != "note"
                }
                | dict(note="demo")
            )
        if name == "GroundedAppraisals":
            data = json.loads(kw["prompt"])
            said = {u["speaker"]: u["id"] for u in data["conversation"]}
            return json.dumps(
                dict(
                    appraisals=[
                        dict(
                            person=p,
                            valence=(self.pick(kw["prompt"] + p, 21) - 10) / 20,
                            arousal=0.2,
                            reason="demo",
                            evidence_ids=[said[p]],
                            task_evidence=[],
                            new_effect_type="none",
                            previously_credited_memory_id=None,
                        )
                        for p in data["appraise"]
                    ]
                )
            )
        return self.demo.complete(**kw)

    def embed(self, texts):
        out = []
        for t in texts:
            seed = hashlib.sha256(t.encode()).digest()
            out.append([(seed[i % 32] - 127.5) / 128 for i in range(1536)])
        return out


class Recorder:
    """Raw material: every request and reply of a run, outside the simulated agents."""

    def __init__(self, backend, folder):
        self.backend, self.path, self.systems = (
            backend,
            folder / "requests.jsonl",
            folder / "systems.jsonl",
        )
        self.lock, self.seen = threading.Lock(), set()

    def __getattr__(self, key):
        return getattr(self.backend, key)

    def complete(self, **kw):
        context = {
            k: current_context().get(k) for k in ("agent", "tick", "call_type", "session_id")
        }
        reply = self.backend.complete(**kw)
        key = hashlib.sha256(kw["system"].encode()).hexdigest()[:16]
        with self.lock:
            if key not in self.seen:
                self.seen.add(key)
                with self.systems.open("a") as stream:
                    stream.write(
                        json.dumps(dict(sha=key, system=kw["system"]), ensure_ascii=False) + "\n"
                    )
            with self.path.open("a") as stream:
                stream.write(
                    json.dumps(
                        context | dict(system_sha=key, prompt=kw["prompt"], response=reply),
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        return reply

    def embed(self, texts):
        return self.backend.embed(texts)


def make_source(root, cfg):
    """The committed end-of-day-2 state of the untreated run, copied out of the main research copy."""
    folder = root / "source"
    folder.mkdir()
    state = load(C0_RUN / "checkpoints/day-1.json")
    if state["tick"] != v26.START:
        raise ValueError("Expected the tick-64 day boundary")
    atomic(folder / "selected_checkpoint.json", dict(scenario=cfg.scenario.id, state=state))
    for name in ("memory.sqlite", "events.jsonl", "frames.jsonl", "inspect.jsonl"):
        shutil.copy2(C0_RUN / name, folder / name)
    return folder, digest(state)


def snapshot(loop):
    return dict(
        tick_exclusive=loop.tick_now + 1,
        agents={a.name: a.state.snapshot() for a in loop.agents},
        tasks={t.id: t.snapshot() for t in loop.env.org.tasks.values()},
    )


def worker(root):
    plan = load(root / "plan.json")
    demo = plan["demo"]
    cfg = Config.model_validate(load(root / "config.json"))
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    gate = TierGate(root / "TIER.json", None if demo else root.parent / "FLEX_SHORTAGE.json")
    rate = llm_module.SharedRateGate(plan["in_flight"])
    budget = SharedBudget(root, plan["token_cap"], plan["token_cap"])
    status, lock = {}, threading.Lock()

    def write(final=False):
        with lock:
            atomic(
                root / "STATUS.json",
                dict(
                    finished=final,
                    pid=os.getpid(),
                    updated=datetime.now(KST).isoformat(),
                    runs=status,
                    usage=usage(root),
                    tiers=dict(gate.counts),
                    stopped=stop.is_set(),
                ),
            )

    def heartbeat():
        while not stop.wait(20):
            write()
            spent = usage(root)
            if spent["usd"] >= plan["usd_cap"] or shutil.disk_usage(root).free < DISK_FLOOR:
                atomic(
                    root / "STOP_REASON.json",
                    dict(usd=spent["usd"], free=shutil.disk_usage(root).free),
                )
                stop.set()

    threading.Thread(target=heartbeat, daemon=True).start()

    ready = {}  # replicate -> its shared pre-meeting state

    def attempt_run(name, folder, source, run_cfg, rep, arm):
        """One technical attempt. arm None is the shared stretch before the meeting."""
        began = time.monotonic()
        clone_start(source, folder, run_cfg, plan["seed"] + rep)

        def backend(raw, c, d):
            if demo:
                return Recorder(DemoAnswers(raw, plan["seed"] + rep), folder)
            use_tier_gate(raw, gate)
            return Recorder(budget.wrap(raw, c, d), folder)

        def on_tick(loop, events, retrievals):
            with (folder / "state_window.jsonl").open("a") as stream:
                stream.write(json.dumps(snapshot(loop), ensure_ascii=False) + "\n")
            status[name]["tick"] = loop.tick_now + 1
            if arm is None and loop.tick_now + 1 == v26.MEET:
                atomic(folder / "BOUNDARY.json", loop.checkpoint(include_live=True))
                atomic(folder / "PROBE_PRE.json", v26.probe(loop, v26.MEET))

        def setup(loop):
            with (folder / "state_window.jsonl").open("w") as stream:
                stream.write(
                    json.dumps(
                        snapshot(loop) | dict(tick_exclusive=loop.tick_now), ensure_ascii=False
                    )
                    + "\n"
                )
            if arm:
                v26.install(loop, arm, folder, probes=not plan.get("no_probes"))
                if (source / "PROBE_PRE.json").exists():
                    shutil.copy2(source / "PROBE_PRE.json", folder / "PROBE_PRE.json")

        try:
            result = run_scenario(
                run_cfg.scenario.id,
                folder,
                backend=run_cfg.backend,
                resume=True,
                allow_repeated=True,
                resolved_config=run_cfg,
                max_total_tokens=plan["run_cap"],
                workers=run_cfg.workers,
                flex=not demo,
                flex_fallback=False,
                record_tape=False,
                stop=stop,
                rate_gate=rate,
                configure_backend=backend,
                on_tick=on_tick,
                configure_loop=setup,
            )
            state, reason = result.get("run_status", "completed"), result.get("reason")
        except Exception as exc:  # a technical failure of this run only
            state, reason = "failed", f"{type(exc).__name__}: {str(exc)[:400]}"
        status[name].update(
            state=state, reason=reason, seconds=round(time.monotonic() - began), usage=usage(folder)
        )
        print(json.dumps({name: status[name]}, ensure_ascii=False), flush=True)
        write()
        if state != "completed":
            # Kept and reported: only a technical failure is repeated, whatever the outcome looked like.
            atomic(folder / "TECHNICAL_FAILURE.json", dict(state=state, reason=reason))
        return state, str(reason).lower()

    def tries(name, parent, source, run_cfg, rep, arm):
        for attempt in range(1, 4):
            if stop.is_set():
                return None
            folder = root / parent / (name if attempt == 1 else f"{name}-retry{attempt}")
            status[name] = dict(state="running", attempt=attempt, folder=folder.name)
            state, reason = attempt_run(name, folder, source, run_cfg, rep, arm)
            if state == "completed":
                return folder
            if "budget" in reason or "ceiling" in reason:
                return None

    def shared(rep):
        """Ticks 64-67 once per replicate; all four arms then start from the same moment."""
        if plan.get("prefix_from"):
            ready[rep] = Path(plan["prefix_from"]) / f"pre-r{rep:02d}"
            if load(ready[rep] / "selected_checkpoint.json")["state"]["tick"] != v26.MEET:
                raise ValueError("Saved stretch does not end at the meeting")
            return
        run_cfg = Config.model_validate(cfg.model_dump() | dict(end_tick_exclusive=v26.MEET))
        folder = tries(f"pre-r{rep:02d}", "prefix", root / "source", run_cfg, rep, None)
        if folder:
            state = load(folder / "BOUNDARY.json")
            if state["tick"] != v26.MEET:
                raise ValueError("Shared stretch did not stop at the meeting")
            atomic(folder / "selected_checkpoint.json", dict(scenario=cfg.scenario.id, state=state))
        ready[rep] = folder

    # Whole blocks (one run of every arm) start together, so an early stop leaves a balanced set.
    reps = range(plan["first_rep"], plan["first_rep"] + plan["reps"])
    with ThreadPoolExecutor(plan["parallel"]) as pool, ThreadPoolExecutor(2) as first:
        prefixes = {rep: first.submit(shared, rep) for rep in reps}

        def job(arm, rep):
            prefixes[rep].result()
            if ready.get(rep):
                tries(f"{arm}-r{rep:02d}", "runs", ready[rep], cfg, rep, arm)

        jobs = [pool.submit(job, arm, rep) for rep in reps for arm in plan["arms"]]
        for j in jobs:
            j.result()
    stop.set()
    write(final=True)
    print("BATCH FINISHED", flush=True)


def prepare(args):
    root = args.output.resolve()
    if root.exists():
        raise FileExistsError("Never overwrite a batch")
    data = load(CONFIG) | dict(end_tick_exclusive=args.end)
    if args.demo:
        data |= dict(backend="demo")
    cfg = Config.model_validate(data)
    mine = [
        usage(p)
        for p in (REPO / "runs").glob("v26-*")
        if p != root and not load(p / "plan.json", {}).get("demo")
    ]
    mine.append(usage(REPO / "runs/v25-continued"))  # the copy holds all of v25, old and new
    prior = family_prior()
    spent = sum(u.get("tokens", 0) for u in mine)
    left = TOTAL_TOKENS - prior - spent
    usd_left = TOTAL_USD - sum(u["usd"] for u in mine)
    if not args.demo and (args.token_cap > left or usd_left <= 0):
        raise ValueError(f"Over the approved cap: {left:,} tokens and ${usd_left:.2f} left")
    root.mkdir(parents=True)
    _, state = make_source(root, cfg)
    atomic(root / "config.json", cfg.model_dump())
    code = {
        str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [*(REPO / "src").rglob("*.py"), Path(__file__).resolve()]
    }
    atomic(
        root / "plan.json",
        dict(
            demo=args.demo,
            no_probes=args.no_probes,
            label=args.label,
            arms=args.arms.split(","),
            reps=args.reps,
            first_rep=args.first_rep,
            seed=args.seed,
            parallel=args.parallel,
            in_flight=args.in_flight,
            token_cap=args.token_cap,
            run_cap=3_000_000,
            usd_cap=min(usd_left, TOTAL_USD),
            prior_tokens=prior,
            prior_v26_tokens=spent,
            source_state=state,
            window=[v26.START, args.end],
            prefix_from=args.prefix_from and str(args.prefix_from.resolve()),
            stimuli={a: v26.stimuli(a) for a in args.arms.split(",")},
            code=code,
            created=datetime.now(KST).isoformat(),
        ),
    )
    return root


def launch(root):
    env = os.environ | dict(PYTHONPATH=str(REPO / "src"), ALLOW_PAID_API_EXPERIMENTS="1")
    with (root / "worker.log").open("ab", buffering=0) as log:
        child = subprocess.Popen(
            [
                *KEEP_AWAKE,
                sys.executable,
                "-u",
                str(Path(__file__).resolve()),
                "--worker",
                "--output",
                str(root),
            ],
            cwd=REPO,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    atomic(root / "LAUNCH.json", dict(pid=child.pid, at=datetime.now(KST).isoformat()))
    print("launched", child.pid, root)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--worker", action="store_true")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--end", type=int, default=END)
    p.add_argument("--no-probes", action="store_true", help="free interference test only")
    p.add_argument("--label", default="")
    p.add_argument(
        "--prefix-from", type=Path, help="reuse the saved tick-68 states of an earlier batch"
    )
    p.add_argument("--arms", default="C0,T1,T2,T3")
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--first-rep", type=int, default=1)
    p.add_argument("--seed", type=int, default=2600)
    p.add_argument("--parallel", type=int, default=4)
    p.add_argument("--in-flight", type=int, default=16)
    p.add_argument("--token-cap", type=int, default=6_000_000)
    a = p.parse_args()
    if a.worker:
        worker(a.output.resolve())
    else:
        launch(prepare(a))
