# ruff: noqa: E501  (protocol and report text)
"""Autonomous bounded four-arm exploratory trial; no natural-conflict gate required.

A single common continuation reaches an available meeting slot before branching, saving
three duplicate burn-ins. Each arm has an independent hard cap and failure boundary.
"""

import argparse
import hashlib
import json
import math
import os
import shutil
import signal
import sqlite3
import subprocess
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from run_checkpoint_interventions import first_free_tick
from run_executable_allocation_window import RecordingGuard

from conflict_sim.agent import Agent
from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_levels import Solution, level_setup
from conflict_sim.intervention_trial import (
    ARMS,
    SharedBudget,
    atomic,
    backup_memory,
    clone_start,
    digest,
    load,
    measure,
    public_posts,
    save_boundary,
    uncertainty_tokens,
)
from conflict_sim.llm import EmbedCache, LLMError, SharedRateGate, make_backend
from conflict_sim.models import Config
from conflict_sim.nightly import KST, family_budget
from conflict_sim.storage import read_memory
from conflict_sim.usage_audit import audit_context

REPO = Path(__file__).resolve().parents[1]
KEEP_AWAKE = ["/usr/bin/caffeinate", "-i"] if shutil.which("caffeinate") else []  # macOS only
SOURCE = REPO / "runs/executable-v22-20261227/seed-1401/modified"
PARENT = REPO / "runs/factorial-night-20261224"
CAP = 5500000
BRIDGE_CAP = 600000
PLAN_CAP = 100000
ARM_CAP = 1200000
EMBED_LOCK = threading.RLock()
CALL_LOCK = threading.RLock()
CALL_COUNTS = Counter()
CALL_LIMITS = {"completion": 800, "embedding": 400, "http": 1600}


def safe_rows(path):
    if not path.exists():
        return
    for line in path.read_text().splitlines(keepends=True):
        if line.endswith("\n") and line.strip():
            yield json.loads(line)


def usage_in(root):
    # Concurrent writers may be halfway through their final line. Never treat it as corruption.
    result = dict(input=0, output=0, cached=0, embedding=0, calls=0, missing_usage=0)
    for path in root.rglob("llm_audit.jsonl"):
        for row in safe_rows(path):
            if row.get("event") == "completion":
                result["calls"] += 1
                result["missing_usage"] += row.get("total_tokens") is None
                for key, field in [
                    ("input", "input_tokens"),
                    ("output", "output_tokens"),
                    ("cached", "cached_tokens"),
                ]:
                    result[key] += row.get(field) or 0
            elif row.get("event") == "embedding":
                result["embedding"] += row.get("total_tokens") or row.get("input_tokens") or 0
    result["total"] = result["input"] + result["output"] + result["embedding"]
    return result


def independent_map(arms, job, workers=4):
    results = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(job, arm): arm for arm in arms}
        for future in as_completed(pending):
            arm = pending[future]
            try:
                results[arm] = future.result()
            except Exception as exc:
                results[arm] = dict(
                    status="failed", error_type=type(exc).__name__, error=str(exc)[:600]
                )
    return results


def allocate_arm_cap(common_spent_and_held):
    if not 0 <= common_spent_and_held <= BRIDGE_CAP + PLAN_CAP:
        raise ValueError("Common preparation exceeded its reserved budget")
    return (CAP - common_spent_and_held) // 4


def family_usage():
    roots = [PARENT]
    for p in PARENT.parent.glob("*/plan.json"):
        if load(p, {}).get("budget_parent") == str(PARENT):
            roots.append(p.parent)
    actual = sum(usage_in(p)["total"] for p in roots)
    reserve = sum(uncertainty_tokens(p) for p in roots) + 26958
    return dict(actual=actual, reserve=reserve, remaining=50000000 - actual - reserve)


def token_audit(roots):
    groups = defaultdict(Counter)
    duplicate = Counter()
    for root in roots:
        for path in root.rglob("llm_audit.jsonl"):
            for r in safe_rows(path):
                event = r.get("event")
                if event == "completion":
                    g = groups[r.get("call_type", "unknown")]
                    g["calls"] += 1
                    for k in ["input_tokens", "output_tokens", "cached_tokens"]:
                        g[k] += r.get(k) or 0
                    if any(
                        r.get(k) for k in ["validation_retry", "action_retry", "transport_retry"]
                    ):
                        g["retry_calls"] += 1
                        g["retry_tokens"] += r.get("total_tokens") or 0
                elif event in ["embedding", "embedding_cache"]:
                    g = groups[event]
                    g["calls"] += 1
                    g["tokens"] += r.get("total_tokens") or 0
                    for k in ["cache_hits", "cache_misses"]:
                        g[k] += r.get(k) or 0
        for path in root.rglob("requests.jsonl"):
            for q in safe_rows(path):
                duplicate[hashlib.sha256((q["system"] + q["prompt"]).encode()).hexdigest()] += 1
    total_input = sum(g["input_tokens"] for g in groups.values())
    cached = sum(g["cached_tokens"] for g in groups.values())
    return dict(
        by_call_type=dict(groups),
        input_token_cache_fraction=cached / total_input if total_input else None,
        repeated_exact_request_count=sum(n - 1 for n in duplicate.values() if n > 1),
        policy="Do not cache completion responses. Retain all judgments, memories and action opportunities. Exact model+text embeddings only.",
    )


def protocol():
    cfg = Config.model_validate(load(SOURCE / "resolved_config.json"))
    start = load(SOURCE / "FINAL.json")["tick"]
    slot = first_free_tick(cfg, start, ["HDS-001", "HDS-002", "HDS-005"], start + 24)
    return dict(
        version="autonomous_v23_managerial_involvement",
        source=str(SOURCE.relative_to(REPO)),
        source_state_sha256=digest(load(SOURCE / "FINAL.json")),
        source_memory_sha256=hashlib.sha256((SOURCE / "memory.sqlite").read_bytes()).hexdigest(),
        start=start,
        common_bridge_end=slot,
        followup_ticks=20,
        end_exclusive=slot + 20,
        arms=list(ARMS),
        repeats=1,
        natural_relationship_conflict="not_established",
        selection="Exogenous scheduled intervention after an observed unresolved work trade-off; not a natural-conflict trigger.",
        arm_meanings=dict(
            C0="No special session",
            T1="Mutual-perspective mediation",
            T2="Nonbinding manager advice after the same hearing; parties may accept, reject or modify",
            T3="Same manager solution as T2, binding within checked authority and constraints",
        ),
        T3_scope="Same precommitted candidate as T2: checked actual owner reassignment or internal deadline changes; no external commitments, invented staff, or guaranteed effect.",
        independent_variable="manager involvement in prescribing the solution",
        common_manager_statements="Same scripted questions and closing, stage-2 stance only differs; intervention_statement provenance, not spontaneous speech.",
        common_candidate_policy="One precommitted candidate from received common-state evidence; identical alternatives in all three groups. No adaptation to branch-specific hearing; applicability limits reported.",
        call_limits=CALL_LIMITS,
        solution_plan_cap=PLAN_CAP,
        aggregate_token_cap=CAP,
        bridge_cap=BRIDGE_CAP,
        per_arm_cap=ARM_CAP,
        arm_cap_policy="Equal share of remaining approved cap after common preparation actual usage and held charges; independent of arm outcomes; at most 1375000 each.",
        expected_completion_calls=[450, 700],
        expected_embedding_requests=[150, 350],
        expected_total_tokens=[3800000, 5300000],
        approved_family_cap=50000000,
        model="gpt-6-luna",
        embedding_model="text-embedding-3-small",
        endpoint="api.openai.com",
        flex=True,
        flex_fallback=False,
        payload="Existing virtual personas, generated memories and conversations, received work/cost facts, current own state, task/review records, intervention instructions and model schemas. No credentials or repository files in prompts.",
        deadline_kst="2026-12-27T13:00:00+09:00",
        report_deadline_kst="2026-12-27T14:00:00+09:00",
        common_policy="Same implementation, initial checkpoint/RNG/memory, models, temperature, memory retrieval, prompts and call policy; only intended intervention differs.",
        primary=[
            "Treatment delivery and invited participation",
            "Accepted operational changes versus retain/defer",
            "Actual worker ticks and work displacement",
            "Directed relationship and stress changes from immediate pre-intervention state",
        ],
        secondary=[
            "Public attribution candidates, never automatically semantic ground truth",
            "Task completion, lateness, side effects",
            "Factual errors and missing observations",
            "Tokens, cache and retries",
        ],
        limits=[
            "One purposively selected common state and one replicate per arm; descriptive exploration, no significance claim.",
            "20 ticks rather than the older 96-tick follow-up; no long-run maintenance/resolution claim.",
            "No natural public relationship-conflict gate; intervention applicability rather than proven conflict repair.",
            "T1/T2/T3 session time and C0 no session are the intended treatment contrast.",
        ],
        saving=[
            "One common bridge rather than four duplicate continuations",
            "Existing memory vectors and exact query cache reused",
            "Exact embedding cache shared for all embedding calls; no completion caching",
            "No paid semantic judge or translation; deterministic aggregation only",
            "No extra appraisal-factor diagnostic",
        ],
        failure_policy="Catch and report each independent arm failure and continue other arms. Hold unknown charges. No automatic replay of ambiguous requests. Global deadline, explicit stop, disk or family budget issues stop execution safely.",
    )


class CallLimiter:
    def __init__(self, backend, root):
        self.backend, self.root = backend, root

    def __getattr__(self, key):
        return getattr(self.backend, key)

    def count(self, kind):
        with CALL_LOCK:
            if CALL_COUNTS[kind] >= CALL_LIMITS[kind]:
                raise LLMError(f"{kind} call ceiling reached before dispatch")
            CALL_COUNTS[kind] += 1
            atomic(self.root / "CALL_COUNTS.json", dict(counts=CALL_COUNTS, limits=CALL_LIMITS))

    def complete(self, **kw):
        self.count("completion")
        return self.backend.complete(**kw)

    def embed(self, texts):
        self.count("embedding")
        return self.backend.embed(texts)


def install_http_limit(raw, root):
    limiter = CallLimiter(raw, root)

    def before_send(request):
        if request.url.host != "api.openai.com":
            raise LLMError("Unapproved API hostname")
        limiter.count("http")

    raw.client._client.event_hooks["request"].append(before_send)


def common_solution(state, cfg, source, backend):
    manager = Agent(next(a for a in cfg.agents if a.name == "HDS-001"), cfg, backend)
    records, vectors = read_memory(source, readonly=True).get(manager.name, ([], {}))
    manager.restore(
        state["agents"][manager.name],
        [r for r in records if r.created_tick < state["tick"]],
        vectors,
    )
    task_state = state["env"]["org"]["tasks"]
    known = set(manager._task_receipts)
    known.update(tid for tid, t in task_state.items() if t.get("owner") == manager.name)
    known = {tid for tid in known if tid in task_state and task_state[tid].get("done_tick") is None}
    public_specs = {t.id: t for t in cfg.environment.org.tasks}
    known = {
        tid
        for tid in known
        if (task_state[tid].get("activation") or {}).get("tick", public_specs[tid].arrives) is None
        or (task_state[tid].get("activation") or {}).get("tick", public_specs[tid].arrives)
        <= state["tick"]
    }
    payload = manager._base_payload() | dict(
        current_tick=state["tick"],
        known_task_ids=sorted(known),
        own_task_state={tid: t for tid, t in task_state.items() if t.get("owner") == manager.name},
        received_task_records=list(manager._task_receipts.values()),
        public_task_scope={tid: public_specs[tid].model_dump() for tid in sorted(known)},
        staff=[dict(id=a.name, role=a.role, skills=a.skills) for a in cfg.agents],
        protected_external_tasks=list(cfg.environment.protected_deadlines)
        if hasattr(cfg.environment, "protected_deadlines")
        else ["Q-existing"],
    )

    def check(reply):
        staff = {a.name for a in cfg.agents}
        for row in reply.assignments:
            if row.task not in known or row.target not in staff:
                raise ValueError("Unknown task/staff in common candidate")
        for row in reply.deadlines:
            if (
                row.task not in known
                or not row.task.startswith(("W-", "B-", "X-", "L-"))
                or row.due < state["tick"]
            ):
                raise ValueError("Unreceived, external or past deadline candidate")

    with audit_context(
        agent=manager.name, tick=state["tick"], call_type="common_manager_candidate"
    ):
        reply = manager._ask(
            "Choose ONE bounded feasible solution candidate based only on these received records and your authority. "
            "This exact solution is precommitted for a comparison of facilitation, nonbinding advice and binding decision. "
            "Do not tailor it to an arm. Keep workload estimates, staffing and external commitments fixed. "
            "Use only known task IDs and existing staff. No work completion or support consent is created by a proposal. "
            "Retain/defer with empty changes is valid if adjustment is not justified. Do not make a change merely to deliver an intervention. "
            "Return ruling, a short public rationale, assignments [{task,target}] and internal deadlines [{task,due}].",
            payload,
            Solution,
            "common solution",
            check,
        )
    return reply.model_dump()


class ExactCache:
    def __init__(self, backend, path):
        self.cache = EmbedCache(backend, path)

    def __getattr__(self, key):
        return getattr(self.cache, key)

    def complete(self, **kw):
        return self.cache.complete(**kw)

    def embed(self, texts):
        with EMBED_LOCK:
            unique = list(dict.fromkeys(texts))
            if not unique:
                return []
            vectors = dict(zip(unique, self.cache.embed(unique)))
            return [vectors[text] for text in texts]

    def close(self):
        self.cache.close()


def collect(root, pr, records):
    totals = usage_in(root)
    arms = []
    for arm in ARMS:
        folder = root / "branches" / arm
        arms.append(
            dict(
                arm=arm,
                status=records.get(arm, {}),
                usage=usage_in(folder) if folder.exists() else {},
                treatment=load(folder / "treatment.json", {}),
                outcomes=load(folder / "outcomes.json", {}),
            )
        )
    atomic(
        root / "RESULTS.json",
        dict(
            protocol=pr,
            runs=arms,
            usage=totals,
            complete=False,
            natural_conflict_claim=False,
            statistical_significance_claim=False,
        ),
    )
    lines = [
        "# 개입 탐색 실험 결과",
        "",
        "자연 발생 관계갈등을 확인한 실험이 아니라, 관찰된 업무 공방 상태에서 시작한 개입 적용 탐색이다.",
        "동일 상태 1개·조건별 1회·20틱 후속 관찰이며 장기 갈등 해소나 통계적 효과를 주장하지 않는다.",
        "",
        "|조건|상태|실제 토큰|관계 평균 변화|업무 압박 지수 평균 변화|개입 전달|",
        "|---|---|---:|---:|---:|---|",
    ]
    for r in arms:
        o = r["outcomes"]
        s = r["status"]
        t = r["treatment"]
        lines.append(
            f"|{r['arm']}|{s.get('status', 'not_started')}|{r['usage'].get('total', 0):,}|{o.get('relation_mean_change', 'NA')}|{o.get('stress_mean_change', 'NA')}|{t.get('fidelity', {}).get('success', 'NA')}|"
        )
    lines += [
        "",
        f"총 확인 사용: {totals['total']:,}토큰. 실패/중단 조건을 제외해 좋은 조건만 선택하지 않았다.",
        "",
        "관계·업무 압박 지수는 시뮬레이션 내부 척도다. 자동 귀인 후보는 의미 라벨이 아니다. 자세한 실제 대화·수락 행동·배분 변경은 각 조건의 treatment.json, evidence.json, events.jsonl, llm_audit.jsonl을 참조한다.",
    ]
    lines += [
        "",
        "## 처치와 실제 수행의 연결",
        "",
        "T1 촉진 / T2 비구속 권고 / T3 구속 결정. T2/T3 해결안의 내용은 동일하며, 자발적 책임 인정은 모든 조건에서 허용했다.",
        "수락·거절·수정은 실제 환경 변경과 구분한다. 아래는 자동 집계된 사실이며 심리적 원인의 독립 검증은 아니다.",
    ]
    for row in arms:
        tx = row["treatment"]
        effect = tx.get("implementation", {})
        lines += [
            "",
            f"### {row['arm']}",
            f"해결안 해시: {tx.get('solution_sha256', '해당 없음')}; 실제 반영 {len(effect.get('applied', []))}건 / 거절 {len(effect.get('rejected', []))}건.",
            f"당사자 선택: {json.dumps(tx.get('positions', {}), ensure_ascii=False)}",
        ]
        folder = root / "branches" / row["arm"]
        evidence = load(folder / "evidence.json", {})
        for post in [
            p for p in evidence.get("public_posts", []) if p["speaker"] in ["HDS-002", "HDS-005"]
        ][:2]:
            lines.append(
                f"- 실제 발언 {post['id']} / tick {post['tick']} / {post['speaker']}: {post['text']}"
            )
        lines.append("실제 변경: " + json.dumps(effect.get("applied", []), ensure_ascii=False))
    (root / "PRESENTATION_SUMMARY.md").write_text("\n".join(lines) + "\n")
    atomic(root / "token_audit.json", token_audit([root]))


def run(root):
    pr = load(root / "protocol.json")
    if pr != protocol():
        raise ValueError("Frozen protocol differs from current preflight")
    for file, expected in load(root / "implementation_hashes.json").items():
        if hashlib.sha256((REPO / file).read_bytes()).hexdigest() != expected:
            raise ValueError("Implementation changed after preflight")
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Explicit paid-run guard required")
    if datetime.now(KST) >= datetime.fromisoformat(pr["deadline_kst"]):
        raise ValueError("Deadline already passed")
    if family_usage()["remaining"] < CAP:
        raise ValueError("Insufficient family budget")
    stop = threading.Event()
    gate = SharedRateGate(8)
    records = {}
    lock = threading.RLock()
    print(
        json.dumps(
            dict(stage="worker_started", pid=os.getpid(), kst=datetime.now(KST).isoformat())
        ),
        flush=True,
    )
    atomic(
        root / "PID.json",
        dict(pid=os.getpid(), ppid=os.getppid(), started_kst=datetime.now(KST).isoformat()),
    )
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    for sig in [signal.SIGTERM, signal.SIGINT]:
        signal.signal(sig, lambda *args: stop.set())
    deadline = datetime.fromisoformat(pr["deadline_kst"])

    def monitor():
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
                        usage=usage_in(root),
                        stop=stop.is_set(),
                    ),
                )

    threading.Thread(target=monitor, daemon=True).start()
    cfg = Config.model_validate(load(SOURCE / "resolved_config.json")).model_copy(
        update={
            "causal_state_context": True,
            "trial_safe_plans": True,
            "trial_strict_work_adjustment": False,
            "flex": True,
            "flex_fallback": False,
            "workers": 4,
            "max_days": math.ceil(pr["end_exclusive"] / 32),
        }
    )
    cfg = Config.model_validate(cfg.model_dump())
    if (
        cfg.model_decide != "gpt-6-luna"
        or cfg.model_speak != "gpt-6-luna"
        or cfg.model_embed != "text-embedding-3-small"
    ):
        raise ValueError("Approved models differ from source config")
    cache = root / "shared_exact_embeddings.sqlite"
    if (SOURCE / "retrieval_cache.sqlite").exists():
        with (
            sqlite3.connect(f"file:{SOURCE / 'retrieval_cache.sqlite'}?mode=ro", uri=True) as a,
            sqlite3.connect(cache) as b,
        ):
            a.backup(b)
    source = root / "source_state"
    source.mkdir()
    state = load(SOURCE / "FINAL.json")
    atomic(source / "selected_checkpoint.json", dict(scenario=cfg.scenario.id, state=state))
    backup_memory(SOURCE / "memory.sqlite", source / "memory.sqlite")
    shutil.copy2(SOURCE / "events.jsonl", source / "events.jsonl")
    family_plan = SimpleNamespace(
        budget_parent=str(PARENT),
        approved_family_token_cap=50000000 - 26958,
        aggregate_token_cap=CAP,
        revision="v23_autonomous_exploration",
    )

    def execute(folder, cfg0, initial, cap, arm=None, treatment_tick=None):
        budget = SharedBudget(folder, cap, cap, empty_response_attempts=1)
        caches = []

        def backend(raw, c, d):
            if (
                c.backend != "demo"
                and urlparse(str(raw.client.base_url)).hostname != "api.openai.com"
            ):
                raise ValueError("Unexpected API host")
            if c.backend != "demo":
                install_http_limit(raw, root)
            wrapped = ExactCache(
                RecordingGuard(CallLimiter(budget.wrap(raw, c, d), root), d / "requests.jsonl"),
                cache,
            )
            caches.append(wrapped)
            return wrapped

        def setup(loop):
            if arm:
                level_setup(
                    arm,
                    treatment_tick,
                    folder,
                    load(root / "COMMON_SOLUTION.json")["solution"],
                    cfg0.backend == "demo",
                )(loop)
                prior = loop.before_tick

                def before_tick():
                    if loop.tick_now == treatment_tick:
                        atomic(
                            folder / "PRE_TREATMENT.json",
                            loop.checkpoint(include_live=True) | {"tick": treatment_tick},
                        )
                    prior()

                loop.before_tick = before_tick

        def observe(loop, events, retrievals):
            save_boundary(loop, folder)
            with (folder / "state_window.jsonl").open("a") as stream:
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
            print(
                json.dumps(
                    dict(
                        stage=arm or "common_bridge",
                        tick_exclusive=loop.tick_now + 1,
                        usage=usage_in(folder),
                    )
                ),
                flush=True,
            )
            atomic(
                folder / "progress.json",
                dict(tick_exclusive=loop.tick_now + 1, usage=usage_in(folder)),
            )
            if loop.tick_now == loop.last_tick:
                atomic(
                    folder / "FINAL.json",
                    loop.checkpoint(include_live=True) | {"tick": loop.tick_now + 1},
                )
                atomic(
                    folder / "outcomes.json",
                    measure(
                        loop,
                        load(folder / "PRE_TREATMENT.json", initial)["agents"],
                        treatment_tick if arm else initial["tick"],
                        ["HDS-002", "HDS-005"],
                        "Q-reconcile",
                        "Q-existing",
                    ),
                )
                atomic(
                    folder / "evidence.json",
                    dict(
                        public_posts=[
                            p
                            for p in public_posts(loop)
                            if p["tick"] >= (treatment_tick if arm else initial["tick"])
                        ],
                        allocation=[
                            e
                            for e in safe_rows(folder / "events.jsonl")
                            if e["tick"] >= initial["tick"]
                            and e["kind"] in ["allocation", "allocation_proposal", "intervention"]
                        ],
                        actual_worker_ticks=[
                            dict(worker=a, task=t, ticks=n)
                            for (a, t), n in Counter(
                                (e["actor"], e["payload"].get("task"))
                                for e in safe_rows(folder / "events.jsonl")
                                if e["tick"] >= initial["tick"]
                                and e["kind"] == "action"
                                and e["payload"].get("kind") == "accepted_activity"
                                and e["payload"].get("activity") == "work"
                            ).items()
                        ],
                    ),
                )

        try:
            return run_scenario(
                cfg0.scenario.id,
                folder,
                backend=cfg0.backend,
                resume=True,
                allow_repeated=True,
                resolved_config=cfg0,
                max_total_tokens=cap,
                flex=True,
                flex_fallback=False,
                workers=4,
                retrieval_cache=False,
                record_tape=False,
                stop=stop,
                rate_gate=gate,
                configure_backend=backend,
                on_tick=observe,
                configure_loop=setup,
            )
        finally:
            for c in caches:
                c.close()

    try:
        with family_budget(root, family_plan):
            bridge = root / "bridge"
            bridge_cfg = cfg.model_copy(
                update={
                    "end_tick_exclusive": pr["common_bridge_end"],
                    "max_total_tokens": BRIDGE_CAP,
                }
            )
            clone_start(source, bridge, bridge_cfg, None)
            try:
                execute(bridge, bridge_cfg, state, BRIDGE_CAP)
            except Exception as exc:
                atomic(
                    bridge / "FAILURE.json",
                    dict(error_type=type(exc).__name__, error=str(exc)[:600]),
                )
            state = load(bridge / "FINAL.json") or load(bridge / "checkpoints/day-999999.json")
            if not state:
                state = load(source / "selected_checkpoint.json")["state"]
            # A failed common continuation is not an eligibility gate. Use its latest safe state.
            actual_slot = first_free_tick(cfg, state["tick"], ["HDS-001", "HDS-002", "HDS-005"], 72)
            pr["actual_common_checkpoint_tick"] = state["tick"]
            pr["actual_intervention_tick"] = actual_slot
            pr["end_exclusive"] = actual_slot + pr["followup_ticks"]
            atomic(root / "execution_protocol.json", pr)
            atomic(bridge / "selected_checkpoint.json", dict(scenario=cfg.scenario.id, state=state))
            plan_folder = root / "common_solution"
            plan_folder.mkdir()
            plan_cfg = cfg.model_copy(update={"max_total_tokens": PLAN_CAP})
            raw = make_backend(
                plan_cfg, REPO / ".env", audit_path=plan_folder / "llm_audit.jsonl", rate_gate=gate
            )
            install_http_limit(raw, root)
            from conflict_sim.llm import attach_stop

            attach_stop(raw, stop)
            plan_backend = RecordingGuard(
                CallLimiter(
                    SharedBudget(plan_folder, PLAN_CAP, PLAN_CAP, empty_response_attempts=1).wrap(
                        raw, plan_cfg, plan_folder
                    ),
                    root,
                ),
                plan_folder / "requests.jsonl",
            )
            try:
                solution = common_solution(state, cfg, bridge, plan_backend)
                solution_status = "generated_once_from_common_received_state"
            except Exception as exc:
                solution = dict(
                    ruling="retain",
                    rationale="No common feasible model candidate was available; existing work retained. This is an explicit technical fallback, not a generated managerial solution.",
                    assignments=[],
                    deadlines=[],
                )
                solution_status = "technical_fallback_not_generated_manager_decision"
                atomic(
                    plan_folder / "FAILURE.json",
                    dict(error_type=type(exc).__name__, error=str(exc)[:600]),
                )
            atomic(
                root / "COMMON_SOLUTION.json",
                dict(
                    solution=solution,
                    status=solution_status,
                    sha256=digest(solution),
                    timing="Precommitted before arm-specific hearing to hold content equal; this limits adaptation validity.",
                ),
            )
            common_cost = usage_in(bridge)["total"] + usage_in(plan_folder)["total"]
            for folder in [bridge, plan_folder]:
                common_cost += sum(
                    load(folder / "budget_reservations.json", {}).get("in_flight", {}).values()
                )
            arm_cap = allocate_arm_cap(common_cost)
            pr["actual_per_arm_token_cap"] = arm_cap
            pr["common_confirmed_and_held_tokens"] = common_cost
            atomic(root / "execution_protocol.json", pr)
            branch_cfg = cfg.model_copy(
                update={"end_tick_exclusive": pr["end_exclusive"], "max_total_tokens": arm_cap}
            )
            hashes = [
                clone_start(bridge, root / "branches" / arm, branch_cfg, None) for arm in ARMS
            ]
            if len(set(hashes)) != 1 or hashes[0] != digest(state):
                raise ValueError("Arm initial state mismatch")
            atomic(
                root / "initial_equivalence.json",
                dict(
                    checkpoint_hash=hashes[0],
                    all_arms_identical=True,
                    source_bridge_tick=state["tick"],
                    config_sha256=digest(branch_cfg.model_dump()),
                ),
            )

            def job(arm):
                started = time.monotonic()
                folder = root / "branches" / arm
                with lock:
                    records[arm] = {"status": "running"}
                    collect(root, pr, records)
                try:
                    result = execute(folder, branch_cfg, state, arm_cap, arm, actual_slot)
                    record = dict(
                        status=result.get("run_status", "unknown"),
                        seconds=time.monotonic() - started,
                    )
                except Exception as exc:
                    record = dict(
                        status="failed",
                        error_type=type(exc).__name__,
                        error=str(exc)[:600],
                        seconds=time.monotonic() - started,
                    )
                    atomic(folder / "FAILURE.json", record)
                with lock:
                    records[arm] = record
                    collect(root, pr, records)
                return record

            records.update(independent_map(ARMS, job))
    except Exception as exc:
        atomic(root / "FAILURE.json", dict(error_type=type(exc).__name__, error=str(exc)[:600]))
    finally:
        stop.set()
        held = {}
        for path in root.rglob("budget_reservations.json"):
            if path.parent == root:
                continue
            for k, v in load(path, {}).get("in_flight", {}).items():
                held[str(path.relative_to(root)) + ":" + str(k)] = v
        atomic(root / "budget_reservations.json", dict(in_flight=held, aggregate_token_cap=CAP))
        atomic(root / "budget_uncertainty.json", dict(reserved_tokens=sum(held.values())))
        collect(root, pr, records)
        atomic(
            root / "STATUS.json",
            dict(
                status="finished",
                runs=records,
                all_arms_completed=all(
                    records.get(a, {}).get("status") == "completed" for a in ARMS
                ),
                usage=usage_in(root),
                finished_kst=datetime.now(KST).isoformat(),
            ),
        )
        result = load(root / "RESULTS.json")
        result["complete"] = True
        atomic(root / "RESULTS.json", result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    root = args.output.absolute()
    if args.prepare:
        if (root / "LAUNCH.json").exists() or any(root.rglob("llm_audit.jsonl")):
            raise FileExistsError("Cannot replace a launched or paid protocol")
        root.mkdir(parents=True, exist_ok=True)
        import yaml

        design = yaml.safe_load((REPO / "conf/research/v23_managerial_levels.yaml").read_text())
        assert list(design["arms"]) == list(ARMS)
        assert design["budget"]["aggregate_cap"] == CAP
        assert design["budget"]["common_bridge_cap"] == BRIDGE_CAP
        assert design["budget"]["common_solution_cap"] == PLAN_CAP
        assert design["budget"]["per_arm_cap"] == ARM_CAP
        assert design["shared_controls"]["followup_ticks"] == 20
        pr = protocol()
        atomic(root / "protocol.json", pr)
        atomic(
            root / "plan.json",
            dict(
                budget_parent=str(PARENT),
                approved_family_token_cap=50000000,
                aggregate_token_cap=CAP,
                revision=pr["version"],
            ),
        )
        atomic(
            root / "PRE_API_AUDIT.json",
            token_audit(
                [REPO / "runs/real-integrated-v21-20261226", REPO / "runs/executable-v22-20261227"]
            ),
        )
        atomic(root / "BUDGET_BEFORE.json", family_usage())
        atomic(
            root / "implementation_hashes.json",
            {
                str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [
                    *(REPO / "src/conflict_sim").rglob("*.py"),
                    Path(__file__).absolute(),
                    REPO / "conf/research/v23_managerial_levels.yaml",
                ]
            },
        )
        print(json.dumps(pr, ensure_ascii=False, indent=2))
        return
    if args.launch:
        if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
            raise PermissionError("Paid launch requires authorization")
        if (root / "LAUNCH.json").exists():
            raise ValueError("Already launched; never auto replay paid calls")
        if shutil.disk_usage(root).free < 2147483648:
            raise ValueError("Less than 2GiB available before launch")
        command = [
            *KEEP_AWAKE,
            str(REPO / ".venv/bin/python"),
            "-u",
            str(Path(__file__).absolute()),
            "--worker",
            "--output",
            str(root),
        ]
        with (root / "worker.log").open("ab", buffering=0) as log:
            child = subprocess.Popen(
                command,
                cwd=REPO,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
        atomic(
            root / "LAUNCH.json",
            dict(pid=child.pid, command=command, started_kst=datetime.now(KST).isoformat()),
        )
        print(json.dumps(dict(launcher_pid=child.pid, log=str(root / "worker.log"))))
        return
    if args.worker:
        run(root)
        return
    parser.error("Choose prepare, launch or worker")


if __name__ == "__main__":
    main()
