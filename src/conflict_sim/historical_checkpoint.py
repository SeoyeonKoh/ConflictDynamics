"""Recover an exact tick boundary from a historical tape without API access."""

import json
import random
import re
import shutil
import sqlite3
from pathlib import Path

from .agent import Agent
from .company_runtime import apply_initial_relationships
from .environment import Environment
from .loop import Loop
from .models import Config
from .storage import RunWriter
from .tape import Tape, full_tape


class OfflineOnly:
    def complete(self, **kwargs):
        raise RuntimeError("Historical checkpoint recovery forbids API calls")

    def embed(self, texts):
        raise RuntimeError("Historical checkpoint recovery forbids API calls")


def verify_recovery(source, target, cp):
    tick = cp["boundary_tick"]
    original = [
        json.loads(line)
        for line in (source / "events.jsonl").read_text().splitlines()
        if json.loads(line)["tick"] < tick
    ]
    replay = [json.loads(line) for line in (target / "events.jsonl").read_text().splitlines()]
    with sqlite3.connect(f"file:{source / 'memory.sqlite'}?mode=ro", uri=True) as db:
        expected = db.execute(
            "select * from records where created_tick < ? order by id", (tick,)
        ).fetchall()
    with sqlite3.connect(target / "memory.sqlite") as db:
        recovered = db.execute("select * from records order by id").fetchall()
    if original != replay or expected != recovered:
        raise ValueError("Recovered history/memory differs from historical source")
    cp["events_verified_identical"] = True
    cp["memory_verified_identical"] = True
    cp["verified_event_count"] = len(replay)
    cp["verified_memory_records"] = len(recovered)
    return cp


def recover(source: Path, target: Path, planning, engineering):
    from .intervention_trial import atomic, digest, load, public_posts, qualify

    if (target / "selected_checkpoint.json").exists():
        cp = verify_recovery(source, target, load(target / "selected_checkpoint.json"))
        atomic(target / "selected_checkpoint.json", cp)
        return cp
    if not full_tape(source / "tape.sqlite"):
        raise ValueError(f"Historical source lacks a full replay tape: {source}")
    cfg = Config.model_validate(load(source / "resolved_config.json"))
    if cfg.language != "English":
        raise ValueError("Historical CRAFT trial requires English source configuration")
    target.mkdir(parents=True, exist_ok=True)
    if (target / "memory.sqlite").exists():
        raise ValueError("Partial recovery exists; preserve it and use a fresh recovery folder")
    shutil.copy2(source / "tape.sqlite", target / "tape.sqlite")
    # Strict tape replay throughout. Any missing reply/vector raises, with no live backend.
    tape = Tape(
        OfflineOnly(), target / "tape.sqlite", replay_until=cfg.max_days * cfg.ticks_per_day
    )
    agents = [Agent(spec, cfg, tape) for spec in cfg.agents]
    apply_initial_relationships(agents)
    writer = RunWriter(target)
    loop = Loop(
        cfg,
        agents,
        Environment(cfg.environment, cfg.agents),
        tape,
        random.Random(cfg.random_seed),
        writer,
    )
    loop.before_tick = lambda: setattr(tape, "tick", loop.tick_now)
    atomic(target / "resolved_config.json", cfg.model_dump())
    try:
        for tick in range(loop.last_tick - 2):
            loop.run_until(tick)
            posts = public_posts(loop, set(planning + engineering))
            evidence = qualify(posts, planning, engineering)
            if not evidence:
                continue
            start = tick + 1
            # Session is 30 minutes plus a decision application tick; avoid lunch/phase truncation.
            phases = [loop._phase(t) for t in range(start, start + 3)]
            if len(set(phases)) != 1 or phases[0] not in ("morning", "afternoon"):
                continue
            contact = [
                r for r in posts if r["session"] == evidence["next_contact_unresolved"]["session"]
            ]
            parties = [
                next(r["speaker"] for r in contact if r["speaker"] in group)
                for group in (planning, engineering)
            ]
            if any(p["speaker"] in parties and re.search("[가-힣]", p["text"]) for p in posts):
                raise ValueError(
                    "Historical public party dialogue contains Korean; do not score as English"
                )
            # Loop.run_until has already advanced; checkpoint() expects the just-finished tick.
            loop.tick_now -= 1
            state = loop.checkpoint(include_live=True)
            loop.tick_now += 1
            cp = {
                "scenario": cfg.scenario.id,
                "generation_seed": cfg.random_seed,
                "state": state,
                "evidence": evidence,
                "parties": parties,
                "source_run": str(source.resolve()),
                "recovery": "strict_offline_tape_replay",
                "recovery_api_calls": 0,
                "boundary_tick": start,
                "qualifying_evidence_tick": evidence["next_contact_unresolved"]["tick"],
                "language": "English",
                "relationship_conflict_required": False,
                "task_conflict_does_not_prove_personal_hostility": True,
                "source_config_sha256": digest(cfg.model_dump()),
            }
            cp = verify_recovery(source, target, cp)
            atomic(target / "selected_checkpoint.json", cp)
            atomic(target / "checkpoints/day-999999.json", state)
            atomic(target / "conflict_candidates.json", posts)
            atomic(
                target / "manifest.json",
                {
                    "status": "checkpoint_recovered",
                    "seed": cfg.random_seed,
                    "source": str(source),
                    "api_calls": 0,
                    "checkpoint_tick": start,
                    "state_sha256": digest(state),
                },
            )
            return cp
        raise ValueError(f"No eligible work-conflict boundary recovered from {source}")
    finally:
        loop.close()
        if loop.pool:
            loop.pool.shutdown(wait=True, cancel_futures=True)
        writer.close()
        tape.close()
