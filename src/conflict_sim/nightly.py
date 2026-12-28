"""Resumable orchestration of unattended batches over the company and checkpoint runners."""

from __future__ import annotations

import argparse
import csv
import fcntl
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .experiment import run_scenario
from .intervention_trial import (
    ARMS,
    DISAGREE,
    HOSTILE,
    SharedBudget,
    atomic,
    digest,
    load,
    measure,
    rows,
    save_boundary,
    treatment_setup,
    uncertainty_tokens,
    usage_in,
)
from .llm import SharedRateGate
from .models import Config
from .nightly_design import BASE, CONDITIONS, LEADS, build_condition

KST = ZoneInfo("Asia/Seoul")
REPO = Path(__file__).resolve().parents[2]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = 1
    revision: Literal["v15", "v16"] = "v15"
    budget_parent: str | None = None
    approved_family_token_cap: int = Field(default=36_000_000, ge=36_000_000, le=50_000_000)
    base_scenario: str = BASE
    seeds: list[int] = Field(min_length=3, max_length=3)
    conditions: list[str] = ["A", "B", "C", "D"]
    observation_ticks: int = 96
    intervention_states: int = 5
    intervention_repeats: int = 3
    aggregate_token_cap: int = Field(default=36_000_000, gt=0, le=36_000_000)
    per_run_token_cap: int = Field(default=9_000_000, gt=0, le=9_000_000)
    max_in_flight: int = Field(default=8, ge=1, le=8)
    parallel_runs: int = Field(default=4, ge=1, le=4)
    minimum_free_bytes: int = Field(default=2_147_483_648, ge=1)
    stop_at_kst: datetime
    backend: str = "openai"
    model_decide: str = "gpt-6-luna"
    model_speak: str = "gpt-6-luna"
    model_embed: str = "text-embedding-3-small"
    craft: bool = True
    bias_parameters: dict[str, float] = dict(
        initial_activation=0.45, hostile_attribution=0.80, confirmation=0.80, self_protection=0.70
    )
    maintenance_effort_ticks: int = Field(default=32, ge=1)
    maintenance_due: int = Field(default=60, ge=1)
    criteria: dict

    @model_validator(mode="after")
    def fixed_design(self):
        if (
            (
                self.conditions != ["D"]
                if self.revision == "v16"
                else set(self.conditions) != set(CONDITIONS) or len(self.conditions) != 4
            )
            or len(set(self.seeds)) != 3
            or self.observation_ticks != 96
            or self.intervention_states != 5
            or self.intervention_repeats != 3
            or self.base_scenario != BASE
            or self.backend not in ("openai", "demo")
            or self.stop_at_kst.utcoffset() != timedelta(hours=9)
        ):
            raise ValueError("Frozen 2x2, 3 seeds, 96 ticks, 5x4x3 intervention, KST required")
        if set(self.bias_parameters) != {
            "initial_activation",
            "hostile_attribution",
            "confirmation",
            "self_protection",
        } or any(not 0 <= v <= 1 for v in self.bias_parameters.values()):
            raise ValueError("Four cognitive controls must be probabilities")
        return self


def checkpoint_module():
    spec = importlib.util.spec_from_file_location(
        "nightly_checkpoint", REPO / "scripts/run_checkpoint_interventions.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def capture(root, loop):
    import gzip

    state = loop.checkpoint(include_live=True)
    target = root / "fork_points" / f"next-tick-{state['tick']:03d}.json.gz"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    with gzip.open(temporary, "wt") as stream:
        json.dump(state, stream, ensure_ascii=False)
    temporary.replace(target)
    save_boundary(loop, loop.writer.run_dir)
    atomic(
        root / "progress.json",
        {"tick": state["tick"], "total": 96, "updated_at": datetime.now(KST).isoformat()},
    )


def extract(folder, after=0):
    """Automatic quantities and original-context review packets; no semantic labels."""
    summary = load(folder / "summary.json", {})
    conversations = load(folder / "corpus/conversations.json", {})
    public = [
        u
        for u in rows(folder / "corpus/utterances.jsonl")
        if u["timestamp"] >= after
        and conversations.get(u["conversation_id"], {}).get("meta", {}).get("public")
        and (u.get("reply-to") is not None or u["conversation_id"].startswith("talk:"))
    ]
    public.sort(key=lambda u: (u["timestamp"], u["id"]))
    tasks = summary.get("tasks", {})
    cfg = load(folder / "resolved_config.json", {})
    specs = {t["id"]: t for t in cfg.get("environment", {}).get("org", {}).get("tasks", [])}
    observed_tasks = {
        key: t
        for key, t in tasks.items()
        if t.get("activation")
        or specs.get(key, {}).get("arrives") is None
        or specs[key]["arrives"] < summary.get("ticks", 0)
    }
    chosen = {key: t for key, t in tasks.items() if t.get("activation")}

    returns = [r for t in tasks.values() for r in t.get("rejections", []) if r["tick"] >= after]
    revision = sum(r.get("actual_revision_work_ticks", 0) for r in returns)
    candidates = []
    for i, utterance in enumerate(public):
        if DISAGREE.search(utterance["text"]) or HOSTILE.search(utterance["text"]):
            candidates.append(
                {
                    "utterance": utterance,
                    "public_context": public[max(0, i - 2) : i + 3],
                    "state_checkpoint_next_tick": utterance["timestamp"] + 1,
                    "classification": "pending_semantic_review",
                    "keyword_is_not_relationship_conflict": True,
                }
            )
    metrics = {
        "completed": load(folder / "manifest.json", {}).get("status") == "completed",
        "ticks": summary.get("ticks"),
        "public_generated_utterances": len(public),
        "actual_returns": len(returns) if summary else None,
        "actual_revision_minutes": revision * 15 if summary else None,
        "task_completion": sum(t.get("lifecycle") == "done" for t in observed_tasks.values())
        / len(observed_tasks)
        if observed_tasks
        else None,
        "overdue_tasks": sum(t.get("status") == "overdue" for t in tasks.values()),
        "relationship_conflict": None,
        "stable_agreement": None,
        "resolution_time": None,
        "recurrence": None,
        "state_accuracy": None,
        "semantic_review": "pending",
        "activated_local_tasks": len(chosen),
        "actual_local_choice_work_minutes": sum(
            sum(t.get("worked_by", {}).values()) for t in chosen.values()
        )
        * 15,
        "observed_task_denominator": len(observed_tasks),
        "candidate_contacts": len({c["utterance"]["conversation_id"] for c in candidates}),
        "candidate_task_conflict_day1": any(c["utterance"]["timestamp"] < 32 for c in candidates),
        "candidate_count": len(candidates),
        "usage": usage_in(folder),
        "timing": timing(folder),
    }
    atomic(folder / "automatic_metrics.json", metrics)
    atomic(
        folder / "semantic_review_packet.json",
        {
            "metrics": metrics,
            "candidates": candidates,
            "all_public_utterances": public,
            "scene_order": [
                "initial requirement clash",
                "direct disagreement",
                "repeated unresolved obligations and real burden",
                "negative intent attribution",
                "public relationship conflict",
                "intervention",
                "repair or renewed escalation",
            ],
            "all_scene_semantics_pending": True,
            "actual_choice_work": chosen,
            "instruction": "Link original quote/time and "
            "fork_points/next-tick-NNN.json.gz for work state; "
            "do not treat documents as actual agreement. Review surrounding dialogue.",
        },
    )
    return metrics


def timing(root):
    audits = [r for p in root.rglob("llm_audit.jsonl") for r in rows(p)]
    requests = [r for p in root.rglob("request_times.jsonl") for r in rows(p)]
    return {
        "shared_flex_rate_cooldown_call_seconds": sum(
            r.get("seconds", 0) for r in audits if r.get("event") == "shared_cooldown_wait"
        ),
        "flex_backoff_requested_seconds": sum(
            r.get("requested_seconds", 0)
            for r in audits
            if r.get("event") == "transport_backoff" and r.get("reason") == "flex_capacity"
        ),
        "failed_request_call_seconds": sum(
            r.get("seconds_including_wait_retry", 0)
            for r in requests
            if r.get("succeeded") is False
        ),
        "transport_errors": sum(r.get("event") == "transport_error" for r in audits),
        "note": (
            "Call-seconds overlap across parallel requests; not batch wall time. "
            "Flex requested delay may overlap shared waits."
        ),
    }


def compare_conditions(entries):
    import statistics

    metrics = ("actual_returns", "actual_revision_minutes", "task_completion", "overdue_tasks")
    groups = {}
    for condition in CONDITIONS:
        runs = [r for r in entries if r.get("condition") == condition]
        complete = [r for r in runs if r.get("status") == "completed"]
        groups[condition] = {
            "completed": len(complete),
            "planned": 3,
            "completion_rate_planned": len(complete) / 3,
            "relationship_conflict_rate": None,
            "metrics": {
                key: {
                    "n": len(values),
                    "mean": statistics.mean(values) if values else None,
                    "min": min(values) if values else None,
                    "max": max(values) if values else None,
                }
                for key in metrics
                for values in [
                    [
                        r["metrics"][key]
                        for r in complete
                        if r.get("metrics", {}).get(key) is not None
                    ]
                ]
            },
        }
    paired = {}
    for left, right in (("A", "B"), ("C", "D"), ("A", "C"), ("B", "D")):
        deltas = {}
        for key in metrics:
            values = []
            for seed in sorted({r.get("seed") for r in entries if r.get("seed") is not None}):
                a = next(
                    (
                        r
                        for r in entries
                        if r.get("condition") == left
                        and r.get("seed") == seed
                        and r.get("status") == "completed"
                    ),
                    None,
                )
                b = next(
                    (
                        r
                        for r in entries
                        if r.get("condition") == right
                        and r.get("seed") == seed
                        and r.get("status") == "completed"
                    ),
                    None,
                )
                if (
                    a
                    and b
                    and a["metrics"].get(key) is not None
                    and b["metrics"].get(key) is not None
                ):
                    values.append(
                        {"seed": seed, "difference": b["metrics"][key] - a["metrics"][key]}
                    )
            deltas[key] = {
                "paired_differences": values,
                "mean_difference": statistics.mean(v["difference"] for v in values)
                if values
                else None,
            }
        paired[f"{right}-{left}"] = deltas
    return {
        "conditions": groups,
        "paired_bundle_contrasts": paired,
        "interpretation": "Descriptive n<=3, bundled factors; "
        "no significance or generalization claim.",
    }


class Batch:
    def __init__(self, root, plan):
        self.root, self.plan = root, plan
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.score_lock = threading.Lock()
        self.rate = SharedRateGate(plan.max_in_flight)
        self.budget = SharedBudget(root, plan.aggregate_token_cap, plan.per_run_token_cap)
        self.state = load(root / "STATUS.json", {"sets": {}, "jobs": {}, "alerts": []})
        self.state.update(
            pid=os.getpid(),
            status="running",
            started_or_resumed_at=datetime.now(KST).isoformat(),
            notification_channel="status files and logs only",
        )

    def alert(self, message):
        if message not in self.state["alerts"]:
            self.state["alerts"].append(message)
            print("ALERT: " + message, flush=True)

    def publish(self):
        with self.lock:
            completed = sum(j.get("status") == "completed" for j in self.state["jobs"].values())
            done_sets = sum(s.get("complete", False) for s in self.state["sets"].values())
            durations = [s["seconds"] for s in self.state["sets"].values() if s.get("complete")]
            planned_sets = 16 if self.plan.revision == "v16" else 18
            planned_jobs = len(self.plan.conditions) * 3 + 60
            remaining = planned_sets - done_sets
            eta = (
                datetime.now(KST) + timedelta(seconds=(sum(durations) / len(durations)) * remaining)
                if durations
                else None
            )
            if eta and eta > self.plan.stop_at_kst:
                self.alert(
                    "Estimated full 18-set completion is later than 09:00 KST deadline; "
                    "no cap increase."
                )
            usage = usage_in(self.root)
            projected_tokens = (usage["total"] / completed * planned_jobs) if completed else None
            if projected_tokens and projected_tokens > self.plan.aggregate_token_cap:
                self.alert(
                    "Projected 72-run token usage exceeds approved ceiling; cap remains unchanged."
                )
            self.state.update(
                projected_full_plan_tokens=projected_tokens,
                baseline_completed=sum(
                    j.get("status") == "completed"
                    for name, j in self.state["jobs"].items()
                    if name.startswith("baseline/")
                ),
                baseline_planned=len(self.plan.conditions) * 3,
                completed_jobs=completed,
                planned_jobs=planned_jobs,
                completed_sets=done_sets,
                planned_sets=planned_sets,
                remaining_sets=remaining,
                remaining_baseline_sets=(1 if self.plan.revision == "v16" else 3)
                - sum(
                    s.get("complete", False)
                    for k, s in self.state["sets"].items()
                    if k.startswith("baseline")
                ),
                eta_kst=eta.isoformat() if eta else None,
                eta_note="Provisional mean completed-set duration; "
                "interventions blocked until reviewed. "
                "Baseline and intervention durations differ; not a guarantee.",
                updated_at=datetime.now(KST).isoformat(),
                usage=usage,
                aggregate_token_cap=self.plan.aggregate_token_cap,
            )
            atomic(self.root / "STATUS.json", self.state)
            self.report()

    def report(self):
        entries = [{"job": name, **row} for name, row in self.state["jobs"].items()]
        keys = ["job", "status", "condition", "seed", "seconds", "metrics", "reason"]
        with (self.root / "RESULTS.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, keys, extrasaction="ignore")
            writer.writeheader()
            for entry in entries:
                writer.writerow(
                    {
                        k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                        for k, v in entry.items()
                    }
                )
        lines = [
            "# 자동 실험 결과",
            "",
            f"베이스라인 {self.state.get('baseline_completed', 0)}/"
            f"{len(self.plan.conditions) * 3}회 완료. "
            "개입은 별도 의미 검토와 시작 상태 확보 후에만 실행.",
            f"완료: {self.state['completed_jobs']}/{self.state['planned_jobs']}회 · "
            f"{self.state['completed_sets']}/{self.state['planned_sets']}실행 묶음",
            f"상태: {self.state['status']} · ETA: {self.state.get('eta_kst') or '계산 대기'}",
            "",
            "|실험|상태|반려|실제 수정(분)|공개 관계 갈등|",
            "|---|---|---|---|---|",
        ]
        for entry in entries:
            m = entry.get("metrics", {})
            lines.append(
                f"|{entry['job']}|{entry['status']}|{m.get('actual_returns', '-')}|"
                f"{m.get('actual_revision_minutes', '-')}|의미 검토 대기|"
            )
        lines += [
            "",
            "관계 갈등·해결·재발·상태 정확성은 미검토를 0으로 치환하지 않는다.",
            "구조/편향은 묶음 조작이며 개별 변수 효과나 통계적 유의성을 입증하지 않는다.",
            "A/C와 B/D는 같은 구조 내 비교, A/B와 C/D는 같은 편향 내 비교다.",
            "각 조건 3회: 실패 포함 재현율과 방향 일관성만 탐색적으로 비교한다.",
            "주요 장면·대표 원문·당시 상태: 각 실행 semantic_review_packet.json 및 fork_points/.",
            "동일 seed의 조건들은 짝지어져 있다. 독립 실행 ID와 고유 seed 수를 함께 보고한다.",
            "비용은 기존 감사 요율 기반 추정이며 청구 확정액이 아니다.",
            "",
            "## 알림·미완료",
            *self.state["alerts"],
        ]
        comparisons = compare_conditions(entries)
        lines += [
            "",
            "## 조건별 정량 현황",
            "",
            "|조건|완주/계획|평균 반려|평균 수정(분)|",
            "|---|---|---|---|",
        ]
        for condition, group in comparisons["conditions"].items():
            m = group["metrics"]
            lines.append(
                f"|{condition}|{group['completed']}/3|"
                f"{m['actual_returns']['mean']}|{m['actual_revision_minutes']['mean']}|"
            )
        lines += [
            "",
            "짝지은 조건 차이와 반복별 원자료: COMPARISONS.json. 미검토 관계 갈등 발생률은 null.",
        ]
        (self.root / "RESULTS.md").write_text("\n".join(lines) + "\n")
        atomic(self.root / "COMPARISONS.json", comparisons)
        atomic(
            self.root / "RESULTS.json",
            {"state": self.state, "runs": entries, "comparisons": comparisons},
        )

    def allowed(self):
        if self.stop.is_set():
            return False
        if datetime.now(KST) >= self.plan.stop_at_kst:
            self.alert("09:00 KST deadline reached; no new work. In-flight requests finish safely.")
            self.stop.set()
            return False
        if shutil.disk_usage(self.root).free < self.plan.minimum_free_bytes:
            self.alert("Disk reserve reached; no further runs.")
            self.stop.set()
            return False
        return True

    def run_job(self, name, cfg, folder, condition=None, seed=None, fork=None, initial=None):
        prior = load(folder / "manifest.json", {})
        if prior.get("status") == "completed":
            m = extract(folder, fork or 0)
            with self.lock:
                self.state["jobs"][name] = {
                    "status": "completed",
                    "condition": condition,
                    "seed": seed,
                    "metrics": m,
                    "skipped_existing": True,
                }
            return True
        if not self.allowed():
            return False
        root = folder.parent if fork is None else folder
        started = time.monotonic()
        with self.lock:
            self.state["jobs"][name] = {"status": "running", "condition": condition, "seed": seed}
            self.publish()

        def observe(loop, events, retrievals):
            if fork is None:
                capture(root, loop)
            else:
                capture(folder, loop)
                atomic(
                    folder / "progress.json",
                    {"tick": loop.tick_now + 1, "start": fork, "end": fork + 96},
                )
                if loop.tick_now == loop.last_tick:
                    atomic(
                        folder / "outcomes.json",
                        measure(loop, initial, fork, list(LEADS), "Q-reconcile", "Q-existing"),
                    )
            with self.lock:
                self.state["jobs"][name]["observed_ticks"] = loop.tick_now + 1 - (fork or 0)
                self.state["updated_at"] = datetime.now(KST).isoformat()
                self.state["observed_tick_progress"] = sum(
                    96 if j.get("status") == "completed" else j.get("observed_ticks", 0)
                    for j in self.state["jobs"].values()
                ) / ((len(self.plan.conditions) * 3 + 60) * 96)
                atomic(self.root / "STATUS.json", self.state)
            # Independent engine-state time series, no judgments, no extra model calls.
            with (folder / "observations.jsonl").open("a") as stream:
                stream.write(
                    json.dumps(
                        {
                            "tick": loop.tick_now,
                            "agents": {
                                a.name: {
                                    "stress": a.state.stress,
                                    "relations": a.snapshot()["state"].get("relations", {}),
                                    "bias": a.snapshot().get("cognitive_context"),
                                }
                                for a in loop.agents
                            },
                            "no_workable": [
                                a.name
                                for a in loop.agents
                                if not loop.env.env_view(a.name).workable
                            ],
                        }
                    )
                    + "\n"
                )

        try:
            resume = folder.exists()
            if resume and not (folder / "paused.json").exists():
                cp = load(folder / "checkpoints/day-999999.json")
                if not cp:
                    raise ValueError("No safe boundary; preserve evidence for manual recovery")
                atomic(
                    folder / "paused.json",
                    {"status": "paused", "tick": cp["tick"], "reason": "safe persisted boundary"},
                )
            kwargs = {}
            if fork is not None:
                kwargs["configure_loop"] = treatment_setup(
                    name.split("/")[-1], fork, "HDS-001", list(LEADS), folder, cfg.backend == "demo"
                )
            result = run_scenario(
                cfg.scenario.id,
                folder,
                backend=cfg.backend,
                allow_repeated=True,
                resolved_config=cfg,
                resume=resume,
                record_tape=False,
                on_tick=observe,
                configure_backend=self.budget.wrap,
                rate_gate=self.rate,
                stop=self.stop,
                flex=True,
                flex_fallback=False,
                max_total_tokens=self.plan.per_run_token_cap,
                **kwargs,
            )
            status = result.get(
                "run_status", load(folder / "manifest.json", {}).get("status", "unknown")
            )
            m = extract(folder, fork or 0) if status == "completed" else {}
            if (
                status == "completed"
                and fork is None
                and not (root / "baseline_gate_review.json").exists()
            ):
                atomic(
                    root / "baseline_gate_review.json",
                    {
                        "status": "pending_public_semantic_review",
                        "eligible_for_intervention": False,
                        "reviewed_by": None,
                        "reviewed_at": None,
                        "critical_state_error_affects_trigger": None,
                        "trigger_utterance_id": None,
                        "trigger_quote": None,
                        "trigger_tick": None,
                        "parties": list(LEADS),
                        "source_run": str(folder),
                    },
                )
            if status == "completed" and self.plan.craft:
                with self.score_lock:
                    self.score(folder)
                public_score = load(folder / "public-scores.json", {})
                if public_score:
                    m["craft_public_metrics"] = public_score["metrics"]
                    atomic(folder / "automatic_metrics.json", m)
            reason = load(folder / "paused.json", {}).get("reason")
        except Exception as exc:
            status = "failed"
            m = {}
            reason = f"{type(exc).__name__}: {str(exc)[:400]}"
            atomic(
                folder.parent / (folder.name + "-failure.json"),
                {"status": status, "reason": reason},
            )
        with self.lock:
            self.state["jobs"][name].update(
                status=status, seconds=time.monotonic() - started, metrics=m, reason=reason
            )
            self.publish()
        return status == "completed"

    def score(self, folder):
        assets = Path.home() / ".convokit/saved-models/craft-wiki-finetuned"
        if not all(
            (assets / n).exists() for n in ("craft_full.tar", "word2index.json", "index2word.json")
        ):
            atomic(
                folder / "craft_observer.json",
                {"status": "unavailable_local_assets", "affects_gate": False},
            )
            return
        try:
            with (folder / "craft_observer.log").open("w") as out:
                r = subprocess.run(
                    [sys.executable, "-m", "conflict_sim.score", "--public-only", str(folder)],
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=180,
                    env=os.environ | {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
                )
            atomic(
                folder / "craft_observer.json",
                {"status": "completed" if r.returncode == 0 else "failed", "affects_gate": False},
            )
        except subprocess.TimeoutExpired:
            atomic(folder / "craft_observer.json", {"status": "timeout", "affects_gate": False})

    def run_set(self, key, jobs):
        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=self.plan.parallel_runs) as pool:
            done = list(pool.map(lambda kw: self.run_job(**kw), jobs))
        with self.lock:
            self.state["sets"][key] = {
                "complete": all(done),
                "seconds": time.monotonic() - started,
                "completed_runs": sum(done),
                "planned_runs": len(jobs),
                "usage_at_end": usage_in(self.root),
                "timing": timing(self.root),
            }
            self.publish()
        if self.budget.reservations:
            self.alert(
                "Unsettled conservative API reservations; stop before next set. "
                "Review charges before resume."
            )
            return False
        return all(done) and self.allowed()

    def run(self):
        groups = [
            [(seed, c) for c in self.plan.conditions[i:] + self.plan.conditions[:i]]
            for i, seed in enumerate(self.plan.seeds)
        ]
        if self.plan.revision == "v16":
            groups = [[(seed, "D") for seed in self.plan.seeds]]
        for repeat, pairs in enumerate(groups):
            jobs = []
            for seed, condition in pairs:
                cfg = build_condition(
                    condition,
                    seed,
                    self.plan.backend,
                    self.plan.per_run_token_cap,
                    self.plan.bias_parameters,
                    self.plan.maintenance_effort_ticks,
                    self.plan.maintenance_due,
                )
                cfg = Config.model_validate(
                    cfg.model_dump()
                    | {
                        k: getattr(self.plan, k)
                        for k in ("model_decide", "model_speak", "model_embed")
                    }
                )
                if self.plan.revision == "v16":
                    from .local_decisions import configure_v16

                    cfg = configure_v16(cfg)
                parent = self.root / "baselines" / f"seed-{seed}-{condition}"
                if not parent.exists():
                    parent.mkdir(parents=True)
                if not (parent / "condition.json").exists():
                    atomic(
                        parent / "condition.json",
                        {
                            "condition": condition,
                            "seed": seed,
                            "config_sha256": digest(cfg.model_dump()),
                        },
                    )
                elif load(parent / "condition.json")["config_sha256"] != digest(cfg.model_dump()):
                    raise ValueError("Frozen configuration mismatch")
                jobs.append(
                    dict(
                        name=f"baseline/{seed}/{condition}",
                        cfg=cfg,
                        folder=parent / "replicate-1",
                        condition=condition,
                        seed=seed,
                    )
                )
            if not self.run_set(f"baseline-{repeat + 1}", jobs):
                return "paused_or_failed"
        gates = []
        for baseline in sorted((self.root / "baselines").iterdir()):
            gate = load(baseline / "baseline_gate_review.json", {})
            if gate.get("status") == "passed_public_relationship_conflict_criterion" and gate.get(
                "eligible_for_intervention"
            ):
                if not gate.get("reviewed_by") or not gate.get("reviewed_at"):
                    self.alert(f"{baseline.name}: passed flag lacks review identity/time; excluded")
                    continue
                gates.append((baseline, gate))
        atomic(
            self.root / "REVIEW_QUEUE.json",
            {
                "completed_baselines": len(self.plan.conditions) * 3,
                "reviewed_eligible_states": len(gates),
                "required_states": 5,
                "independent_source_runs": [str(b) for b, g in gates],
                "note": "pending candidates are not failed or approved; "
                "review each semantic_review_packet.json",
            },
        )
        if len(gates) < 5:
            self.alert(
                f"Only {len(gates)}/5 reviewed eligible starting states; "
                "intervention experiment blocked."
            )
            return "waiting_for_semantic_review"
        cpmod = checkpoint_module()
        for state_index, (baseline, gate) in enumerate(gates[:5]):
            expected = None
            for repeat in range(1, 4):
                trial = (
                    self.root / "interventions" / f"state-{state_index + 1}" / f"repeat-{repeat}"
                )
                if (trial / "fork_provenance.json").exists():
                    provenance = load(trial / "fork_provenance.json")
                    if provenance["trigger"] != gate:
                        raise ValueError("Reviewed gate changed after fork")
                    cfg = Config.model_validate(load(trial / "branches/C0/resolved_config.json"))
                    state = load(trial / "source_state/selected_checkpoint.json")["state"]
                    fork = provenance["fork_next_tick"]
                else:
                    cfg, state, fork, _, _ = cpmod.prepare(baseline, trial, gate)
                cfg = cfg.model_copy(update={"max_total_tokens": self.plan.per_run_token_cap})
                if expected is not None and expected != digest(state):
                    raise ValueError("Repeated initial state/RNG mismatch")
                expected = digest(state)
                jobs = [
                    dict(
                        name=f"intervention/{state_index + 1}/{repeat}/{arm}",
                        cfg=cfg,
                        folder=trial / "branches" / arm,
                        fork=fork,
                        initial=state["agents"],
                    )
                    for arm in ARMS
                ]
                if not self.run_set(f"intervention-{state_index + 1}-{repeat}", jobs):
                    return "paused_or_failed"
        return "completed"


@contextmanager
def family_budget(root, plan):
    if plan.budget_parent is None:
        if plan.revision == "v16" and plan.backend != "demo":
            raise ValueError("v16 must inherit the existing budget")
        yield
        return
    parent = Path(plan.budget_parent).absolute()
    if not parent.is_relative_to(REPO / "runs") or not (parent / "STATUS.json").exists():
        raise ValueError("Budget parent must be an existing local experiment")
    with (parent / ".budget-family.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Budget family is in use") from None
        used = usage_in(parent)["total"] + uncertainty_tokens(parent)
        siblings = []
        for file in parent.parent.glob("*/plan.json"):
            other = load(file, {})
            if file.parent != root and other.get("budget_parent") == str(parent):
                used += usage_in(file.parent)["total"] + uncertainty_tokens(file.parent)
                siblings.append(str(file.parent))
                if load(file.parent / "budget_reservations.json", {}).get("in_flight"):
                    raise ValueError("Sibling has unsettled API reservations")
        if used + plan.aggregate_token_cap > plan.approved_family_token_cap:
            raise ValueError("Inherited budget ceiling would be exceeded")
        atomic(
            root / "budget_lineage.json",
            {
                "parent": str(parent),
                "prior_used_tokens": used,
                "child_cap": plan.aggregate_token_cap,
                "family_cap": plan.approved_family_token_cap,
                "siblings": siblings,
            },
        )
        yield


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["preview", "start", "resume", "status", "stop"])
    p.add_argument("--config", type=Path, default=REPO / "conf/research/overnight_factorial.yaml")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args(argv)
    root = a.output.absolute()
    if a.action == "status":
        print(json.dumps(load(root / "STATUS.json", {}), ensure_ascii=False, indent=2))
        return 0
    if a.action == "stop":
        pid = load(root / "STATUS.json", {}).get("pid")
        if not pid:
            raise ValueError("No owner PID")
        command = subprocess.check_output(["ps", "-p", str(pid), "-o", "command="], text=True)
        if "run_overnight.py" not in command or str(root) not in command:
            raise ValueError("PID does not own this batch")
        os.kill(pid, signal.SIGTERM)
        return 0
    plan = Plan.model_validate(yaml.safe_load(a.config.read_text()))
    if a.action == "preview":
        print(
            json.dumps(
                {
                    "plan": plan.model_dump(mode="json"),
                    "baseline_runs": len(plan.conditions) * 3,
                    "conditional_intervention_runs": 60,
                    "free_bytes": shutil.disk_usage(root.parent).free,
                    "api_calls": 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if plan.backend != "demo" and os.getenv("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid guard required")
    if a.action == "start" and root.exists():
        raise FileExistsError("Choose a fresh output directory")
    if a.action == "resume" and not (root / "plan.json").exists():
        raise FileNotFoundError("No existing plan")
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".batch.lock").open("w") as lock, family_budget(root, plan):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another process owns this batch") from None
        frozen = plan.model_dump(mode="json")
        if a.action == "resume" and load(root / "plan.json") != frozen:
            raise ValueError("Plan changed; new batch required")
        atomic(root / "plan.json", frozen)
        if load(root / "budget_reservations.json", {}).get("in_flight"):
            raise ValueError(
                "Unsettled API reservations; reconcile before resume, never silently discard"
            )
        batch = Batch(root, plan)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda signum, frame: batch.stop.set())

        def watchdog():
            while not batch.stop.wait(2):
                if not batch.allowed():
                    break

        watcher = threading.Thread(target=watchdog, daemon=True)
        watcher.start()
        try:
            batch.state["status"] = batch.run()
        except Exception as exc:
            batch.state.update(status="failed", failure=f"{type(exc).__name__}: {str(exc)[:400]}")
        finally:
            batch.stop.set()
            batch.publish()
        return 0 if batch.state["status"] == "completed" else 2
