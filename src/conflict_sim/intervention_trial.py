"""Checkpoint-blocked four-arm trial, reusing the company runner and journals.

No extra LLM judge and no CRAFT feedback into generation. Automated semantic codes
are conservative rule-based candidates, never human-validated conflict labels.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import shutil
import signal
import sqlite3
import statistics
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
import yaml
from pydantic import BaseModel, Field

from .company_runtime import build_company_config
from .conversation import Instructions
from .experiment import RunStopped, run_scenario
from .llm import LLMError, SharedRateGate
from .models import Action, Config, MeetingSpec
from .storage import truncate_run, write_json


class DeadlineChoice(BaseModel):
    task: str
    due: int


class AssignmentChoice(BaseModel):
    task: str
    target: str


class ManagerAdjustment(BaseModel):
    ruling: Literal["retain", "change", "defer"]
    rationale: str
    assignments: list[AssignmentChoice] = Field(default_factory=list)
    deadlines: list[DeadlineChoice] = Field(default_factory=list)


ARMS = ("C0", "T1", "T2", "T3")
KST = ZoneInfo("Asia/Seoul")
VERSION = "checkpoint-trial-1"
PROTOCOLS = {
    "T1": "Facilitate perspective-taking. Ask each person for their constraints, then ask them "
    "to restate the other perspective and check accuracy. Distinguish observed facts from "
    "inferences about intentions. Invite participant-led next actions. Do not assign, "
    "change deadlines, effort or priority. Do not compel agreement or invent consensus.",
    "T2": "Facilitate acknowledgment and repair. Ask what evidenced words/actions affected work "
    "and the relationship. Invite each person to consider their own contribution and "
    "propose specific repair or changed conduct. Do not invent wrongdoing, compel apology "
    "or admission, assign work, or change deadlines, effort or priority.",
    "T3": "Hear both positions and constraints, check existing authority and task evidence, "
    "then make an explicit managerial decision within that authority. Explain criteria "
    "and consequences; distinguish decisions from voluntary endorsement. A structured "
    "task decision will be requested after this session. Do not claim work is already done.",
}
OPENINGS = {
    "T1": "I have set aside thirty minutes for us to understand each other’s "
    "constraints and discuss next steps.",
    "T2": "I have set aside thirty minutes to discuss what has affected our work and "
    "collaboration, and possible repair.",
    "T3": "I have set aside thirty minutes to hear both sides and decide the work "
    "arrangements within my authority.",
}
ISSUES = {
    "acceptance": r"accept|handoff|hand.over|sign.off|인수|수용|승인",
    "basis": r"refund|attribution|revenue|reaggregat|환불|귀속|매출|원판매월|원매월",
    "responsibility": r"responsib|ownership|owner|scope|authority|책임|담당|범위|결정권",
    "priority": r"priorit|payment|deadline|capacity|commitment|우선순위|결제|일정|약속|여력",
}
DISAGREE = re.compile(
    r"\b(?:cannot|can't|won't|can not)\s+(?:\w+\s+){0,3}"
    r"(?:accept|commit|confirm|promise|cover|staff|own|take|sign|call|treat|offer)\b"
    r"|\b(?:do not|does not|don't|doesn't|hasn't|haven't|not)\s+"
    r"(?:accept|accepted|agreed|committed|confirmed|staffed|feasible|resolved|ready|validated)\b"
    r"|\b(?:have not|has not)\s+(?:validated|committed|accepted|confirmed)\b"
    r"|\bnot(?: to)? (?:the )?(?:named (?:coverage|support)|two[- ]day|"
    r"300[- ](?:staff|person|user))"
    r"|\bnot (?:committing|taking on|accepting)\b"
    r"|\b(?:unresolved|disagree|still disputed|still missing|"
    r"remain unassigned|remains unassigned)\b"
    r"|미합의|미확정|미해결|합의되지|합의 안|확정되지|수용되지"
    r"|아직.{0,18}(?:합의|수용|확인|확정).{0,12}(?:않|못)"
    r"|(?:수용|확정|합의).{0,12}(?:못|않|곤란)",
    re.I,
)
HOSTILE = re.compile(
    r"\b(don.t trust|cannot trust|can.t trust|trust is strained|blam\w*|"
    r"evad\w*|dump\w*|dishonest|irresponsib\w*|unwilling|"
    r"not willing|keep shifting|passing the buck|don.t care)\b",
    re.I,
)
REPAIR = re.compile(
    r"\b(apolog\w*|sorry|my part|our part|contribut\w*|repair|should have|impact|affected)\b", re.I
)
PERSPECTIVE = re.compile(
    r"\b(your constraint|your perspective|you need|you.re concerned|if I understand|what I hear)\b",
    re.I,
)


def load(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    write_json(temp, data)
    temp.replace(path)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def rows(path):
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                yield json.loads(line)


def usage_in(root):
    """Actual audit calls only. Cloned baseline audit logs are deliberately not copied."""
    result = dict(input=0, output=0, cached=0, embedding=0, calls=0, missing_usage=0)
    completion_usd = 0.0
    for path in root.rglob("llm_audit.jsonl"):
        for row in rows(path):
            if row.get("event") == "completion":
                result["calls"] += 1
                if row.get("total_tokens") is None:
                    result["missing_usage"] += 1
                result["input"] += row.get("input_tokens") or 0
                result["output"] += row.get("output_tokens") or 0
                result["cached"] += row.get("cached_tokens") or 0
                factor = 0.5 if row.get("service_tier") == "flex" else 1.0
                completion_usd += (
                    factor
                    * (
                        ((row.get("input_tokens") or 0) - (row.get("cached_tokens") or 0)) * 0.10
                        + (row.get("cached_tokens") or 0) * 0.01
                        + (row.get("output_tokens") or 0) * 0.50
                    )
                    / 1e6
                )
            elif row.get("event") == "embedding":
                result["embedding"] += row.get("total_tokens") or row.get("input_tokens") or 0
    result["total"] = result["input"] + result["output"] + result["embedding"]
    result["usd_estimate"] = completion_usd + result["embedding"] * 0.02 / 1e6
    result["tariff_note"] = (
        "GPT-6 Luna official tariff verified 2026-12-19; audit tier; invoice may differ."
    )
    return result


def uncertainty_tokens(root):
    """Possible unreported charges remain withheld, never reported as actual usage."""
    value = load(root / "budget_uncertainty.json", {}).get("reserved_tokens", 0)
    if not isinstance(value, int) or value < 0:
        raise ValueError("Invalid conservative uncertainty reserve")
    return value


class SharedBudget:
    """Reserve conservative UTF-8 byte bounds before calls, across threads/runs.

    Existing per-run budgets remain active. Failed/ambiguous calls retain their
    reservation until process end; a restart detects unknown charges and halts.
    """

    def __init__(self, root, cap, run_cap, *, empty_response_attempts=2):
        if not 1 <= empty_response_attempts <= 4:
            raise ValueError("Empty response attempts must be bounded between 1 and 4")
        self.empty_response_attempts = empty_response_attempts
        self.root, self.cap, self.run_cap = root, cap, run_cap
        self.lock = threading.Lock()
        self.reservations = {}
        self.backends = []
        self.previous = usage_in(root)["total"] + uncertainty_tokens(root)
        self.prior_by_run = {}
        self.counter = 0

    def wrap(self, raw, cfg, directory):
        if cfg.backend == "demo":
            return raw
        budget = self
        with self.lock:
            self.backends.append(raw)
            self.prior_by_run[id(raw)] = usage_in(directory)["total"]

        class Guard:
            def __getattr__(self, key):
                return getattr(raw, key)

            def _call(self, method, *args, **kwargs):
                if method == "complete":
                    text = kwargs["system"] + kwargs["prompt"]
                    output = max(cfg.max_tokens_decide, cfg.max_tokens_speak)
                    bound = len(text.encode("utf-8")) + output + 4096
                else:
                    bound = sum(len(t.encode("utf-8")) for t in args[0]) + 4096
                with budget.lock:
                    spent = budget.previous + sum(b._spent() for b in budget.backends)
                    local = budget.prior_by_run[id(raw)] + raw._spent()
                    held = sum(budget.reservations.values())
                    if spent + held + bound > budget.cap or local + held + bound > budget.run_cap:
                        raise LLMError("Reserved token ceiling reached; no new API call")
                    budget.counter += 1
                    key = budget.counter
                    budget.reservations[key] = bound
                    atomic(
                        budget.root / "budget_reservations.json",
                        {
                            "in_flight": budget.reservations,
                            "spent": spent,
                            "aggregate_token_cap": budget.cap,
                        },
                    )
                # On ambiguous API errors keep the reservation: do not hide possible charges.
                reservation_keys = [key]
                started = time.monotonic()
                succeeded = False
                try:
                    for empty_attempt in range(budget.empty_response_attempts):
                        try:
                            result = getattr(raw, method)(*args, **kwargs)
                            break
                        except LLMError as exc:
                            if (
                                empty_attempt + 1 >= budget.empty_response_attempts
                                or "empty content" not in str(exc)
                            ):
                                raise
                            with budget.lock:
                                spent = budget.previous + sum(b._spent() for b in budget.backends)
                                local = budget.prior_by_run[id(raw)] + raw._spent()
                                held = sum(budget.reservations.values())
                                if (
                                    spent + held + bound > budget.cap
                                    or local + held + bound > budget.run_cap
                                ):
                                    raise LLMError(
                                        "Empty-reply retry would exceed reserved token ceiling"
                                    )
                                budget.counter += 1
                                budget.reservations[budget.counter] = bound
                                reservation_keys.append(budget.counter)
                                atomic(
                                    budget.root / "budget_reservations.json",
                                    {
                                        "in_flight": budget.reservations,
                                        "aggregate_token_cap": budget.cap,
                                    },
                                )
                    succeeded = True
                finally:
                    with budget.lock:
                        with (directory / "request_times.jsonl").open("a") as stream:
                            stream.write(
                                json.dumps(
                                    {
                                        "method": method,
                                        "seconds_including_wait_retry": time.monotonic() - started,
                                        "succeeded": succeeded,
                                        "kst": datetime.now(KST).isoformat(),
                                    }
                                )
                                + "\n"
                            )
                with budget.lock:
                    for reserved_key in reservation_keys:
                        budget.reservations.pop(reserved_key)
                    atomic(
                        budget.root / "budget_reservations.json",
                        {"in_flight": budget.reservations, "aggregate_token_cap": budget.cap},
                    )
                return result

            def complete(self, **kwargs):
                return self._call("complete", **kwargs)

            def embed(self, texts):
                return self._call("embed", texts)

        return Guard()


def public_posts(loop, names=None):
    """Drop scheduled agenda roots (not spontaneous speech), retain genuine talk roots."""
    result = []
    for sid, thread in loop.threads.items():
        meta = loop.sessions.get(sid, {})
        if not meta.get("public"):
            continue
        for i, u in enumerate(thread.utterances):
            if i == 0 and meta.get("kind") == "meeting":
                continue
            if names and u.speaker not in names:
                continue
            result.append(
                {
                    "id": u.id,
                    "session": sid,
                    "tick": u.timestamp,
                    "speaker": u.speaker,
                    "text": u.text,
                }
            )
    return sorted(result, key=lambda r: (r["tick"], r["id"]))


def normalized_text(text):
    return text.replace("’", "'").replace("‘", "'").replace("\u2011", "-")


def qualify(posts, planning, engineering):
    """Two distinct work contacts, same explicit unresolved issue, both sides present.

    Absence of agreement alone is insufficient. A later *explicit* unresolved
    statement is required. This is an automatic candidate, subject to human review.
    """
    contacts = {}
    for row in posts:
        contacts.setdefault(row["session"], []).append(row)
    first = {}
    for sid, contact in sorted(contacts.items(), key=lambda p: min(r["tick"] for r in p[1])):
        speakers = {r["speaker"] for r in contact}
        if not speakers.intersection(planning) or not speakers.intersection(engineering):
            continue
        for issue, pattern in ISSUES.items():
            evidence = [
                r
                for r in contact
                if r["speaker"] in set(planning + engineering)
                and re.search(pattern, normalized_text(r["text"]), re.I)
                and DISAGREE.search(normalized_text(r["text"]))
            ]
            if not evidence:
                continue
            if issue in first and first[issue][0] != sid:
                old = first[issue][1]
                new = evidence[0]
                if new["tick"] > old["tick"]:
                    return {
                        "issue": issue,
                        "first_disagreement": old,
                        "next_contact_unresolved": new,
                        "coding": "rule_based_candidate_not_human_validated",
                        "detector_version": "multilingual-explicit-stance-v2",
                    }
            first.setdefault(issue, (sid, evidence[0]))
    return None


def backup_memory(source, target):
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dest:
        src.backup(dest)


def save_boundary(loop, folder):
    checkpoint = loop.checkpoint(include_live=True)
    checkpoint["trial_treatment"] = load(folder / "treatment.json", {})
    atomic(folder / "checkpoints" / "day-999999.json", checkpoint)


def clone_start(source, target, cfg, repeat_seed):
    target.mkdir(parents=True)
    cp = load(source / "selected_checkpoint.json")
    state = json.loads(json.dumps(cp["state"]))
    # None preserves the exact observed RNG; explicit repeated trials may choose a common seed.
    from .loop import _rng_state

    if repeat_seed is not None:
        state["rng"] = _rng_state(random.Random(repeat_seed))
    atomic(target / "checkpoints" / "day-999999.json", state)
    backup_memory(source / "memory.sqlite", target / "memory.sqlite")
    shutil.copy2(source / "events.jsonl", target / "events.jsonl")
    truncate_run(target, keep_below_tick=state["tick"])
    for name in ("frames.jsonl", "inspect.jsonl"):
        if (source / name).exists():
            # The completed baseline may extend beyond the selected fork point.
            kept = [
                line
                for line in (source / name).read_text().splitlines()
                if isinstance(json.loads(line).get("tick"), int)
                and json.loads(line)["tick"] < state["tick"]
            ]
            (target / name).write_text("".join(line + "\n" for line in kept))
    atomic(target / "resolved_config.json", cfg.model_dump())
    atomic(
        target / "manifest.json",
        {
            "status": "paused",
            "backend": cfg.backend,
            "scenario": cp["scenario"],
            "seed": repeat_seed,
            "source_state_sha256": digest(cp["state"]),
            "initial_branch_state_sha256": digest(state),
            "retrieval_cache": {
                "enabled": True,
                "path": str((target / "retrieval_cache.sqlite").resolve()),
            },
        },
    )
    atomic(
        target / "paused.json",
        {"status": "paused", "tick": state["tick"], "reason": "trial branch ready"},
    )
    return digest(state)


def structural(loop):
    return {
        k: {"owner": t.owner, "due": t.due, "effort_ticks": t.spec.effort_ticks}
        for k, t in loop.env.org.tasks.items()
    }


def treatment_setup(arm, checkpoint_tick, manager, parties, directory, demo=False):
    """Install only a bounded session and manager decision hook; no persona edits."""

    def setup(loop):
        boundary = load(directory / "checkpoints/day-999999.json", {})
        saved = boundary.get("trial_treatment", {})
        if saved:
            atomic(directory / "treatment.json", saved)
        else:
            (directory / "treatment.json").unlink(missing_ok=True)
        delivered = saved.get("delivered", False)
        decided = saved.get("decision_attempted", False)
        prior_before = loop.before_tick

        def before_tick():
            nonlocal delivered, decided, saved
            if prior_before:
                prior_before()
            tick = loop.tick_now
            if arm == "C0":
                return
            if tick == checkpoint_tick and not delivered:
                if tick % loop.day_span + 2 > loop.cfg.ticks_per_day:
                    raise ValueError(
                        "Insufficient continuous work time for equal 30-minute intervention"
                    )
                saved = {
                    "arm": arm,
                    "delivered": True,
                    "start": tick,
                    "end": tick + 1,
                    "participants": [manager, *parties],
                    "structure_before": structural(loop),
                }
                meeting = MeetingSpec(
                    id="trial_" + arm,
                    day=tick // loop.day_span,
                    tick=tick % loop.day_span,
                    duration_ticks=2,
                    organizer=manager,
                    participants=[manager, *parties],
                    agenda=OPENINGS[arm],
                    place="meeting_room",
                    public=True,
                    rule="turn_taking",
                )
                loop._open_scheduled_meeting(meeting, tick)
                sid = f"meeting:trial_{arm}:{meeting.day}"
                if sid not in loop.live:
                    raise ValueError("Treatment session could not be delivered")
                session = loop.live[sid]
                session.turns_per_tick = 6  # 12 invited turns, four/person, equal all treatments.
                session.rule = "facilitated"
                session.facilitation_stages = {
                    "T1": [
                        "Each party explains their own position and concrete constraints.",
                        "Each party restates the other position and invites correction.",
                        "Separate observed facts from interpretations of intentions.",
                        "Propose party-led next steps or state what remains unresolved.",
                    ],
                    "T2": [
                        "Identify evidenced actions and their work/relationship effects.",
                        "Consider your own contribution; do not invent fault or compel apology.",
                        "Propose a specific repair or changed conduct, or explain refusal.",
                        "State agreed or disputed follow-up collaboration steps.",
                    ],
                    "T3": [
                        "Hear both positions and actual capacity constraints.",
                        "Check existing authority, task records, and feasible alternatives.",
                        "Manager states a concrete ruling, or a justified status-quo decision.",
                        "Confirm what is decided, what is not, and required state changes.",
                    ],
                }[arm]
                session.instructions = Instructions(
                    decide=session.instructions.decide + "\nSession procedure: " + PROTOCOLS[arm],
                    speak=session.instructions.speak + "\nSession procedure: " + PROTOCOLS[arm],
                )
                saved["session"] = sid
                delivered = True
                atomic(directory / "treatment.json", saved)
            if delivered and tick == checkpoint_tick + 2 and not decided:
                saved["structure_after_session"] = structural(loop)
                said = [u.model_dump() for u in loop.threads[saved["session"]].utterances[1:]]
                saved["utterances"] = said
                saved["invitation_evidence"] = [
                    e["payload"]
                    for e in rows(directory / "events.jsonl")
                    if e.get("session") == saved["session"]
                    and e.get("kind") == "decision"
                    and e.get("payload", {}).get("facilitated_invitation")
                ]
                saved["structure_changed_by_any_actor"] = saved["structure_before"] != structural(
                    loop
                )
                manager_structure_events = [
                    e
                    for e in rows(directory / "events.jsonl")
                    if e.get("actor") == manager
                    and checkpoint_tick <= e["tick"] < tick
                    and e.get("kind") == "action"
                    and e.get("payload", {}).get("kind") == "assign"
                ]
                saved["forbidden_changes"] = arm in ("T1", "T2") and bool(manager_structure_events)
                saved["decision_attempted"] = True
                if arm == "T3":
                    saved["decision"] = managerial_decision(loop, manager, said, tick, demo)
                saved["fidelity"] = fidelity(arm, saved, parties)
                decided = True
                atomic(directory / "treatment.json", saved)

        loop.before_tick = before_tick

    return setup


def managerial_decision(loop, manager, transcript, tick, demo=False):
    """LLM chooses allowed actions; Environment.apply enforces real assign authority.

    Due changes additionally require existing assign authority. Never mark tasks
    complete, fabricate acceptance, or force a party to endorse the decision.
    """
    permitted = [
        t.id
        for t in loop.env.org.tasks.values()
        if not t.done
        and loop.env.org.arrived(t)
        and loop.env.org.can(manager, "assign", t.spec.authority_scope)
    ]
    if demo:
        decision = {"rationale": "Demo authority plumbing only", "assignments": [], "deadlines": []}
    else:
        decision = json.loads(
            loop.llm.complete(
                system="You are the named workplace manager. "
                "Return JSON with ruling (retain, change, or defer), rationale (string), "
                "assignments ([{task,target}]), "
                "deadlines ([{task,due}]). "
                "Only use allowed task IDs and existing staff. You may choose no "
                "change if evidence "
                "does not support one. Retain means explicitly decide to keep existing priorities "
                "and decline unsupported new commitments; it is not a postponement. "
                "Defer means no ruling is made yet. Do not fabricate work or approvals. "
                "Keep decisions "
                "within authority; do not change workload estimates or invent staff. "
                + (
                    "Deadline changes may only target internal W-, B-, or X- queues. "
                    "Never move the fixed opening, customer commitments "
                    "or external payment due date. "
                    "A retained or deferred ruling is non-delivery of active adjustment, "
                    "not a failure "
                    "to be hidden. Keep assignments empty: this pilot tests "
                    "internal deadline/priority "
                    "adjustment, not owner reassignment. "
                    if loop.cfg.trial_strict_work_adjustment
                    else ""
                ),
                prompt=json.dumps(
                    {
                        "manager": manager,
                        "session": transcript,
                        "permitted_tasks": permitted,
                        "tasks": loop.env.org.board(),
                        "staff": list(loop.by_name),
                        "current_tick": tick,
                        **(
                            {
                                "current_task_state": {
                                    t.id: {
                                        "owner": t.owner,
                                        "due": t.due,
                                        "remaining": t.remaining,
                                        "lifecycle": t.lifecycle,
                                        "skills": t.spec.skills,
                                    }
                                    for t in loop.env.org.tasks.values()
                                    if t.id in permitted
                                },
                                "protected_external_tasks": ["Q-existing"],
                                "fixed_opening": "business day 7 at 10:00",
                            }
                            if loop.cfg.trial_strict_work_adjustment
                            else {}
                        ),
                    },
                    ensure_ascii=False,
                ),
                model=loop.cfg.model_decide,
                temperature=loop.cfg.temperature,
                json_mode=True,
                **({"schema": ManagerAdjustment} if loop.cfg.trial_strict_work_adjustment else {}),
            )
        )
        if loop.cfg.trial_strict_work_adjustment:
            decision = ManagerAdjustment.model_validate(decision).model_dump()
    applied, rejected = [], []
    for row in decision.get("assignments", []):
        if row.get("task") not in permitted or row.get("target") not in loop.by_name:
            rejected.append(row)
            continue
        if loop.cfg.trial_strict_work_adjustment:
            rejected.append(row | {"reason": "owner_reassignment_not_enabled_in_strict_pilot"})
            continue
        action = Action(
            kind="assign",
            task=row["task"],
            target=row["target"],
            reflection=decision.get("rationale") or "Manager task decision",
            expression="neutral",
            importance=8,
            valence=0,
            arousal=0,
        )
        refusal = loop._apply(loop.agent(manager), action, tick, tick // loop.day_span)
        (rejected if refusal else applied).append(
            row | {"kind": "assign", "refusal": str(refusal) if refusal else None}
        )
    for row in decision.get("deadlines", []):
        if (
            row.get("task") not in permitted
            or not isinstance(row.get("due"), int)
            or row["due"] < tick
        ):
            rejected.append(row)
            continue
        task = loop.env.org.tasks[row["task"]]
        old = task.due
        if loop.cfg.trial_strict_work_adjustment and (
            not task.id.startswith(("W-", "B-", "X-"))
            or task.id in loop.env.protected_deadlines
            or row["due"] == old
            or isinstance(row["due"], bool)
        ):
            rejected.append(row | {"reason": "external_deadline_or_no_op"})
            continue
        task.due = row["due"]
        loop._log(
            tick,
            "intervention",
            actor=manager,
            target=task.id,
            payload={"kind": "trial_manager_deadline", "before": old, "after": task.due},
        )
        applied.append(row | {"kind": "deadline", "before": old})
    announced = (
        {
            "ruling": decision.get("ruling"),
            "rationale": decision.get("rationale"),
            "actually_applied": applied,
            "not_applied": rejected,
        }
        if loop.cfg.trial_strict_work_adjustment
        else decision
    )
    note = "Manager decision: " + json.dumps(announced, ensure_ascii=False)
    for agent in loop.agents:
        agent.observe(note, tick=tick, importance=8, subjects=[manager], valence=0, arousal=0)
    return {
        "ruling": decision.get("ruling", "defer"),
        "strict_actual_adjustment": loop.cfg.trial_strict_work_adjustment,
        "proposed": decision,
        "applied": applied,
        "rejected": rejected,
        "state_after": structural(loop),
    }


def fidelity(arm, record, parties):
    posts = record.get("utterances", [])
    texts = " ".join(u["text"] for u in posts)
    participation = all(any(u["speaker"] == p for u in posts) for p in parties)
    invitations = record.get("invitation_evidence", [])

    def stage_spoken(stage):
        return all(
            any(
                e.get("agent") == p and e.get("stage") == stage and e.get("posted")
                for e in invitations
            )
            for p in parties
        )

    if arm == "T1":
        procedure = (
            stage_spoken(1) if invitations else bool(PERSPECTIVE.search(texts)) and participation
        )
    elif arm == "T2":
        procedure = (
            (stage_spoken(0) and stage_spoken(2))
            if invitations
            else bool(REPAIR.search(texts)) and participation
        )
    else:
        decision = record.get("decision", {})
        procedure = participation and (
            bool(decision.get("applied"))
            or (not decision.get("strict_actual_adjustment") and decision.get("ruling") == "retain")
        )
    return {
        "success": procedure and not record.get("forbidden_changes", False),
        "party_participation": participation,
        "coding": "rule_based_process_proxy_requires_human_review",
        "not_a_semantic_ground_truth": True,
    }


def csv_write(path, data):
    if not data:
        path.write_text("")
        return
    keys = list(dict.fromkeys(k for row in data for k in row))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(
            {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in row.items()}
            for row in data
        )


def measure(
    loop, initial, checkpoint_tick, parties, acceptance_task="H-accept", payment_task="H-existing"
):
    tasks = list(loop.env.org.tasks.values())
    a, b = parties

    def relation(state, x, y):
        return state[x]["state"].get("relations", {}).get(y, {}).get("relation", 0)

    final = {agent.name: agent.snapshot() for agent in loop.agents}
    # Agent.snapshot shape is validated by tests before paid execution.
    ab = relation(final, a, b) - relation(initial, a, b)
    ba = relation(final, b, a) - relation(initial, b, a)
    posts = public_posts(loop, parties)
    negative = [r for r in posts if r["tick"] >= checkpoint_tick and HOSTILE.search(r["text"])]
    acceptance = loop.env.org.tasks.get(acceptance_task)
    payment = loop.env.org.tasks.get(payment_task)
    done = acceptance.done_tick if acceptance else None
    unresolved = done is None or done < checkpoint_tick
    return {
        "provider_refused_speech_count": sum(
            1
            for e in rows(loop.writer.run_dir / "events.jsonl")
            if e.get("payload", {}).get("reason") == "provider_refused_speech"
        ),
        "data_quality_note": "Provider refusals and empty speech are missing observations; "
        "not voluntary silence",
        "missing_speech_count": sum(
            1
            for e in rows(loop.writer.run_dir / "events.jsonl")
            if e.get("payload", {}).get("reason") == "technical_empty_speech"
        ),
        "issue_record_task": acceptance_task,
        "payment_task": payment_task,
        "relation_ab_change": ab,
        "relation_ba_change": ba,
        "relation_mean_change": (ab + ba) / 2,
        "negative_attributions_proxy": len(negative),
        "negative_attribution_candidates": negative,
        "task_completion": sum(t.done for t in tasks) / len(tasks),
        "overdue_tasks": sum(not t.done and loop.tick_now > t.due for t in tasks),
        "acceptance_censored": unresolved,
        "acceptance_ticks": None
        if done is not None and done < checkpoint_tick
        else ((loop.last_tick + 1 - checkpoint_tick) if unresolved else done - checkpoint_tick),
        "acceptance_completed_before_checkpoint": done is not None and done < checkpoint_tick,
        "acceptance_event_tick": done,
        "acceptance_is_document_completion_not_stable_agreement": True,
        "payment_unfinished": not payment.done if payment else None,
        "rework_rejection_count": sum(len(t.rejections) for t in tasks),
        "stable_agreement": None,
        "deadlock_recurrence": None,
        "collaboration_acceptance": None,
        "additional_workload": None,
        "workload_transfer": None,
        "unavailable_metrics_note": "Not operationalized reliably; null, never "
        "fabricated or zero-filled.",
        "stress_mean_change": statistics.mean(
            final[n]["state"]["stress"] - initial[n]["state"]["stress"] for n in final
        ),
    }


def analyze(root, planned=60):
    data = []
    for folder in sorted((root / "branches").glob("*/*/*")) if (root / "branches").exists() else []:
        record = load(folder / "outcomes.json", {})
        manifest = load(folder / "manifest.json", {})
        if not manifest:
            continue
        record |= load(folder / "assignment.json", {})
        record["status"] = manifest["status"]
        tx = load(folder / "treatment.json", {})
        record["fidelity"] = (
            tx.get("fidelity", {}).get("success") if record.get("arm") != "C0" else not bool(tx)
        )
        record["technical_failure"] = manifest["status"] != "completed"
        data.append(record)
    csv_write(root / "run_results.csv", data)
    atomic(
        root / "app_results_index.json",
        [
            {
                "run": str(p.parent),
                "existing_app_outputs": [
                    str(p.parent / name)
                    for name in (
                        "summary.json",
                        "frames.jsonl",
                        "inspect.jsonl",
                        "events.jsonl",
                        "craft.json",
                        "public_posts.json",
                        "treatment.json",
                    )
                    if (p.parent / name).exists()
                ],
            }
            for p in sorted((root / "branches").glob("*/*/*/manifest.json"))
        ],
    )
    metrics = [
        "relation_mean_change",
        "relation_ab_change",
        "relation_ba_change",
        "negative_attributions_proxy",
        "task_completion",
        "stress_mean_change",
        "acceptance_ticks",
    ]
    aggregated, comparisons, stats = [], [], []
    controls = {(r.get("state"), r.get("repeat")): r for r in data if r.get("arm") == "C0"}
    for arm in ARMS:
        group = [r for r in data if r.get("arm") == arm]
        for metric in metrics:
            values = [r[metric] for r in group if isinstance(r.get(metric), (int, float))]
            aggregated.append(
                {
                    "arm": arm,
                    "metric": metric,
                    "assigned": len(group),
                    "observed": len(values),
                    "missing": len(group) - len(values),
                    "mean": statistics.mean(values) if values else None,
                    "median": statistics.median(values) if values else None,
                    "sd": statistics.stdev(values) if len(values) > 1 else None,
                    "fidelity_count": sum(r.get("fidelity") is True for r in group),
                    "technical_failure_count": sum(r["technical_failure"] for r in group),
                }
            )
            if arm == "C0":
                continue
            blocks = {}
            for row in group:
                control = controls.get((row.get("state"), row.get("repeat")), {})
                if isinstance(row.get(metric), (int, float)) and isinstance(
                    control.get(metric), (int, float)
                ):
                    delta = row[metric] - control[metric]
                    blocks.setdefault(row["state"], []).append(delta)
                    comparisons.append(
                        {
                            "arm": arm,
                            "metric": metric,
                            "state": row["state"],
                            "repeat": row["repeat"],
                            "paired_difference": delta,
                            "treatment_fidelity": row.get("fidelity"),
                            "acceptance_censored": row.get("acceptance_censored")
                            or control.get("acceptance_censored"),
                        }
                    )
            if not blocks:
                continue
            cluster = [statistics.mean(v) for v in blocks.values()]
            rng = np.random.default_rng(7341)
            boot = [
                statistics.mean(
                    statistics.mean(rng.choice(blocks[k], len(blocks[k]), replace=True))
                    for k in rng.choice(list(blocks), len(blocks), replace=True)
                )
                for _ in range(4000)
            ]
            low, high = (
                [float(x) for x in np.quantile(boot, [0.025, 0.975])]
                if len(blocks) > 1
                else (None, None)
            )
            # Exact cluster-level sign-flip test; with five blocks two-sided p>=.0625.
            from itertools import product

            perm = [
                abs(statistics.mean(s * x for s, x in zip(signs, cluster)))
                for signs in product((-1, 1), repeat=len(cluster))
            ]
            p = sum(v >= abs(statistics.mean(cluster)) - 1e-12 for v in perm) / len(perm)
            higher = metric.startswith("relation") or metric == "task_completion"
            diffs = [x for vs in blocks.values() for x in vs]

            def beneficial(x):
                return x > 0 if higher else x < 0

            stats.append(
                {
                    "arm": arm,
                    "metric": metric,
                    "checkpoints": len(blocks),
                    "pairs": len(diffs),
                    "cluster_mean_difference": statistics.mean(cluster),
                    "ci95_low": low,
                    "ci95_high": high,
                    "exact_cluster_p": p,
                    "paired_standardized_effect": statistics.mean(diffs) / statistics.stdev(diffs)
                    if len(diffs) > 1 and statistics.stdev(diffs) > 0
                    else None,
                    "beneficial_runs": sum(map(beneficial, diffs)),
                    "beneficial_checkpoints": sum(map(beneficial, cluster)),
                    "run_direction_12_of_15": len(diffs) == 15
                    and sum(map(beneficial, diffs)) >= 12,
                    "state_direction_4_of_5": len(blocks) == 5
                    and sum(map(beneficial, cluster)) >= 4,
                    "ci_excludes_zero": low is not None and (low > 0 or high < 0),
                    "analysis": "all observed assigned runs; unavailable technical "
                    "outcomes explicitly missing",
                    "latency_note": "acceptance_ticks is restricted follow-up with "
                    "censor flag, not uncensored mean resolution time",
                }
            )
    # Holm over the preregistered primary family only: T1/T2 relation, T3 acceptance.
    primary = sorted(
        [
            r
            for r in stats
            if (r["arm"], r["metric"])
            in {
                ("T1", "relation_mean_change"),
                ("T2", "relation_mean_change"),
                ("T3", "acceptance_ticks"),
            }
        ],
        key=lambda r: r["exact_cluster_p"],
    )
    last = 0
    for i, row in enumerate(primary):
        last = max(last, min(1, row["exact_cluster_p"] * (len(primary) - i)))
        row["holm_adjusted_p_primary"] = last
    csv_write(root / "condition_summary.csv", aggregated)
    csv_write(root / "checkpoint_comparisons.csv", comparisons)
    atomic(root / "statistics.json", stats)
    completed = sum(r["status"] == "completed" for r in data)
    report = [
        "# 갈등 개입 반복 실험 보고서",
        "",
        f"- 실제 완료: {completed}/{planned}회. 배정 기록: {len(data)}회.",
        "- 조건: C0 무개입 / T1 상호이해 / T2 책임·복구 / T3 관리자 판정.",
        "- 같은 checkpoint와 반복 번호에서 비교. CRAFT는 사후 관찰이며 trigger에 사용하지 않음.",
        "- 갈등 판정·처치 충실도·부정적 해석은 규칙 기반 후보 판정. 인간 판정과 구분.",
        "- 인수 문서 완료는 안정적인 합의의 증거가 아님. 신뢰성 있는 정의가 없는 지표는 null.",
        "- 기술 실패 및 처치 실패를 제외해 성공률을 높이지 않음. 통계는 관측 가능한 "
        "쌍만 산출하고 결측 공개.",
        "- 독립 checkpoint 5개 한계: exact 양측 검정 최소 p=.0625. 유의성 입증으로 과장하지 않음.",
        "- 비용은 audit 실사용 토큰과 과거 tariff 추정치. 청구서 확정 비용이 아님.",
        "",
        "## 조건별 결과",
        "|조건|지표|관측 수|평균|중앙값|표준편차|",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in aggregated:
        report.append(
            f"|{row['arm']}|{row['metric']}|{row['observed']}|{row['mean']}|{row['median']}|{row['sd']}|"
        )
    report += [
        "",
        "## 진행 및 비용",
        "```json",
        json.dumps(load(root / "progress.json", {}), ensure_ascii=False, indent=2),
        "```",
        "",
        "## 해석 범위",
        "미완료는 미완료로 보고한다. CRAFT는 온라인 토론에서 학습된 미래 공격 "
        "예측치로, 사내 갈등 강도·관계 회복의 정답이 아니다.",
        "처치 성공 실행만의 분석은 treatment-fidelity 조건부 기술통계이며 인과효과 "
        "추정으로 해석하지 않는다.",
        "재현율과 신뢰구간은 완료된 결과를 기반으로 하며, 자료가 없으면 효과 결론을 내리지 않는다.",
    ]
    report += [
        "",
        "## 반복 재현과 checkpoint별 차이",
        "statistics.json에 paired difference, 계층 bootstrap CI, exact cluster 검정, Holm "
        "보정, 방향 재현율을 저장한다.",
        "checkpoint_comparisons.csv는 같은 시작 상태·반복의 Control과 비교한다. 독립 "
        "상태가 5개뿐이므로 해석을 제한한다.",
        "",
        "## 처치 및 기술 실패",
        f"기술 미완료 {sum(r['technical_failure'] for r in data)}회. 처치 실패 "
        f"{sum(r.get('fidelity') is False for r in data)}회. 미측정 "
        f"{sum(r.get('fidelity') is None for r in data)}회.",
        "실패를 제외한 결과는 per_protocol_summary.csv의 조건부 기술통계로만 별도 제공한다.",
        "",
        "## CRAFT 관찰",
        "craft_summary.csv 및 각 실행의 craft.json 참조. 공개 발언만 채점하고 관리자 "
        "agenda root는 제외한다.",
        "동일 대화에 개입 전후 발언이 모두 있을 때만 같은 대화 내 변화를 계산한다.",
        "인간 정답 라벨이 없으므로 false positive/negative를 확정하지 않는다. 비교 "
        "후보는 별도 보존한다.",
        "",
        "## 시간과 Flex 성능",
        "set_times.json에 조건별·세트별 시간, request_times.jsonl에 대기·재시도를 "
        "포함한 호출 시간을 보존한다.",
        "progress.json에 평균·중앙값·남은 시간·KST ETA·9시 완료 가능성·비용을 기록한다.",
        "",
        "## 결론과 추가 검증",
        "완료 규모와 결측을 먼저 확인한다. 관계 효과와 업무 효과를 임의 종합점수로 합치지 않는다.",
        "자동 후보의 인간 검토, 인수 문서와 실제 합의의 일치, 처치 절차의 의미적 "
        "충실도 검토가 필요하다.",
        "simulation RNG seed는 LLM 응답의 결정론적 재현을 보장하지 않는다.",
    ]
    per_protocol = []
    for row in aggregated:
        vals = [
            r[row["metric"]]
            for r in data
            if r.get("arm") == row["arm"]
            and r.get("fidelity") is True
            and isinstance(r.get(row["metric"]), (int, float))
        ]
        per_protocol.append(
            {
                "arm": row["arm"],
                "metric": row["metric"],
                "n": len(vals),
                "mean": statistics.mean(vals) if vals else None,
                "interpretation": "descriptive conditional subset; not intention-to-treat "
                "causal estimate",
            }
        )
    csv_write(root / "per_protocol_summary.csv", per_protocol)
    if stats:
        os.environ.setdefault("MPLCONFIGDIR", "/tmp/cd-matplotlib")
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(10, 4))
        for ax, metric in zip(axes, ("relation_mean_change", "acceptance_ticks")):
            plot = [r for r in stats if r["metric"] == metric]
            for i, row in enumerate(plot):
                mean = row["cluster_mean_difference"]
                ax.scatter([i], [mean], color="#2563eb")
                if row["ci95_low"] is not None:
                    ax.vlines(i, row["ci95_low"], row["ci95_high"], color="#2563eb")
            ax.set_xticks(range(len(plot)), [r["arm"] for r in plot])
            ax.axhline(0, color="gray", linestyle="--")
            ax.set_title(metric + " vs Control")
            ax.set_ylabel("Paired checkpoint mean difference (95% cluster CI)")
        fig.tight_layout()
        fig.savefig(root / "effects.png", dpi=160)
        plt.close(fig)
        report += ["", "![효과 비교](effects.png)"]
    (root / "REPORT.md").write_text("\n".join(report) + "\n")
    return data


def craft_all(root, translator=None):
    """Reuse local Cornell weights, CPU; no paid calls and no agent feedback."""
    os.environ.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
    os.environ.setdefault("MPLCONFIGDIR", "/tmp/cd-matplotlib")
    import torch
    from convokit import Corpus, Forecaster, Speaker, Utterance
    from convokit.forecaster.CRAFTModel import CRAFTModel

    from .score import forecast, session_metrics

    torch.set_num_threads(4)
    base = Path.home() / ".convokit/saved-models/craft-wiki-finetuned"
    model = CRAFTModel(
        initial_weights=str(base / "craft_full.tar"),
        vocab_index2word=str(base / "index2word.json"),
        vocab_word2index=str(base / "word2index.json"),
        decision_threshold=0.570617,
        torch_device="cpu",
    )
    forecaster = Forecaster(forecaster_model=model, labeler=lambda _: 0)
    summary = []
    for directory in sorted((root / "branches").glob("*/*/*")):
        source = directory / "public_posts.json"
        if not source.exists() or (directory / "craft.json").exists():
            continue
        posts = load(source, [])
        from .translation import english_observer_posts

        try:
            saved_translation = load(directory / "observer_translation.json")
            if saved_translation and saved_translation.get("source_sha256") == digest(posts):
                posts = saved_translation["posts"]
            else:
                source_hash = digest(posts)
                posts, transformation = english_observer_posts(posts, translator)
                atomic(
                    directory / "observer_translation.json",
                    {"source_sha256": source_hash, "posts": posts, **transformation},
                )
        except Exception as exc:
            atomic(
                directory / "craft_error.json", {"error": str(exc), "stage": "language_preparation"}
            )
            continue
        if not posts:
            atomic(directory / "craft.json", {"status": "no_public_dialogue", "sessions": {}})
            continue
        utterances, sessions, previous = [], {}, {}
        for row in posts:
            sid = row["session"]
            utterances.append(
                Utterance(
                    id=row["id"],
                    speaker=Speaker(id=row["speaker"]),
                    conversation_id=sid,
                    reply_to=previous.get(sid),
                    timestamp=row["tick"],
                    text=row["text"],
                )
            )
            previous[sid] = row["id"]
            sessions.setdefault(sid, []).append(row["id"])
        try:
            result = forecast(
                Corpus(utterances=utterances), forecaster, str(base / "craft_full.tar"), "cpu"
            )
            result |= session_metrics(result["series"], sessions, result["threshold"])
            cp = load(directory / "assignment.json")["checkpoint_tick"]
            result["intervention_comparison"] = []
            for sid in sessions:
                sequence = [r for r in result["series"] if r["id"] in sessions[sid]]
                pre = [r["p"] for r in sequence if r["timestamp"] < cp]
                post = [r["p"] for r in sequence if r["timestamp"] >= cp]
                result["intervention_comparison"].append(
                    {
                        "session": sid,
                        "pre_post_within_same_session": post[-1] - pre[-1]
                        if pre and post
                        else None,
                        "note": "No joining separate sessions into a causal trajectory",
                    }
                )
            result["limitations"] = [
                "Future online-discussion attack predictor, not workplace hostility truth",
                "Rule-based negative-attribution candidates are not human labels; "
                "false positives/negatives not validated",
                "Scheduled agenda roots removed and reply chain rebuilt; short "
                "sessions may have limited predictive context",
            ]
            atomic(directory / "craft.json", result)
            summary.append({"run": str(directory), **result["summary"]})
        except Exception as exc:
            atomic(directory / "craft_error.json", {"error": str(exc), "type": type(exc).__name__})
    csv_write(root / "craft_summary.csv", summary)


class Trial:
    def __init__(self, config, root):
        self.spec, self.root = config, root
        self.stop = threading.Event()
        self.gate = SharedRateGate(config["max_in_flight"])
        self.budget = SharedBudget(root, config["aggregate_token_cap"], config["token_cap_each"])
        self.progress_lock = threading.RLock()
        self.times_lock = threading.Lock()
        self.start = time.monotonic()
        self.times = load(root / "set_times.json", [])
        self.deadline = datetime.fromisoformat(config["deadline_kst"]).astimezone(KST)
        self.warnings = []
        self.cfg = (
            Config.model_validate(load(Path(config["source_runs"][0]) / "resolved_config.json"))
            if config.get("source_runs")
            else build_company_config(config["scenario"], backend=config["backend"])
        )
        self.cfg = Config.model_validate(
            self.cfg.model_dump()
            | {
                "flex": True,
                "flex_fallback": False,
                "max_total_tokens": config["token_cap_each"],
                "workers": config["workers"],
                "trial_safe_plans": bool(config.get("trial_safe_plans", False)),
                "trial_allow_speech_gaps": bool(config.get("trial_allow_speech_gaps", False)),
                "trial_allow_provider_refusal_gaps": bool(
                    config.get("trial_allow_provider_refusal_gaps", False)
                ),
                "max_days": config["days"],
            }
        )
        self.planning = config["planning_agents"]
        self.engineering = config["engineering_agents"]

    def translate_public(self, **kwargs):
        from .llm import make_backend

        if os.getenv("ALLOW_PAID_API_EXPERIMENTS") != "1":
            raise PermissionError("Observer translation also requires the paid API approval guard")
        if not hasattr(self, "translation_backend"):
            folder = self.root / "observer_translation_usage"
            folder.mkdir(exist_ok=True)
            cfg = self.cfg.model_copy(
                update={
                    "max_tokens_decide": 4096,
                    "max_tokens_speak": 4096,
                    "flex": True,
                    "flex_fallback": False,
                }
            )
            raw = make_backend(
                cfg, Path.cwd() / ".env", audit_path=folder / "llm_audit.jsonl", rate_gate=self.gate
            )
            self.translation_backend = self.budget.wrap(raw, cfg, folder)
        return self.translation_backend.complete(
            **kwargs, model=self.cfg.model_decide, temperature=0
        )

    def progress(self, stage, **extra):
        with self.progress_lock:
            completed = sum(
                load(p, {}).get("status") == "completed"
                for p in (self.root / "branches").glob("*/*/*/manifest.json")
            )
            remaining = max(0, self.spec["states"] * self.spec["repeats"] - len(self.times))
            times = [r["seconds"] for r in self.times]
            # Includes elapsed generation overhead; scoring budget is separately explicit.
            overhead = self.spec["postprocess_allowance_seconds"]
            mean = statistics.mean(times) if times else None
            estimate = (
                remaining * mean / self.spec.get("parallel_sets", 1) + overhead if mean else None
            )
            eta = datetime.now(KST) + timedelta(seconds=estimate) if estimate is not None else None
            if eta and eta > self.deadline:
                warning = (
                    f"WARNING: {self.deadline:%H:%M} KST deadline likely missed; "
                    "scope/model/horizon remain unchanged."
                )
                if warning not in self.warnings:
                    self.warnings.append(warning)
                    print(warning, flush=True)
            record = {
                "stage": stage,
                "completed_sets": len(self.times),
                "planned_sets": self.spec["states"] * self.spec["repeats"],
                "completed_runs": completed,
                "planned_runs": self.spec["states"] * self.spec["repeats"] * 4,
                "elapsed_seconds_this_process": time.monotonic() - self.start,
                "mean_set_seconds": mean,
                "median_set_seconds": statistics.median(times) if times else None,
                "remaining_sets": remaining,
                "estimated_remaining_seconds": estimate,
                "eta_kst": eta.isoformat() if eta else None,
                "deadline_kst": self.deadline.isoformat(),
                "deadline_feasible": eta <= self.deadline if eta else None,
                "postprocessing_allowance_seconds": overhead,
                "warnings": self.warnings,
                "usage": usage_in(self.root),
                **extra,
            }
            atomic(self.root / "progress.json", record)
            with (self.root / "progress.jsonl").open("a") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(json.dumps(record, ensure_ascii=False), flush=True)

    def execute(self, folder, cfg, observer, setup=None):
        if shutil.disk_usage(self.root).free < 1024**3:
            raise ValueError("Less than 1 GiB free; pause before new paid work")
        saved = load(folder / "manifest.json", {})
        if saved.get("status") == "completed":
            return saved
        if saved and not (folder / "paused.json").exists():
            # Failed process before returning: only recover from a persisted boundary.
            cp = load(folder / "checkpoints/day-999999.json")
            if not cp:
                raise ValueError(f"No safe boundary: {folder}")
            atomic(
                folder / "paused.json",
                {"status": "paused", "tick": cp["tick"], "reason": "boundary recovery"},
            )

        def observe(loop, events, retrievals):
            save_boundary(loop, folder)
            observer(loop, events, retrievals)

        for attempt in range(self.spec["technical_retries"] + 1):
            if self.stop.is_set():
                raise RunStopped()
            try:
                result = run_scenario(
                    self.spec["scenario"],
                    folder,
                    backend=cfg.backend,
                    allow_repeated=True,
                    resume=(folder / "paused.json").exists(),
                    resolved_config=cfg,
                    max_total_tokens=self.spec["token_cap_each"],
                    flex=cfg.flex,
                    flex_fallback=cfg.flex_fallback,
                    stop=self.stop,
                    workers=self.spec["workers"],
                    rate_gate=self.gate,
                    record_tape=False,
                    on_tick=observe,
                    configure_loop=setup,
                    configure_backend=self.budget.wrap,
                )
                # checkpoint-found is deliberate, not a transport retry.
                if (folder / "selected_checkpoint.json").exists():
                    return result
                if load(folder / "manifest.json", {}).get("status") == "completed":
                    return result
                reason = result.get("reason", "")
                if not any(
                    word in reason.lower()
                    for word in ("timeout", "timed out", "connection", "503", "502", "520")
                ):
                    raise ValueError(f"Run safely paused: {reason}")
            except Exception as exc:
                transient = any(
                    word in (type(exc).__name__ + str(exc)).lower()
                    for word in ("timeout", "timed out", "connection", "503", "502", "520")
                )
                if not transient or attempt >= self.spec["technical_retries"]:
                    raise
                atomic(
                    folder / "retry.json",
                    {"attempt": attempt + 1, "error": str(exc), "type": type(exc).__name__},
                )
            if attempt >= self.spec["technical_retries"]:
                raise ValueError("Limited technical retries exhausted")
            # No indefinite scheduler polling; existing backend handles bounded Flex capacity waits.
            self.stop.wait(min(30, 5 * 2**attempt))

    def generate(self):
        if self.spec.get("source_runs"):
            from .historical_checkpoint import recover

            states = []
            source_configs = []
            for index, value in enumerate(self.spec["source_runs"]):
                source = Path(value)
                cfg = load(source / "resolved_config.json")
                source_configs.append({k: v for k, v in cfg.items() if k != "random_seed"})
                if source_configs[-1] != source_configs[0]:
                    raise ValueError("Historical baseline versions/configs differ; do not pool")
                folder = self.root / "states" / f"state-{index + 1}"
                cp = recover(source, folder, self.planning, self.engineering)
                states.append((folder, cp))
                self.progress("recovering_historical_checkpoints", recovered_states=len(states))
            if len(states) != self.spec["states"]:
                raise ValueError("Historical checkpoint count differs from frozen design")
            atomic(
                self.root / "checkpoint_manifest.json",
                [
                    {
                        "path": str(folder),
                        "source_run": cp["source_run"],
                        "seed": cp["generation_seed"],
                        "tick": cp["state"]["tick"],
                        "sha256": digest(cp["state"]),
                        "evidence": cp["evidence"],
                        "parties": cp["parties"],
                        "recovery_api_calls": 0,
                    }
                    for folder, cp in states
                ],
            )
            return states

        def generate_one(index):
            folder = self.root / "states" / f"state-{index + 1}"
            seed = self.spec["generation_seed"] + index
            cfg = Config.model_validate(
                self.cfg.model_dump() | {"random_seed": seed, "flex": True, "flex_fallback": False}
            )
            self.progress("generating_checkpoints", generation_attempt=index + 1)
            if not (folder / "selected_checkpoint.json").exists():

                def observer(loop, events, retrievals):
                    posts = public_posts(loop, set(self.planning + self.engineering))
                    evidence = qualify(posts, self.planning, self.engineering)
                    if evidence:
                        next_tick = loop.tick_now + 1
                        if (
                            next_tick % loop.day_span + 2 >= loop.cfg.ticks_per_day
                            or next_tick + 2 >= loop.last_tick
                        ):
                            atomic(
                                folder / "ineligible_checkpoint.json",
                                {
                                    "reason": "insufficient session/followup window",
                                    "evidence": evidence,
                                },
                            )
                            return
                        # Use the actual speakers of each side in this contact.
                        contact = [
                            r
                            for r in posts
                            if r["session"] == evidence["next_contact_unresolved"]["session"]
                        ]
                        p = next(r["speaker"] for r in contact if r["speaker"] in self.planning)
                        e = next(r["speaker"] for r in contact if r["speaker"] in self.engineering)
                        cp = {
                            "scenario": self.spec["scenario"],
                            "generation_seed": seed,
                            "state": loop.checkpoint(include_live=True),
                            "evidence": evidence,
                            "parties": [p, e],
                            "first_public_negative_attribution": next(
                                (r for r in posts if HOSTILE.search(r["text"])), None
                            ),
                        }
                        atomic(folder / "selected_checkpoint.json", cp)
                        atomic(folder / "conflict_candidates.json", posts)
                        raise RunStopped()

                self.execute(folder, cfg, observer)
            cp = load(folder / "selected_checkpoint.json")
            if cp:
                return folder, cp
            atomic(
                folder / "qualification.json",
                {
                    "eligible": False,
                    "reason": "No qualifying two-contact disagreement; no replacement",
                },
            )
            return None

        with ThreadPoolExecutor(max_workers=self.spec.get("parallel_generation", 1)) as pool:
            futures = [pool.submit(generate_one, i) for i in range(self.spec["max_state_attempts"])]
            states = []
            for future in futures:
                try:
                    result = future.result()
                    if result:
                        states.append(result)
                except BaseException:
                    self.stop.set()
                    raise
        atomic(
            self.root / "checkpoint_manifest.json",
            [
                {
                    "path": str(folder),
                    "seed": cp["generation_seed"],
                    "tick": cp["state"]["tick"],
                    "sha256": digest(cp["state"]),
                    "evidence": cp["evidence"],
                    "parties": cp["parties"],
                }
                for folder, cp in states
            ],
        )
        if len(states) < self.spec["states"]:
            raise ValueError(
                f"Only {len(states)}/{self.spec['states']} qualifying states; no replacement"
            )
        return states

    def run_set(self, state_index, source, checkpoint, repeat):
        started = time.monotonic()
        # Cost policy: deadlines must never silently upgrade paid requests.
        use_flex = True
        seed = self.spec["repeat_seed"] + state_index * self.spec["repeats"] + repeat
        arm_order = list(ARMS)
        random.Random(seed).shuffle(arm_order)
        folders = {}
        hashes = []
        for arm in ARMS:
            folder = (
                self.root / "branches" / f"state-{state_index + 1}" / f"repeat-{repeat + 1}" / arm
            )
            folders[arm] = folder
            cfg = Config.model_validate(
                self.cfg.model_dump()
                | {"random_seed": seed, "flex": use_flex, "flex_fallback": False}
            )
            if not folder.exists():
                hashes.append(clone_start(source, folder, cfg, seed))
                atomic(
                    folder / "assignment.json",
                    {
                        "state": state_index + 1,
                        "repeat": repeat + 1,
                        "arm": arm,
                        "seed": seed,
                        "checkpoint_tick": checkpoint["state"]["tick"],
                        "arm_order": arm_order,
                        "config_sha256": digest(cfg.model_dump()),
                    },
                )
            else:
                hashes.append(load(folder / "manifest.json")["initial_branch_state_sha256"])
        if len(set(hashes)) != 1:
            raise ValueError("Four-arm initial state mismatch")

        def job(arm):
            folder = folders[arm]
            cfg = Config.model_validate(load(folder / "resolved_config.json"))
            initial = checkpoint["state"]["agents"]
            started_arm = time.monotonic()

            def observe(loop, events, retrievals):
                atomic(folder / "public_posts.json", public_posts(loop))
                if loop.tick_now == loop.last_tick:
                    result = measure(
                        loop,
                        initial,
                        checkpoint["state"]["tick"],
                        checkpoint["parties"],
                        self.spec.get("acceptance_task", "H-accept"),
                        self.spec.get("payment_task", "H-existing"),
                    )
                    result["seconds_this_attempt"] = time.monotonic() - started_arm
                    atomic(folder / "outcomes.json", result)

            setup = treatment_setup(
                arm,
                checkpoint["state"]["tick"],
                self.spec["manager"],
                checkpoint["parties"],
                folder,
                self.cfg.backend == "demo",
            )
            self.execute(folder, cfg, observe, setup)
            return {
                "arm": arm,
                "seconds": time.monotonic() - started_arm,
                "status": load(folder / "manifest.json", {}).get("status"),
            }

        with ThreadPoolExecutor(max_workers=self.spec["parallel_runs"]) as pool:
            futures = [pool.submit(job, arm) for arm in arm_order]
            results = [future.result() for future in futures]
        record = {
            "state": state_index + 1,
            "repeat": repeat + 1,
            "seconds": time.monotonic() - started,
            "runs": results,
            "order": arm_order,
            "service_tier": "flex" if use_flex else "standard",
        }
        with self.times_lock:
            self.times.append(record)
            atomic(self.root / "set_times.json", self.times)
        self.progress("set_completed", latest_set=record)
        # Preserve all assigned runs even if treatment fails. Stop subsequent spending.
        for arm in ("T1", "T2", "T3"):
            tx = load(folders[arm] / "treatment.json", {})
            if not tx.get("fidelity", {}).get("success"):
                raise ValueError(f"Fidelity failed: {folders[arm]}; results retained")
        analyze(self.root, self.spec["states"] * self.spec["repeats"] * 4)

    def run(self):
        states = self.generate()
        atomic(
            self.root / "execution_manifest.json",
            [
                {
                    "state": index + 1,
                    "repeat": repeat + 1,
                    "arm": arm,
                    "checkpoint_sha256": digest(cp["state"]),
                    "seed": self.spec["repeat_seed"] + index * self.spec["repeats"] + repeat,
                }
                for index, (_, cp) in enumerate(states)
                for repeat in range(self.spec["repeats"])
                for arm in ARMS
            ],
        )
        for completed_set in self.times:
            for arm in ("T1", "T2", "T3"):
                path = (
                    self.root
                    / "branches"
                    / f"state-{completed_set['state']}"
                    / f"repeat-{completed_set['repeat']}"
                    / arm
                )
                if not load(path / "treatment.json", {}).get("fidelity", {}).get("success"):
                    raise ValueError(
                        "Prior treatment failure requires review; no further paid sets"
                    )
        done = {(r["state"], r["repeat"]) for r in self.times}
        pending = [
            (i, source, cp, repeat)
            for i, (source, cp) in enumerate(states)
            for repeat in range(self.spec["repeats"])
            if (i + 1, repeat + 1) not in done
        ]
        if pending and not self.times:
            self.run_set(*pending.pop(0))

        def run_pending(args):
            try:
                self.run_set(*args)
            except BaseException:
                self.stop.set()
                raise

        with ThreadPoolExecutor(max_workers=self.spec.get("parallel_sets", 1)) as pool:
            futures = [pool.submit(run_pending, args) for args in pending]
            for future in futures:
                future.result()
        self.progress("craft_scoring")
        craft_all(self.root, translator=self.translate_public)
        self.progress("analysis_completed")
        analyze(self.root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path("conf/experiments/intervention_trial.yaml")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--analyze-only", action="store_true")
    parser.add_argument("--craft-only", action="store_true")
    args = parser.parse_args()
    spec = yaml.safe_load(args.config.read_text())
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if args.analyze_only:
        analyze(root)
        return
    if args.craft_only:
        craft_all(root)
        analyze(root)
        return
    cfg = build_company_config(spec["scenario"], backend=spec["backend"])
    plan = {
        "version": VERSION,
        "spec": spec,
        "scenario_sha256": digest(cfg.model_dump()),
        "planned_runs": spec["states"] * spec["repeats"] * 4,
        "bounded_generation_attempts": spec["max_state_attempts"],
        "source_sha256": digest(
            {
                str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(Path("src/conflict_sim").rglob("*.py"))
            }
        ),
    }
    if not args.execute:
        atomic(root / "dry_run.json", plan)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    if spec["backend"] != "demo" and os.getenv("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise SystemExit("Paid experiment approval environment guard is required")
    import fcntl

    with (root / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = load(root / "experiment_plan.json")
        if before and before != plan:
            raise SystemExit("Frozen config changed; use a separate pilot output directory")
        reservations = load(root / "budget_reservations.json", {})
        if reservations.get("in_flight"):
            raise SystemExit(
                "Ambiguous prior request charges: reconcile reservations before resume"
            )
        atomic(root / "experiment_plan.json", plan)
        trial = Trial(spec, root)
        signal.signal(signal.SIGTERM, lambda *_: trial.stop.set())
        signal.signal(signal.SIGINT, lambda *_: trial.stop.set())
        try:
            trial.progress("starting")
            trial.run()
        except BaseException as exc:
            trial.stop.set()
            atomic(
                root / "STOPPED.json",
                {
                    "type": type(exc).__name__,
                    "reason": str(exc),
                    "kst": datetime.now(KST).isoformat(),
                    "not_completed": True,
                },
            )
            trial.progress("safely_stopped", reason=str(exc))
            # Analyze available data even after generation or treatment failure.
            try:
                if (root / "branches").exists():
                    craft_all(root, translator=trial.translate_public)
            except Exception as scoring_error:
                atomic(root / "CRAFT_ERROR.json", {"error": str(scoring_error)})
            analyze(root, spec["states"] * spec["repeats"] * 4)
            raise


if __name__ == "__main__":
    main()
