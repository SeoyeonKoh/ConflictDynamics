# ruff: noqa: E501
"""Approved v25 only: frozen three-arm batch, detached, bounded, and self-reporting."""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import run_autonomous_interventions as base
from resume_actionable_interventions import SameTickReplay
from run_actionable_interventions import endpoint
from run_executable_allocation_window import RecordingGuard
from validate_intervention_redesign import SOURCE, STUDY, catalog, fingerprint

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_redesign import (
    PARTICIPANTS,
    TASK,
    install,
    install_flex_wire_guard,
    validate_recovery_bundle,
)
from conflict_sim.intervention_trial import (
    SharedBudget,
    atomic,
    backup_memory,
    clone_start,
    digest,
    load,
    save_boundary,
)
from conflict_sim.llm import LLMError, SharedRateGate
from conflict_sim.models import Config
from conflict_sim.nightly import KST, family_budget

REPO = base.REPO
ARMS = ("T1", "T2", "T3")
CAP = 4000000
FAMILY_CAP = 55000000
LIMITS = dict(completion=450, embedding=180, http=1000)
WALL = 180 * 60
APPROVAL = dict(
    family_token_cap=FAMILY_CAP,
    trial_token_cap=CAP,
    usd_cap=1.0,
    wall_seconds=WALL,
    call_limits=LIMITS,
    completion_flex_only=True,
    fallback=False,
    standard_embeddings_allowed=True,
    arms=list(ARMS),
    replicates=1,
    ticks=16,
    baseline_rerun=False,
    source="Explicit user approval after v25 preflight; no inferred budget increase",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_files():
    return [
        *(REPO / "src/conflict_sim").rglob("*.py"),
        *(REPO / "scripts").glob("*.py"),
        REPO / "conf/research/v25_intervention_only.yaml",
    ]


def costs(usage):
    low = (
        (usage["input"] - usage["cached"]) * 0.05
        + usage["cached"] * 0.005
        + usage["output"] * 0.25
        + usage["embedding"] * 0.02
    ) / 1e6
    high = (usage["input"] * 0.125 + usage["output"] * 0.25 + usage["embedding"] * 0.02) / 1e6
    return dict(
        usd_estimate=low,
        usd_conservative_cache_write_estimate=high,
        invoice_verified=False,
        token_ceiling_implied_max_usd=CAP * 0.25 / 1e6,
    )


def family_now():
    old = base.family_usage()
    return old | dict(
        approved_cap=FAMILY_CAP, remaining=FAMILY_CAP - old["actual"] - old["reserve"]
    )


def prepare(root):
    if root.exists():
        raise FileExistsError("Never overwrite a trial")
    cfg = Config.model_validate(load(STUDY / "resolved_config.json"))
    if (
        not cfg.flex
        or cfg.flex_fallback
        or cfg.model_decide != "gpt-6-luna"
        or cfg.model_embed != "text-embedding-3-small"
    ):
        raise ValueError("Unexpected frozen model/policy")
    if cfg.remaining_work_replan or cfg.end_tick_exclusive != 76:
        raise ValueError("Frozen baseline/horizon changed")
    prior = family_now()
    if prior["remaining"] < CAP:
        raise ValueError("Insufficient approved family headroom")
    state = load(SOURCE / "FINAL.json")
    protocol = load(REPO / "runs/intervention-redesign-v25-preflight/PROTOCOL.json")
    if digest(state) != protocol["source_checkpoint_sha256"]:
        raise ValueError("Frozen checkpoint differs")
    options = catalog(cfg, state)
    if options != protocol["candidates"]:
        raise ValueError("Candidate dossier differs from preflight")
    root.mkdir(parents=True)
    atomic(root / "APPROVAL.json", APPROVAL)
    atomic(
        root / "plan.json",
        dict(
            budget_parent=str(base.PARENT),
            approved_family_token_cap=FAMILY_CAP,
            aggregate_token_cap=CAP,
            revision="v25",
        ),
    )
    atomic(root / "BUDGET_BEFORE.json", prior)
    atomic(
        root / "protocol.json",
        protocol
        | dict(
            approval=APPROVAL,
            paid_execution=True,
            new_api_arms=list(ARMS),
            historical_C0_only=True,
            source_fingerprints=fingerprint(),
        ),
    )
    atomic(root / "resolved_config.json", load(STUDY / "resolved_config.json"))
    atomic(
        root / "implementation_hashes.json",
        {str(p.relative_to(REPO)): sha(p) for p in code_files()},
    )
    cache_source = STUDY / "shared_exact_embeddings.sqlite"
    backup_memory(cache_source, root / "shared_exact_embeddings.sqlite")
    for arm in ARMS:
        folder = root / "branches" / arm
        cloned = clone_start(SOURCE, folder, cfg, None)
        if cloned != digest(state):
            raise ValueError("Cloned initial state differs")
        manifest = load(folder / "manifest.json")
        # Preserve the established exact retrieval cache, in addition to the shared cache.
        manifest["retrieval_cache"]["enabled"] = True
        atomic(folder / "manifest.json", manifest)
    atomic(
        root / "STATUS.json", dict(status="prepared", runs={a: dict(status="queued") for a in ARMS})
    )
    gate(root)


def gate(root):
    if load(root / "APPROVAL.json") != APPROVAL:
        raise ValueError("Approval scope mismatch")
    for path, expected in load(root / "implementation_hashes.json").items():
        if sha(REPO / path) != expected:
            raise ValueError(f"Code changed since gate: {path}")
    protocol = load(root / "protocol.json")
    if protocol["source_fingerprints"] != fingerprint():
        raise ValueError("Frozen baseline/environment/source changed")
    cfg = load(root / "resolved_config.json")
    if cfg != load(STUDY / "resolved_config.json"):
        raise ValueError("Baseline config must remain exactly the same")
    hashes = []
    for arm in ARMS:
        folder = root / "branches" / arm
        cp = load(folder / "checkpoints/day-999999.json")
        if cp["tick"] != 60:
            raise ValueError("Initial launch gate must begin at tick60")
        hashes.append(digest(cp))
        if (
            Config.model_validate(load(folder / "resolved_config.json")).model_dump()
            != Config.model_validate(cfg).model_dump()
        ):
            raise ValueError("Condition config differs")
    if len(set(hashes)) != 1 or hashes[0] != protocol["source_checkpoint_sha256"]:
        raise ValueError("Condition checkpoints differ")
    if (root / "branches/C0").exists():
        raise ValueError("Baseline replay prohibited")
    atomic(
        root / "LAUNCH_GATE.json",
        dict(
            passed=True,
            api_calls=0,
            identical_condition_checkpoint=hashes[0],
            frozen_inputs_unchanged=True,
            config_unchanged=True,
            no_C0=True,
            modules_connected=[
                "Contract/install",
                "SharedBudget",
                "install_flex_wire_guard",
                "same-tick-boundary-recovery",
                "automatic_collect",
            ],
            offline_tests="See FREE_LAUNCH_TESTS.json before launch",
        ),
    )


class AuditedStop(threading.Event):
    def __init__(self, root):
        super().__init__()
        self.root = root
        self.reason_lock = threading.Lock()

    def trigger(self, reason, **details):
        with self.reason_lock:
            if not self.is_set():
                atomic(
                    self.root / "STOP_REASON.json",
                    dict(
                        reason=reason,
                        details=details,
                        unix=time.time(),
                        free_bytes=shutil.disk_usage(self.root).free,
                    ),
                )
        super().set()

    def set(self):
        import inspect

        caller = inspect.currentframe().f_back
        self.trigger(
            "stop_requested", caller_function=caller.f_code.co_name, caller_line=caller.f_lineno
        )


class WireFence:
    def __init__(self, root, stop, deadline):
        self.root, self.stop, self.deadline = root, stop, deadline
        self.lock = threading.RLock()
        self.counts = Counter(load(root / "CALL_COUNTS.json", {}).get("counts", {}))

    def count(self, kind):
        with self.lock:
            if self.stop.is_set() or time.monotonic() >= self.deadline:
                self.stop.set()
                raise LLMError("Approved batch wall/stop limit reached before dispatch")
            if self.counts[kind] >= LIMITS[kind]:
                self.stop.set()
                raise LLMError(f"Approved {kind} cap reached before dispatch")
            self.counts[kind] += 1
            atomic(self.root / "CALL_COUNTS.json", dict(counts=self.counts, limits=LIMITS))

    def wire(self, raw):
        # Disable hidden SDK retries for embeddings too; every HTTP is counted below.
        raw.client = raw.client.with_options(max_retries=0)
        request_guard, response_guard = install_flex_wire_guard(raw, allow_standard_embeddings=True)
        hooks = raw.client._client.event_hooks
        hooks["request"].remove(request_guard)
        hooks["response"].remove(response_guard)

        def scope_request(req):
            try:
                request_guard(req)
            except Exception:
                self.stop.set()
                raise

        def scope_response(resp):
            try:
                response_guard(resp)
            except Exception:
                self.stop.set()
                raise

        hooks["request"].append(scope_request)
        hooks["response"].append(scope_response)
        raw.client._client.event_hooks["request"].insert(0, lambda req: self.count("http"))

        def response(resp):
            if resp.status_code < 400:
                resp.read()
                data = resp.json()
                if not data.get("usage"):
                    self.stop.set()
                    raise RuntimeError("Missing usage: stop and retain uncertainty reservation")

        raw.client._client.event_hooks["response"].append(response)

    def wrap(self, backend):
        fence = self

        class Logical:
            def __getattr__(self, key):
                return getattr(backend, key)

            def complete(self, **kwargs):
                fence.count("completion")
                return backend.complete(**kwargs)

            def embed(self, texts):
                fence.count("embedding")
                return backend.embed(texts)

        return Logical()


def restore_generation(folder):
    selected = load(folder / "RECOVERY.json")
    if not selected:
        return 60
    generation = Path(selected["generation"])
    state = validate_recovery_bundle(generation)
    if not generation.is_relative_to(folder / "recovery"):
        raise ValueError("Recovery outside own branch")
    # Archive partial provenance, never replace original prompts/responses or token audits.
    archive = folder / "recovery_archive" / str(time.time_ns())
    archive.mkdir(parents=True)
    for name in (
        "intervention_contract.json",
        "memory.sqlite",
        "paused.json",
        "state_window.jsonl",
        "v25_state_window.jsonl",
    ):
        if (folder / name).exists():
            shutil.copy2(folder / name, archive / name)
    for old in (folder / "checkpoints").glob("day-*.json"):
        shutil.move(str(old), archive / old.name)
    atomic(folder / "checkpoints/day-999999.json", state)
    backup_memory(generation / "memory.sqlite", folder / "memory.sqlite")
    shutil.copy2(generation / "intervention_contract.json", folder / "intervention_contract.json")
    for name in ("state_window.jsonl", "v25_state_window.jsonl"):
        path = folder / name
        if path.exists():
            kept = [r for r in base.safe_rows(path) if r["tick_exclusive"] <= state["tick"]]
            path.write_text("".join(json.dumps(r) + "\n" for r in kept))
    atomic(
        folder / "paused.json",
        dict(status="paused", tick=state["tick"], reason="Matched v25 generation restore"),
    )

    return state["tick"]


def retain_recovery_memory(folder):
    """Keep two complete generations; older engine/ledger/hash evidence remains."""
    generations = sorted(
        (folder / "recovery").glob("next-*"),
        key=lambda p: int(p.name.split("-")[1]) if p.name.split("-")[1].isdigit() else -1,
    )
    complete = [
        p for p in generations if (p / "manifest.json").exists() and (p / "memory.sqlite").exists()
    ]
    for old in complete[:-2]:
        (old / "memory.sqlite").unlink()
        atomic(
            old / "RETENTION.json",
            dict(
                restorable=False,
                memory_retired=True,
                reason="Two newer verified complete generations retained; engine/ledger evidence preserved",
            ),
        )


def metrics(initial, final, cfg):
    result = endpoint(initial, final, cfg, TASK)
    pairs = {(a, b) for a in PARTICIPANTS for b in PARTICIPANTS if a != b}

    def rel(state, a, b):
        return state[a].get("relations", {}).get(b, {}).get("relation", 0)

    old = {p: s["state"] for p, s in initial["agents"].items()}
    result["directed_relations_all_affected"] = {
        f"{a}->{b}": rel(final["agents"], a, b) - rel(old, a, b) for a, b in sorted(pairs)
    }
    result["affected_stress"] = {
        p: final["agents"][p]["stress"] - old[p]["stress"] for p in PARTICIPANTS
    }
    return result


def collect(root, records, finished=False):
    reports = []
    for arm in ARMS:
        folder = root / "branches" / arm
        usage = base.usage_in(folder)
        ledger = load(folder / "intervention_contract.json", {})
        reports.append(
            dict(
                arm=arm,
                status=records.get(arm, {}),
                usage=usage,
                costs=costs(usage),
                primary=load(folder / "PRIMARY.json"),
                secondary=load(folder / "SECONDARY.json"),
                contract=ledger,
                progress=load(folder / "progress.json"),
            )
        )
    usage = base.usage_in(root)
    atomic(
        root / "RESULTS.json",
        dict(
            approval=APPROVAL,
            finished=finished,
            runs=reports,
            usage=usage,
            costs=costs(usage),
            historical_C0_only=True,
            all_completed=all(r["status"].get("status") == "completed" for r in reports),
        ),
    )
    atomic(
        root / "STATUS.json",
        dict(
            status="finished" if finished else "running",
            pid=os.getpid(),
            runs=records,
            usage=usage,
            costs=costs(usage),
            updated_kst=datetime.now(KST).isoformat(),
        ),
    )
    if finished:
        analyze(root)


def analyze(root):
    result = load(root / "RESULTS.json")
    lines = [
        "# v25 개입 비교 — 실제 결과",
        "",
        "동일60틱/세 조건 각1회/60~75 관찰. C0 미실행. 단일 상태의 탐색이며 통계적 우열·인간 심리 타당성은 주장하지 않는다.",
        "",
        "|조건|상태|관찰 끝|담당/기한|완료틱|실제 작업자별 투입|토큰|추정 USD|",
        "|---|---|---:|---|---|---|---:|---:|",
    ]
    evidence = {}
    for row in result["runs"]:
        arm = row["arm"]
        final = row["secondary"] or row["primary"] or {}
        target = final.get("target_task", {})
        lines.append(
            f"|{arm}|{row['status'].get('status')}|{final.get('tick_exclusive', 'NA')}|{target.get('owner_after', 'NA')}/{target.get('due_after', 'NA')}|{target.get('done_tick', 'NA')}|{json.dumps(target.get('actual_worker_ticks', {}))}|{row['usage']['total']:,}|{row['costs']['usd_estimate']:.4f}|"
        )
        folder = root / "branches" / arm
        ledger = row["contract"].get("history", [])
        requests = list(base.safe_rows(folder / "requests.jsonl"))
        audit = list(base.safe_rows(folder / "llm_audit.jsonl"))
        snap = load(folder / "RECOVERY.json", {})
        cp = load(Path(snap["generation"]) / "checkpoint.json", {}) if snap else {}
        utterances = [
            u
            for thread in cp.get("threads", {}).values()
            for u in thread
            if u.get("timestamp", -1) >= 60 and u.get("source_kind") == "generated_speech"
        ]
        sampled = utterances[:2] + utterances[-2:] if len(utterances) > 4 else utterances
        evidence[arm] = dict(
            decisions=[r for r in ledger if r.get("kind") == "decision"],
            allocation_deviations=[r for r in ledger if r.get("kind") == "unregistered_change"],
            appraisal_calls_by_actor=dict(
                Counter(
                    r.get("agent", "unknown")
                    for r in audit
                    if r.get("event") == "completion" and r.get("call_type") == "appraise"
                )
            ),
            record_delivery_requests=sum(
                "Received formal intervention record" in q.get("prompt", "") for q in requests
            ),
            complete_requests=len([q for q in requests if q.get("response")]),
            actual_dialogue_first_and_last_sample=sampled,
            final_metrics=final,
            cost=row["costs"],
            scope="Deterministic factual extraction; no paid judge or forced emotion",
        )
    lines += [
        "",
        f"전체 확인 토큰 {result['usage']['total']:,}; 추정 비용 ${result['costs']['usd_estimate']:.4f} (청구서 확인 아님).",
        "",
        "## 작동 기전 및 부작용",
        "",
    ]
    for arm, ev in evidence.items():
        lines.append(f"### {arm}")
        lines.append(
            dict(
                T1="당사자 합의로만 업무 변경; 합의 실패와 현행 유지 합의를 구분한다.",
                T2="공통 권고를 거절·수정할 수 있으며 합의한 내용만 반영한다.",
                T3="동일 공통안을 권한 검사 후 집행하고 반대와 후속 철회를 기록한다.",
            )[arm]
        )
        for dec in ev["decisions"]:
            lines.append(
                f"- {dec['tick']}틱: 합의={dec.get('agreed')}; 실제 {dec['before']['owner']}/{dec['before']['due']} → {dec['after']['owner']}/{dec['after']['due']}; 거부={json.dumps(dec['implemented'].get('rejected', []), ensure_ascii=False)}"
            )
        lines.append(
            f"- 결정 이후 배분 이탈/복귀 기록 {len(ev['allocation_deviations'])}건. 실제 상태 변경과 실제 수행은 위 표에서 분리했다."
        )
        lines.append(
            f"- 스트레스 변화 {json.dumps(ev['final_metrics'].get('affected_stress', {}), ensure_ascii=False)}. 수직·수평12방향 관계와 평가 기회/근거는 CAUSAL_EVIDENCE.json 및 원문을 함께 확인한다. 평가가 없으면 심리적 무반응으로 단정하지 않는다."
        )
        for u in ev["actual_dialogue_first_and_last_sample"]:
            lines.append(
                f"  - 실제 원문 {u['id']} / {u['speaker']} / {u.get('timestamp')}: {u['text']}"
            )
        lines.append("")
    old = load(STUDY / "RESULTS.json", {})
    atomic(root / "CAUSAL_EVIDENCE.json", evidence)
    atomic(
        root / "V24_REFERENCE.json",
        dict(
            source=str(STUDY),
            runs=[
                dict(arm=r["arm"], primary=r.get("primary"), secondary=r.get("secondary"))
                for r in old.get("runs", [])
            ],
            warning="Historical design differs: QA participation, delivery and review changed. Descriptive comparison only; no concurrent C0 replay.",
        ),
    )
    (root / "FINAL_REPORT.md").write_text("\n".join(lines) + "\n")


def worker(root):
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Explicit paid guard missing")
    ownership = (root / ".worker.lock").open("a")
    fcntl.flock(ownership, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if load(root / "APPROVAL.json") != APPROVAL:
        raise ValueError("Approval mismatch")
    for path, expected in load(root / "implementation_hashes.json").items():
        if sha(REPO / path) != expected:
            raise ValueError("Implementation mismatch")
    if load(root / "STATUS.json", {}).get("status") == "finished":
        raise ValueError("Finished trial cannot be rerun")
    if load(root / "budget_reservations.json", {}).get("in_flight"):
        raise ValueError("Ambiguous charged calls require reconciliation before any resume")
    start = time.monotonic()
    intent = load(root / "LAUNCH_INTENT.json")
    if not intent:
        raise ValueError("Missing approved launch deadline")
    remaining_seconds = intent["deadline_unix"] - time.time()
    if remaining_seconds <= 0:
        raise ValueError("Original approved wall deadline elapsed")
    stop = AuditedStop(root)
    deadline = start + remaining_seconds
    rate = SharedRateGate(8)
    fence = WireFence(root, stop, deadline)
    budget = SharedBudget(root, CAP, CAP, empty_response_attempts=1)
    initial = load(SOURCE / "FINAL.json")
    cfg = Config.model_validate(load(root / "resolved_config.json"))
    protocol = load(root / "protocol.json")
    records = load(root / "STATUS.json", {}).get("runs", {a: dict(status="queued") for a in ARMS})
    lock = threading.RLock()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda signum, frame: stop.trigger("signal", signal=signum))
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    atomic(
        root / "PID.json",
        dict(
            pid=os.getpid(),
            ppid=os.getppid(),
            started_kst=datetime.now(KST).isoformat(),
            deadline_kst=(datetime.now(KST) + timedelta(seconds=WALL)).isoformat(),
        ),
    )
    timer = threading.Timer(remaining_seconds, lambda: stop.trigger("wall_deadline"))
    timer.daemon = True
    timer.start()

    def heartbeat():
        while not stop.wait(15):
            if shutil.disk_usage(root).free < 1073741824:
                stop.trigger("disk_floor", threshold=1073741824)
            with lock:
                collect(root, records)
                atomic(
                    root / "HEARTBEAT.json",
                    dict(
                        pid=os.getpid(),
                        seconds=time.monotonic() - start,
                        stop=stop.is_set(),
                        records=records,
                        usage=base.usage_in(root),
                    ),
                )

    threading.Thread(target=heartbeat, daemon=True).start()

    def job(arm):
        if records.get(arm, {}).get("status") == "completed":
            return records[arm]
        folder = root / "branches" / arm
        replay_tick = 60
        caches, raws = [], []
        began = time.monotonic()
        with lock:
            records[arm] = dict(status="running")
            collect(root, records)

        def backend(raw, c, d):
            raws.append(raw)
            fence.wire(raw)
            wrapped = base.ExactCache(
                RecordingGuard(fence.wrap(budget.wrap(raw, c, d)), d / "requests.jsonl"),
                root / "shared_exact_embeddings.sqlite",
            )
            caches.append(wrapped)
            saved = list(base.safe_rows(d / "requests.jsonl"))
            return SameTickReplay(wrapped, saved, d / "replayed_responses.jsonl", replay_tick)

        def observe(loop, events, retrievals):
            save_boundary(loop, folder)
            state = dict(
                tick_exclusive=loop.tick_now + 1,
                agents={a.name: a.state.snapshot() for a in loop.agents},
                tasks={t.id: t.snapshot() for t in loop.env.org.tasks.values()},
            )
            with (folder / "state_window.jsonl").open("a") as stream:
                stream.write(json.dumps(state) + "\n")
            atomic(
                folder / "progress.json",
                dict(
                    tick_exclusive=loop.tick_now + 1,
                    usage=base.usage_in(folder),
                    seconds=time.monotonic() - began,
                ),
            )
            if loop.tick_now + 1 in (72, 76):
                atomic(
                    folder / ("PRIMARY.json" if loop.tick_now + 1 == 72 else "SECONDARY.json"),
                    metrics(initial, state, cfg),
                )
            print(
                json.dumps(
                    dict(arm=arm, tick_exclusive=loop.tick_now + 1, usage=base.usage_in(folder))
                ),
                flush=True,
            )

        def setup(loop):
            install(loop, arm, folder, protocol["candidates"], protocol["common_candidate"])
            previous = loop.on_tick

            def after(current, events, retrievals):
                previous(current, events, retrievals)
                retain_recovery_memory(folder)

            loop.on_tick = after

        try:
            replay_tick = restore_generation(folder)
            audits = [
                r
                for r in base.safe_rows(folder / "llm_audit.jsonl")
                if r.get("event") == "completion" and r.get("tick") == replay_tick
            ]
            responses = [
                r
                for r in base.safe_rows(folder / "requests.jsonl")
                if r.get("response") and r.get("context", {}).get("tick") == replay_tick
            ]
            if len(audits) > len(responses):
                raise ValueError("Paid completion lacks a saved response; unsafe to replay")
            result = run_scenario(
                cfg.scenario.id,
                folder,
                backend=cfg.backend,
                resume=True,
                allow_repeated=True,
                resolved_config=cfg,
                max_total_tokens=CAP,
                workers=cfg.workers,
                flex=True,
                flex_fallback=False,
                retrieval_cache=False,
                record_tape=False,
                stop=stop,
                rate_gate=rate,
                configure_backend=backend,
                on_tick=observe,
                configure_loop=setup,
            )
            record = dict(
                status=result.get("run_status", "completed"),
                reason=result.get("reason"),
                seconds=time.monotonic() - began,
            )
        except Exception as exc:
            record = dict(
                status="failed",
                error_type=type(exc).__name__,
                error=str(exc)[:600],
                seconds=time.monotonic() - began,
            )
            atomic(folder / "FAILURE.json", record)
        finally:
            for cache in caches:
                cache.close()
            for raw in raws:
                raw.client.close()
        with lock:
            records[arm] = record
            collect(root, records)
        import gc

        gc.collect()
        return record

    family = SimpleNamespace(
        budget_parent=str(base.PARENT),
        approved_family_token_cap=FAMILY_CAP - 26958,
        aggregate_token_cap=CAP,
        revision="v25",
    )
    try:
        with family_budget(root, family):
            records.update(base.independent_map(ARMS, job, workers=1))
    except Exception as exc:
        atomic(root / "FAILURE.json", dict(error_type=type(exc).__name__, error=str(exc)[:600]))
    finally:
        stop.set()
        timer.cancel()
        atomic(
            root / "budget_uncertainty.json",
            dict(reserved_tokens=sum(budget.reservations.values())),
        )
        collect(root, records, finished=True)
        print(json.dumps(dict(stage="finished", usage=base.usage_in(root))), flush=True)
        ownership.close()


def proven_capacity_recovery(root):
    """Specific proof: no committed ticks, all accepted responses saved, refusals settled."""
    status = load(root / "STATUS.json")
    if status.get("status") != "finished" or any(
        v.get("status") != "paused" for v in status["runs"].values()
    ):
        raise ValueError("This recovery is for the paused initial tick only")
    if time.time() >= load(root / "LAUNCH_INTENT.json")["deadline_unix"]:
        raise ValueError("Original deadline elapsed")
    failed = []
    for arm in ARMS:
        folder = root / "branches" / arm
        cp = load(folder / "checkpoints/day-999999.json")
        if cp["tick"] != 60 or load(folder / "RECOVERY.json"):
            raise ValueError("Unexpected committed state")
        requests = list(base.safe_rows(folder / "requests.jsonl"))
        audit = list(base.safe_rows(folder / "llm_audit.jsonl"))
        if sum(r.get("event") == "completion" for r in audit) != sum(
            bool(q.get("response")) for q in requests
        ):
            raise ValueError("Incomplete accepted-response journal")
        for q in requests:
            if not q.get("error_type"):
                continue
            if q["error_type"] != "CallStopped":
                raise ValueError("Not a proven capacity-wait cancellation")
            context = q["context"]
            matched = [
                e
                for e in audit
                if all(
                    e.get(k) == context.get(k) for k in ("agent", "tick", "call_type", "session_id")
                )
            ]
            last = max(
                (i for i, e in enumerate(matched) if e.get("event") == "completion"), default=-1
            )
            tail = matched[last + 1 :]
            attempts = [e for e in tail if e.get("event") == "transport_attempt"]
            refusals = [
                e
                for e in tail
                if e.get("event") == "transport_backoff" and e.get("reason") == "flex_capacity"
            ]
            if (
                not tail
                or tail[-1].get("event") != "transport_backoff"
                or len(attempts) != len(refusals)
                or not attempts
            ):
                raise ValueError("A request might still have been accepted")
            if any(
                e.get("event") in ("transport_response", "transport_error", "completion")
                for e in tail
            ):
                raise ValueError("Ambiguous acceptance")
            cfg = load(folder / "resolved_config.json")
            bound = (
                len((q["system"] + q["prompt"]).encode())
                + max(cfg["max_tokens_decide"], cfg["max_tokens_speak"])
                + 4096
            )
            failed.append(
                dict(
                    arm=arm,
                    context=context,
                    refusals=len(refusals),
                    bound=bound,
                    exact_request_sha256=digest([q["system"], q["prompt"]]),
                )
            )
    held = load(root / "budget_reservations.json")["in_flight"]
    if len(failed) != 1 or list(held.values()) != [failed[0]["bound"]]:
        raise ValueError("Unexplained held reservations")
    return dict(
        proven=True,
        failed=failed,
        released_tokens=sum(held.values()),
        accepted_completions=base.usage_in(root)["calls"],
        original_deadline_unchanged=True,
        shared_usage_and_calls_unchanged=True,
        changed_only="Stop provenance and sequential independent-arm transport; same model/prompts/state/procedure/horizon",
    )


def recover(root):
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Explicit paid guard missing")
    proof = proven_capacity_recovery(root)
    archive = root / "segments" / "initial-pause"
    archive.mkdir(parents=True, exist_ok=False)
    for name in (
        "STATUS.json",
        "RESULTS.json",
        "FINAL_REPORT.md",
        "CAUSAL_EVIDENCE.json",
        "TEMPORAL_AUDIT.json",
        "MECHANISM_COMPARISON.md",
        "implementation_hashes.json",
        "budget_reservations.json",
        "budget_uncertainty.json",
        "PID.json",
        "HEARTBEAT.json",
        "POSTPROCESS_STATUS.json",
    ):
        if (root / name).exists():
            shutil.copy2(root / name, archive / name)
    atomic(root / "RECOVERY_PROOF.json", proof)
    atomic(
        root / "implementation_hashes.json",
        {str(p.relative_to(REPO)): sha(p) for p in code_files()},
    )
    atomic(root / "budget_reservations.json", dict(in_flight={}, aggregate_token_cap=CAP))
    atomic(root / "budget_uncertainty.json", dict(reserved_tokens=0))
    old = load(root / "STATUS.json")
    atomic(
        root / "STATUS.json",
        old | dict(status="recovering", runs={a: dict(status="queued_recovery") for a in ARMS}),
    )
    with (root / "worker.log").open("ab", buffering=0) as stream:
        child = subprocess.Popen(
            [
                "/usr/bin/caffeinate",
                "-i",
                str(REPO / ".venv/bin/python"),
                "-u",
                str(Path(__file__).resolve()),
                "--worker",
                "--output",
                str(root),
            ],
            cwd=REPO,
            env=os.environ.copy(),
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    atomic(root / "RECOVERY_LAUNCH.json", dict(pid=child.pid, proof=proof, parallel_runs=1))
    print(json.dumps(dict(recovery_pid=child.pid, proof=proof)))


def launch(root):
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid guard missing")
    gate(root)
    proof = load(root / "FREE_LAUNCH_TESTS.json", {})
    if not proof.get("passed"):
        raise ValueError("Free launch integration tests required")
    if (root / "LAUNCH.json").exists() or (root / "LAUNCH_INTENT.json").exists():
        raise ValueError("Never launch the same trial twice")
    atomic(
        root / "LAUNCH_INTENT.json",
        dict(started_unix=time.time(), deadline_unix=time.time() + WALL),
    )
    with (root / "worker.log").open("ab", buffering=0) as stream:
        child = subprocess.Popen(
            [
                "/usr/bin/caffeinate",
                "-i",
                str(REPO / ".venv/bin/python"),
                "-u",
                str(Path(__file__).resolve()),
                "--worker",
                "--output",
                str(root),
            ],
            cwd=REPO,
            env=os.environ.copy(),
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    atomic(
        root / "LAUNCH.json",
        dict(supervisor_pid=child.pid, started_kst=datetime.now(KST).isoformat(), detached=True),
    )
    print(json.dumps(load(root / "LAUNCH.json")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--analyze", action="store_true")
    parser.add_argument("--recover", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    if args.prepare:
        prepare(root)
    elif args.launch:
        launch(root)
    elif args.worker:
        worker(root)
    elif args.analyze:
        analyze(root)
    elif args.recover:
        recover(root)
    else:
        gate(root)
