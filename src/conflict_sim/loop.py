"""The tick loop (plan §1-17): phases, views, actions, sessions, embeddings, end-of-tick writes.

The loop is the only place that touches both `environment/` and `agent/`, the only thing that
creates or ends sessions, and the only writer of events and memory rows — it streams them to the
`TickWriter` once per tick and keeps nothing but the conversations themselves.
"""

import json
import random
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from .agent import Agent
from .conversation import (
    MEETING,
    MESSAGE,
    PRIVATE,
    TALK,
    Participant,
    Session,
    human_instructions,
)
from .environment import Environment
from .llm import LanguageModel
from .models import (
    LUNCH_TICKS,
    Action,
    AllocationOption,
    Config,
    Event,
    MemoryRecord,
    Message,
    Outcome,
    Phase,
    Rejected,
    Thread,
    Unanswered,
    Utterance,
    View,
)
from .usage_audit import audit_context, traced

T = TypeVar("T")


DAY_START_MINUTES, TICK_MINUTES = 9 * 60, 15  # the office day: 09:00, in 15-minute ticks


def _clock(tick_of_day: int) -> str:
    minutes = DAY_START_MINUTES + TICK_MINUTES * tick_of_day
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def phase_of(
    tick: int, ticks_per_day: int, overtime_ticks: int = 0, lunch_start: int | None = None
) -> Phase:
    day_span = ticks_per_day + overtime_ticks
    t = tick % day_span
    if t >= ticks_per_day:
        return "overtime"
    half = ticks_per_day // 2 if lunch_start is None else lunch_start
    if t == 0:
        return "arrival"
    if t < half:
        return "morning"
    if t < half + LUNCH_TICKS:
        return "lunch"
    if t < ticks_per_day - 1:
        return "afternoon"
    return "closing"


class TickWriter(Protocol):
    def write_tick(
        self,
        events: list[Event],
        memory_rows: list[tuple[MemoryRecord, list[float] | None]],
        retrieval_rows: list[dict],
    ) -> None: ...

    def write_checkpoint(self, day: int, data: dict) -> None: ...


@dataclass
class LoopResult:
    days: int
    ticks: int
    stop_reason: str = "max_days"


@dataclass
class Loop:
    cfg: Config
    agents: list[Agent]
    env: Environment
    llm: LanguageModel
    rng: random.Random
    writer: TickWriter
    threads: dict[str, Thread] = field(default_factory=dict)  # every conversation, by id
    sessions: dict[str, dict] = field(default_factory=dict)  # conversation meta, by id
    live: dict[str, Session] = field(default_factory=dict)
    busy: dict[str, str] = field(default_factory=dict)  # agent → live session id
    inbox: dict[str, list[Message]] = field(default_factory=dict)  # readable this tick
    outbox: dict[str, list[Message]] = field(default_factory=dict)  # sent this tick
    outstanding: dict[tuple[str, str], int] = field(default_factory=dict)  # (from, to) → tick
    rejected: dict[str, Rejected] = field(default_factory=dict)
    tick_now: int = 0
    calendar_reviewed: dict[str, int] = field(default_factory=dict)
    before_tick: Callable[[], None] | None = None
    on_tick: Callable | None = None  # (loop, events, retrievals), on the engine thread
    _events: list[Event] = field(default_factory=list, init=False)  # this tick's, until flushed
    _to_summarize: list[str] = field(default_factory=list, init=False)  # reached review/done
    meeting_notes: dict[str, list[str]] = field(default_factory=dict, init=False)  # last meeting
    scheduled_end: dict[str, int] = field(default_factory=dict)
    requests: dict[str, dict] = field(default_factory=dict)
    local_choices: dict[str, dict] = field(default_factory=dict)

    def __post_init__(self):
        self.by_name = {agent.name: agent for agent in self.agents}
        self.env.org.evaluation_season = self.cfg.scenario.evaluation_season
        self.env.org.promotion_slots = self.cfg.scenario.promotion_slots
        # Judgements are independent per agent and run in parallel; applying them is sequential,
        # in config order, so a run is reproducible whatever the thread timing (plan §1-10).
        self.pool = ThreadPoolExecutor(self.cfg.workers) if self.cfg.workers > 1 else None

    def _judge(self, jobs: list[Callable[[], T]], *, warm: bool = False) -> list[T]:
        """The jobs' results in order; in parallel when there is a pool. `warm` runs the first
        job alone before the rest: everyone's prompt opens with the same long prefix, and the
        provider caches it only once a call has finished, so a burst of parallel calls on a cold
        cache all pay full price (the morning plans: 32 of 48 uncached in the C-16 pilot)."""
        if self.pool is None:
            return [job() for job in jobs]
        first = [copy_context().run(jobs[0])] if warm and len(jobs) > 1 else []
        return first + [
            future.result()
            for future in [self.pool.submit(copy_context().run, job) for job in jobs[len(first) :]]
        ]

    def agent(self, name: str) -> Agent:
        return self.by_name[name]

    # --- driving ---

    @property
    def last_tick(self) -> int:
        return (
            self.cfg.end_tick_exclusive
            if self.cfg.end_tick_exclusive is not None
            else self.cfg.max_days * self.day_span
        ) - 1

    @property
    def day_span(self) -> int:
        return self.cfg.ticks_per_day + self.cfg.overtime_ticks_per_day

    def _phase(self, tick: int) -> Phase:
        return phase_of(
            tick,
            self.cfg.ticks_per_day,
            self.cfg.overtime_ticks_per_day,
            self.cfg.weekly_operations.lunch_start_tick if self.cfg.weekly_operations else None,
        )

    def run(self) -> LoopResult:
        self.run_until(self.last_tick)
        return LoopResult(days=self.cfg.max_days, ticks=self.last_tick + 1)

    def run_until(self, last_tick: int) -> None:
        while self.tick_now <= last_tick:
            if self.before_tick is not None:
                self.before_tick()
            self.tick(self.tick_now)
            self.tick_now += 1

    @traced(None)
    def tick(self, tick: int) -> None:
        day, phase = tick // self.day_span, self._phase(tick)
        if tick > 0 and phase != self._phase(tick - 1):
            if self.cfg.weekly_operations:
                for sid in list(self.live):
                    if sid not in self.scheduled_end:
                        self.live[sid].finish(f"phase:{phase}")
                        self._close(sid, tick)
            else:
                self._close_all(tick, f"phase:{phase}")
        for name, messages in self.outbox.items():  # last tick's messages are readable now
            self.inbox.setdefault(name, []).extend(messages)
        self.outbox = {}
        self._request_followups(tick, day)
        self._apply_schedule(tick, day)
        for task_id, change in self.env.advance(tick):
            self._log(tick, "task", actor=task_id, payload={"change": change})
            self._notice(task_id, change, tick)
        if self.cfg.local_decisions_enabled:
            from .local_decisions import decide_local_work

            decide_local_work(self, tick)
        self._record_ignored(tick)
        if phase == "arrival":
            if not self.cfg.weekly_operations:
                self.outstanding = {}  # a new day; yesterday's silences are not today's
            views = [self._view(agent, tick, day, phase) for agent in self.agents]
            plans = self._judge(
                [lambda a=a, v=v: a.plan_day(v, tick) for a, v in zip(self.agents, views)],
                warm=True,
            )
            for agent, items in zip(self.agents, plans):
                plan = {"kind": "plan", "items": [i.text for i in items]}
                self._log(tick, "action", actor=agent.name, payload=plan)
        reserved, calendar_work = self._calendar(tick, day)
        free = [
            agent
            for agent in self.agents
            if agent.name not in self.busy and agent.name not in reserved
        ]
        views = {a.name: self._view(a, tick, day, phase, with_inbox=a in free) for a in self.agents}
        # The rest of the day is re-planned after lunch and when someone's work changed.
        replans = [(a, r) for a in free if (r := a.replan_reason(views[a.name], tick))]
        plans = self._judge(
            [lambda a=a, r=r: a.plan_day(views[a.name], tick, r) for a, r in replans]
        )
        for (agent, reason), items in zip(replans, plans):
            plan = {"kind": "plan", "reason": reason, "items": [i.text for i in items]}
            self._log(tick, "action", actor=agent.name, payload=plan)
        for agent in self.agents:
            agent.perceive(views[agent.name], tick)
        # Everyone's first action uses the same tick-start view. A refused action gets up to two
        # replacements against the updated view; an agent in a session waits, with its inbox kept.
        actions = self._judge([lambda a=a: a.act(views[a.name], tick) for a in free])
        # Talks open first, so whoever is spoken to this tick is known before their own action
        # applies; that action still happens (work at `interrupted_work_rate`). Dropping it made
        # the place in the list decide, and the dropped action was remembered as done
        # (r10_human-v4: a review sent back only in memory kept its task waiting 27 ticks).
        order = sorted(zip(free, actions), key=lambda pair: pair[1].kind not in ("talk", "chat"))
        worked = set(calendar_work)
        for agent, action in order:
            self.inbox[agent.name] = []
            self.rejected.pop(agent.name, None)
            refused = self._apply(agent, action, tick, day)
            for _ in range(2):
                if refused is None:
                    break
                retry_view = self._view(agent, tick, day, phase, with_inbox=False)
                with audit_context(action_retry=True, rejection_attempt=_ + 1):
                    action = agent.act(retry_view, tick)
                self.rejected.pop(agent.name, None)
                refused = self._apply(agent, action, tick, day)
            if self.cfg.weekly_operations and (refused is not None or agent.name in self.busy):
                agent._on_break = False
            if refused is None and action.kind == "work":
                worked.add(agent.name)
        if self.cfg.weekly_operations:
            for name in reserved | set(self.busy):
                self.agent(name)._on_break = False
        self._summarize(tick)
        for sid in list(self.live):
            self._step(sid, tick)
        day_end = (tick + 1) % self.day_span == 0
        if day_end:
            self._close_all(tick, "day_end")
            self.env.office.leave()
        season = self.env.org.evaluation_season
        self._judge(
            [
                lambda a=a: a.end_tick(tick, views[a.name], phase, season, a.name in worked)
                for a in self.agents
            ]
        )
        if phase == "overtime":
            for agent in self.agents:
                workload = sum(
                    task.remaining_ticks
                    for task in views[agent.name].tasks
                    if task.status != "done"
                )
                if workload:
                    self._log(
                        tick,
                        "overtime",
                        actor=agent.name,
                        payload={
                            "workload": workload,
                            "overtime_ticks": agent.state.overtime_ticks,
                        },
                    )
        if day_end:  # leaving work: each looks back on the day (one call each, in parallel)
            self._judge([lambda a=a: a.end_day(tick, views[a.name]) for a in self.agents])
        if self.cfg.experience_protocol:
            from .nightly_design import record_experience

            record_experience(self)
        self._embed()  # after reflections, so every record is written with its vector
        events = list(self._events)
        retrievals = self._flush()
        if day_end:
            self.writer.write_checkpoint(day, self.checkpoint())
        if self.on_tick is not None:
            self.on_tick(self, events, retrievals)

    # --- checkpoints ---

    def viewer_snapshot(self) -> dict:
        """Detached viewer input, assembled on the engine thread at a tick boundary."""
        bubbles = {}  # `session` is membership in a live session; a bubble may outlive one
        lines = []  # every utterance this tick, thread by thread in the order they ran
        for sid, thread in self.threads.items():
            said = [u for u in thread.utterances if u.timestamp == self.tick_now]
            lines += [{"speaker": u.speaker, "text": u.text, "session": sid, "id": u.id}
                      for u in said]  # fmt: skip
            for u in said:
                bubbles[u.speaker] = {"bubble": u.text}
        return {
            "lines": lines,
            "tick": self.tick_now,
            "day": self.tick_now // self.day_span,
            "phase": self._phase(self.tick_now),
            "agents": [
                {
                    "id": a.name,
                    "dept": a.spec.department,
                    "place": self.env.office.location[a.name],
                    "state": a.state.snapshot(),
                    "reflection": a.memory.reflections(5),
                    "session": self.busy.get(a.name),
                    # The day plan as the viewer's schedule tab shows it.
                    "plan": [
                        {"kind": i.kind, "until": i.until, "text": i.text}
                        | {k: v for k in ("target", "place", "task") if (v := getattr(i, k))}
                        for i in a.plan
                    ],
                    **bubbles.get(a.name, {}),
                }
                for a in self.agents
            ],
            "sessions": [
                {
                    "id": sid,
                    "kind": s.kind,
                    "place": self.sessions[sid]["place"],
                    "participants": [p.agent.name for p in s.participants],
                }
                for sid, s in self.live.items()
            ],
            "tasks": [
                {
                    "id": t.id,
                    "title": t.spec.description,
                    "owner": t.owner,
                    "progress": t.progress,
                    "due": t.due,
                    "status": t.status,
                    "blocked_by": [d.id for d in self.env.org.unfinished_prerequisites(t)],
                    "group": t.spec.group,
                    "depends_on": list(t.spec.depends_on),
                    "cross": t.spec.cross,
                    "lifecycle": t.lifecycle,
                    "deliverable": t.spec.deliverable,  # the document's expected form, if any
                    "criteria": t.spec.criteria,
                    "record": self.env.org.record(t),  # the evidence, for the viewer's Tasks tab
                }
                for t in self.env.org.tasks.values()
                if self.env.org.arrived(t)
            ],
            "resources": [
                {
                    "id": p.id,
                    "holders": self.env.office.occupants(p.id),
                    "capacity": self.env.office.capacity[p.id],
                }
                for p in self.cfg.environment.office.places
                if p.capacity is not None
            ],
        }

    def checkpoint(self, *, include_live: bool = False) -> dict:
        """Everything needed to continue from the next tick; taken at a day end, so no session is
        live. Memory records and vectors are already in `memory.sqlite`."""
        return {
            "tick": self.tick_now + 1,
            "rng": _rng_state(self.rng),
            "env": self.env.snapshot(),
            "agents": {agent.name: agent.snapshot() for agent in self.agents},
            "threads": {
                sid: [u.model_dump() for u in t.utterances] for sid, t in self.threads.items()
            },
            "sessions": self.sessions,
            "live": {
                sid: {
                    "kind": s.kind,
                    "participants": [[p.agent.name, p.last_seen] for p in s.participants],
                    "instructions": {
                        "decide": s.instructions.decide,
                        "speak": s.instructions.speak,
                    },
                    "rule": s.rule,
                    "turns_per_tick": s.turns_per_tick,
                    "max_utterances": s.max_utterances,
                    "decisions": s.decisions,
                    "ticks": s.ticks,
                    "finished": s.finished,
                    "keep_open": s.keep_open,
                    "public_override": s.public_override,
                    "turn_cursor": s.turn_cursor,
                    "seed_count": s.seed_count,
                    "facilitation_stages": list(s.facilitation_stages),
                }
                for sid, s in self.live.items()
            }
            if include_live
            else {},
            "busy": dict(self.busy) if include_live else {},
            "meeting_notes": dict(self.meeting_notes),
            **(
                {"calendar_reviewed": dict(self.calendar_reviewed)}
                if self.calendar_reviewed
                else {}
            ),
            "inbox": {n: [m.model_dump() for m in ms] for n, ms in self.inbox.items()},
            "outbox": {n: [m.model_dump() for m in ms] for n, ms in self.outbox.items()},
            "outstanding": [[a, b, t] for (a, b), t in self.outstanding.items()],
            "rejected": {n: r.model_dump() for n, r in self.rejected.items()},
            "scheduled_end": dict(self.scheduled_end),
            **({"requests": self.requests} if self.cfg.weekly_operations else {}),
            **(
                {"local_choices": dict(self.local_choices)}
                if self.cfg.local_decisions_enabled
                else {}
            ),
        }

    def restore(self, data: dict, memory: dict[str, tuple[list[MemoryRecord], dict]]) -> None:
        """Continue from a checkpoint; `memory` is `storage.read_memory`'s per-agent records."""
        self.tick_now = data["tick"]
        self.calendar_reviewed = dict(data.get("calendar_reviewed", {}))
        self.rng.setstate(_rng_state_from(data["rng"]))
        self.env.restore(data["env"])
        for agent in self.agents:
            records, vectors = memory.get(agent.name, ([], {}))
            agent.restore(data["agents"][agent.name], records, vectors)
        self.threads = {
            sid: Thread([Utterance.model_validate(u) for u in rows])
            for sid, rows in data["threads"].items()
        }
        self.sessions = data["sessions"]
        self.inbox = {n: [Message.model_validate(m) for m in ms] for n, ms in data["inbox"].items()}
        self.outbox = {
            n: [Message.model_validate(m) for m in ms] for n, ms in data["outbox"].items()
        }
        self.outstanding = {(a, b): t for a, b, t in data["outstanding"]}
        self.rejected = {n: Rejected.model_validate(r) for n, r in data["rejected"].items()}
        self.scheduled_end = dict(data.get("scheduled_end", {}))
        self.requests = dict(data.get("requests", {}))
        self.local_choices = dict(data.get("local_choices", {}))
        self.meeting_notes = dict(data.get("meeting_notes", {}))
        self.live = {}
        self.busy = dict(data.get("busy", {}))
        from .conversation import Instructions

        for sid, saved in data.get("live", {}).items():
            row = dict(saved)
            participants = [Participant(self.agent(n), seen) for n, seen in row.pop("participants")]
            seed_count = row.pop("seed_count")
            row["instructions"] = Instructions(**row["instructions"])
            session = Session(
                id=sid,
                participants=participants,
                thread=self.threads[sid],
                rng=self.rng,
                pool=self.pool,
                **row,
            )
            session.seed_count = seed_count
            self.live[sid] = session

    def close(self) -> None:
        """Stop the judgement threads; in-flight jobs are abandoned, queued ones cancelled."""
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)

    # --- views and actions ---

    def _view(
        self, agent: Agent, tick: int, day: int, phase: Phase, with_inbox: bool = True
    ) -> View:
        env = self.env.env_view(agent.name)
        allocation_options = []
        if self.cfg.received_allocation_actions:
            for r in agent._task_receipts.values():
                tid = r.get("task")
                observed_at = r.get("status_as_of_tick", r.get("tick"))
                task = self.env.org.tasks.get(tid)
                if (
                    task is not None
                    and observed_at is not None
                    and observed_at <= tick
                    and not r.get("completed")
                    and r.get("lifecycle") not in ("done", "review")
                    and self.env.org.can(agent.name, "assign", task.spec.authority_scope)
                ):
                    allocation_options.append(
                        AllocationOption(
                            task=tid,
                            observed_owner=r.get("owner"),
                            as_of_tick=observed_at,
                            observed_lifecycle=r.get("lifecycle", "unknown"),
                        )
                    )
            for pid, p in agent._allocation_proposals.items():
                task = self.env.org.tasks.get(p["task"])
                if (
                    not p.get("resolution")
                    and task is not None
                    and self.env.org.can(agent.name, "assign", task.spec.authority_scope)
                ):
                    allocation_options = [o for o in allocation_options if o.task != p["task"]]
                    allocation_options.append(
                        AllocationOption(
                            task=p["task"],
                            observed_owner=p["observed_owner"],
                            as_of_tick=p["tick"],
                            observed_lifecycle=p["observed_lifecycle"],
                            proposal_id=pid,
                            proposed_owner=p["proposed_owner"],
                        )
                    )
        proposable_tasks = []
        if self.cfg.received_allocation_actions:
            proposable_tasks = [
                t.id
                for t in env.tasks
                if t.role in ("owner", "contributor", "helper")
                and t.lifecycle not in ("done", "review")
            ]
            proposable_tasks += [
                r["task"]
                for r in agent._task_receipts.values()
                if r.get("owner")
                and self.env.org.manager.get(r["owner"]) == agent.name
                and not r.get("completed")
                and r.get("lifecycle") not in ("done", "review")
            ]
        # Shown once, the tick the silence reaches `no_reply_ticks`, like the demo's blocked rule.
        unanswered = [
            Unanswered(to=to, since_tick=since)
            for (sender, to), since in self.outstanding.items()
            if sender == agent.name and self.env._waited(since, tick) == self.cfg.no_reply_ticks
            if not self.cfg.weekly_operations or self.env._waited(tick - 1, tick) > 0
        ]
        return View(
            agent=agent.name,
            day=day,
            tick=tick,
            phase=phase,
            place=env.place,
            places=env.places,
            present={other: self.agent(other).state.expression for other in env.present},
            tasks=list(env.tasks),
            allocation_options=allocation_options,
            proposable_tasks=list(dict.fromkeys(proposable_tasks)),
            blocked=list(env.blocked),
            help_wanted=list(env.help_wanted),
            workable=list(env.workable),
            task_board=list(env.task_board),
            # Only someone with work to hand out gets the transcript (it is long).
            last_meeting=(
                self.meeting_notes.get(agent.name, [])
                if any(t.role == "assigner" for t in env.tasks) or allocation_options
                else []
            ),
            resources=env.resources,
            inbox=list(self.inbox.get(agent.name, [])) if with_inbox else [],
            unanswered=unanswered,
            rejected=self.rejected.get(agent.name),
            clock=_clock(tick % self.day_span),
            stress=agent.state.stress,
            mood=agent.state.mood,
        )

    def _apply(self, agent: Agent, action: Action, tick: int, day: int) -> Rejected | None:
        name = agent.name
        if self.cfg.weekly_operations:
            self.env.unavailable |= set(self.busy)
        self._log(tick, "action", actor=name, target=action.target, payload=action.model_dump())
        refused_agent = returned = None
        if action.kind == "reject" and action.task in self.env.org.tasks:
            task = self.env.org.tasks[action.task]
            refused_agent = task.request or (task.owner if task.lifecycle == "review" else None)
            if task.request is None and task.lifecycle == "review":
                returned = (task.id, action.text)
        previous_workers = set()
        previous_owner = None
        if (
            self.cfg.received_allocation_actions
            and action.kind == "assign"
            and action.task in self.env.org.tasks
        ):
            before = self.env.org.tasks[action.task]
            previous_workers = set(before.workers)
            previous_owner = before.owner
        rate = agent.work_rate()
        if action.kind == "work" and name in self.busy:  # spoken to while at it
            rate *= self.cfg.interrupted_work_rate
        refused = self.env.apply(name, action, tick, rate)
        if refused is None and action.kind in ("talk", "chat"):
            refused = self._open_session(agent, action, tick, day)
        if refused is not None:
            self.rejected[name] = refused
            self._log(tick, "rejected", actor=name, payload={"reason": refused.reason})
            return refused
        if action.kind in ("message", "gossip", "report"):
            self._send(agent, action, tick, day)
        for task_id, change in self.env.org.drain_changes():
            self._log(tick, "task", actor=task_id, payload={"change": change})
            self._notice(task_id, change, tick)
            if change in ("review", "done"):
                self._to_summarize.append(task_id)
        if self.cfg.received_allocation_actions and action.kind == "propose_allocation":
            task = self.env.org.tasks[action.task]
            pid = f"allocation-proposal:{tick}:{name}:{task.id}"
            proposal = {
                "id": pid,
                "by": name,
                "tick": tick,
                "task": task.id,
                "observed_owner": task.owner,
                "observed_lifecycle": task.lifecycle,
                "proposed_owner": action.target,
                "reason": action.text,
                "resolution": None,
            }
            receivers = {name, action.target, self.cfg.allocation_authority}
            for receiver in receivers & self.by_name.keys():
                self.agent(receiver)._allocation_proposals[pid] = dict(proposal)
                self.agent(receiver).observe(
                    "Allocation proposal; not an assignment: " + json.dumps(proposal),
                    tick=tick,
                    type="observation",
                    importance=7,
                    subjects=[name],
                    valence=0,
                    arousal=0,
                )
            self._log(
                tick, "allocation_proposal", actor=name, target=action.target, payload=proposal
            )
        if self.cfg.received_allocation_actions and action.kind == "assign":
            stakeholders = set(previous_workers)
            linked = []
            for observer in self.agents:
                for pid, p in observer._allocation_proposals.items():
                    if p["task"] == action.task and not p.get("resolution"):
                        p["resolution"] = {"by": name, "owner": action.target, "tick": tick}
                        stakeholders.add(observer.name)
                        linked.append(pid)
            self._task_receipt(action.task, tick, extra_recipients=stakeholders)
            self._log(
                tick,
                "allocation",
                actor=name,
                target=action.target,
                payload={
                    "task": action.task,
                    "previous_owner": previous_owner,
                    "proposal_ids": sorted(set(linked)),
                    "accepted_owner": self.env.org.tasks[action.task].owner,
                    "proposal": action.model_dump(),
                    "source": "accepted Environment.apply assign action; not spoken consent",
                },
            )
        if (
            self.cfg.task_cost_evidence_enabled
            and action.kind == "work"
            and action.task in self.env.org.tasks
            and self.env.org.tasks[action.task].spec.track_revision_cost
        ):
            self._task_receipt(action.task, tick)
        if action.kind == "evaluate":
            self._log(
                tick,
                "evaluation",
                actor=name,
                target=action.target,
                payload={"rating": action.rating, "note": action.text},
            )
            self.agent(action.target).receive_evaluation(name, action.rating, action.text, tick)
        if refused_agent is not None and refused_agent != name:
            outcome = Outcome(
                session_id=f"action:{tick}:{name}",
                public=False,
                refused=[name],
            )
            for row in self.agent(refused_agent).apply_outcome(outcome, tick, returned):
                self._log(
                    tick,
                    "outcome",
                    actor=refused_agent,
                    target=row["b"],
                    session=outcome.session_id,
                    payload=row | {"refused": True},
                )
        if self.cfg.weekly_operations:
            from .operations import preparation

            activity = (
                "preparation"
                if preparation(action)
                else ("break" if action.kind == "rest" else action.kind)
            )
            if name in self.busy and activity == "break":
                activity = "interrupted"
            self._log(
                tick,
                "action",
                actor=name,
                payload={
                    "kind": "accepted_activity",
                    "activity": activity,
                    "task": action.task,
                },
            )
        return None

    def _task_receipt(self, task_id: str, tick: int, extra_recipients=None) -> None:
        if not self.cfg.task_receipts_enabled:
            return
        task = self.env.org.tasks[task_id]
        recipients = (
            set(task.workers)
            | set(task.spec.reviewers)
            | set(task.spec.handoff_to)
            | set(extra_recipients or [])
        )
        if task.owner in self.env.org.manager:
            recipients.add(self.env.org.manager[task.owner])
        recipients |= {
            later.owner
            for later in self.env.org.tasks.values()
            if task_id in later.spec.depends_on and self.env.org.arrived(later)
        }
        receipt = {
            "task": task.id,
            "owner": task.owner,
            "tick": tick,
            "lifecycle": task.lifecycle,
            "approved_by": task.approved_by,
            "summary": task.summary,
            "review_round": task.review_round,
            "rejections": json.loads(json.dumps(task.rejections)),
            "meaning": (
                "Document available/review status only; "
                "not staffing, performance proof or customer acceptance."
            ),
        }
        if self.cfg.cognitive_bias and task.approval_note:
            receipt["approval_note"] = task.approval_note
        if self.cfg.task_cost_evidence_enabled and task.spec.track_revision_cost:
            receipt.update(
                document_available=task.document is not None,
                actual_work_ticks=sum(task.worked_by.values()),
                actual_revision_work_ticks=sum(
                    row.get("actual_revision_work_ticks", 0) for row in task.rejections
                ),
                minutes_per_tick=15,
                record_source="accepted engine work ticks, not proposals or allocation changes",
                meaning="Revision consumes real work time even without staffing/ownership changes. "
                "A justified return may be legitimate; "
                "cost alone does not imply blame or bad intent.",
            )
        if self.cfg.person_attribution_context and task.spec.track_revision_cost:
            receipt["meaning"] = (
                "Accepted work and review facts; distinguish requester, assigned worker and "
                "actual performer. Intent and interpersonal meaning remain for the observer "
                "to assess from this and other received evidence."
            )
        if self.cfg.cost_attribution_grounding:
            by = {}
            for rejection in task.rejections:
                for person, count in rejection.get("actual_revision_work_by", {}).items():
                    by[person] = by.get(person, 0) + count
            receipt.update(
                actual_work_by=dict(task.worked_by),
                actual_revision_work_by=by,
                unattributed_revision_ticks=max(
                    0, receipt.get("actual_revision_work_ticks", 0) - sum(by.values())
                ),
            )
            if task.activation:
                receipt["activation"] = dict(task.activation)
        if self.cfg.decision_scope_grounding:
            receipt.update(
                status_as_of_tick=tick,
                effort_estimate_ticks=task.spec.effort_ticks,
                accepted_work_ticks=sum(task.worked_by.values()),
                completed=task.done,
                scope=task.spec.description,
                actual_work_by=dict(task.worked_by),
            )
        if self.cfg.operational_decision_context:
            receipt["artifact_type"] = task.spec.artifact_type
            receipt["approval_scope"] = (
                "proposal document only; no staffing, measurement or customer consent"
                if task.spec.artifact_type == "proposal"
                else "recorded task scope only"
            )
        if self.cfg.received_allocation_actions and task.allocation_history:
            receipt["allocation_history"] = json.loads(json.dumps(task.allocation_history))
            receipt["allocation_boundary"] = (
                "Actual allocation decisions, separate from task activation and performed work. "
                "Work before a transition is not attributed to the new allocator. "
                "An internal assignment is not worker consent, measured performance "
                "or support coverage."
            )
        for name in sorted(n for n in recipients if n in self.env.org.agents):
            self.agent(name).receive_task_receipt(receipt)
        self._log(
            tick,
            "task",
            actor=task.id,
            payload={
                "change": "workflow_receipt",
                "recipients": sorted(n for n in recipients if n in self.env.org.agents),
                **receipt,
            },
        )

    def _notice(self, task_id: str, change: str, tick: int) -> None:
        """A finished task's team lets those working on the tasks after it know."""
        if change == "arrived" and self.cfg.workflow_receipt_catchup:
            for dependency in self.env.org.tasks[task_id].spec.depends_on:
                if self.env.org.tasks[dependency].document is not None:
                    self._task_receipt(dependency, tick)
        if change in ("approved", "revision"):
            self._task_receipt(task_id, tick)
        if change not in ("done", "approved"):
            return
        for task in self.env.org.tasks.values():
            if task_id in task.spec.depends_on:
                for name in task.workers:
                    self.agent(name).notice_done(task.id, task_id, tick)

    def _record_post(self, agent: Agent, action: Action, sid: str, tick: int) -> None:
        agent.observe(
            f"I said to {action.target or 'the room'}: {action.text}",
            tick=tick,
            importance=action.importance,
            valence=action.valence,
            arousal=action.arousal,
            subjects=[action.target] if action.target else [],
            session_id=sid,
        )

    def _record_ignored(self, tick: int) -> None:
        """Turn an expired unanswered request into an observable structural outcome once."""
        if self.cfg.weekly_operations and self.env._waited(tick - 1, tick) == 0:
            return
        for (sender, target), since in sorted(self.outstanding.items()):
            if self.env._waited(since, tick) != self.cfg.no_reply_ticks:
                continue
            outcome = Outcome(
                session_id=f"ignored:{sender}:{target}:{since}",
                public=False,
                ignored=[target],
            )
            for row in self.agent(sender).apply_outcome(outcome, tick):
                self._log(
                    tick,
                    "outcome",
                    actor=sender,
                    target=target,
                    session=outcome.session_id,
                    payload=row | {"ignored": True},
                )

    def _request_followups(self, tick: int, day: int) -> None:
        if not self.cfg.weekly_operations:
            return
        # Exactly once at each working-time threshold; no extra judgement calls.
        for key, request in list(self.requests.items()):
            sender, target = key.split(">")
            elapsed = self.env._waited(request["since"], tick)
            context = request.get("text", "진행 확인")
            who = self.agent(sender).spec.display_name or sender
            whom = self.agent(target).spec.display_name or target
            if elapsed >= 32 and not request["escalated"]:
                request["escalated"] = True
                lead = self.env.org.manager[sender] or sender
                other_lead = self.env.org.manager[target] or target
                pairs = [(sender, lead), (lead, other_lead)]
                for source, dest in pairs:
                    if source == dest:
                        continue
                    action = Action(
                        kind="message",
                        target=dest,
                        text=f"{who}이 {whom}에게 확인한 사항: {context}. "
                        "하루 동안 답이 없어 리드 간 확인을 요청합니다.",
                        expression="neutral",
                        reflection="Unanswered work escalation",
                        importance=5,
                        valence=0,
                        arousal=0,
                    )
                    self._apply(self.agent(source), action, tick, day)
                self._log(
                    tick,
                    "intervention",
                    actor=sender,
                    target=target,
                    payload={"kind": "unanswered_escalation", "working_ticks": elapsed},
                )
            elif elapsed >= 16 and not request["reminded"]:
                request["reminded"] = True
                action = Action(
                    kind="message",
                    target=target,
                    text=f"{context} 반 근무일이 지나 한 번 더 확인합니다. 답변 부탁드립니다.",
                    expression="neutral",
                    reflection="One work-status reminder",
                    importance=3,
                    valence=0,
                    arousal=0,
                )
                self._apply(self.agent(sender), action, tick, day)
                self._log(
                    tick,
                    "intervention",
                    actor=sender,
                    target=target,
                    payload={"kind": "unanswered_reminder", "working_ticks": elapsed},
                )

    def _calendar(self, tick: int, day: int) -> tuple[set[str], set[str]]:
        policy = self.cfg.weekly_operations
        if policy is None:
            return set(), set()
        from .operations import active_blocks

        blocks = active_blocks(policy, day, tick % self.day_span)
        eligible = []
        for block in blocks:
            if block.task and (block.release_when_unavailable or block.kind == "task_review"):
                task = self.env.org.tasks[block.task]
                if block.kind == "task_review":
                    key = f"{day}:{block.id}:{task.id}"
                    ready = (
                        task.lifecycle == "review"
                        and block.participants[0] in self.env.org.signers(task)
                        and self.calendar_reviewed.get(key) != task.review_round
                    )
                else:
                    ready = (
                        self.env.org.arrived(task)
                        and not task.done
                        and task.lifecycle != "review"
                        and not self.env.org.unfinished_prerequisites(task, tick)
                    )
                if not ready:
                    self._log(
                        tick,
                        "task",
                        actor=task.id,
                        payload={
                            "change": "calendar_slot_released",
                            "block": block.id,
                            "reason": "not_ready_or_already_reviewed",
                            "participants": block.participants,
                        },
                    )
                    continue
            eligible.append(block)
        blocks = eligible
        reserved = {n for b in blocks for n in b.participants}
        self.env.unavailable = reserved
        worked = set()
        for sid in {self.busy[n] for n in reserved if n in self.busy}:
            self.live[sid].finish("calendar")
            self._close(sid, tick)
        for b in blocks:
            for name in b.participants:
                # External attendees are absent from their desk; executives are not agents.
                if b.kind == "external_meeting":
                    self.env.office.location[name] = "lobby"
                self._log(
                    tick,
                    "action",
                    actor=name,
                    payload={
                        "kind": "calendar",
                        "activity": b.kind,
                        "id": b.id,
                        "text": b.text,
                    },
                )
                if b.task:
                    task = self.env.org.tasks[b.task]
                    if b.release_when_unavailable or b.kind == "task_review":
                        location = self.env.office.location.get(name)
                        if location not in ("office", "desk", "focus_room"):
                            self._apply(
                                self.agent(name),
                                Action(
                                    kind="move",
                                    place="office",
                                    expression="neutral",
                                    reflection=b.text,
                                    importance=3,
                                    valence=0,
                                    arousal=0,
                                ),
                                tick,
                                day,
                            )
                            continue  # moving consumes this tick; do the review/work next tick
                    if b.kind == "task_review":
                        key = f"{day}:{b.id}:{task.id}"
                        decision = self.agent(name).review_task(
                            self.env.task_view(name, task.id), tick
                        )
                        self.calendar_reviewed[key] = task.review_round
                        self._log(
                            tick,
                            "task",
                            actor=task.id,
                            target=name,
                            payload={
                                "change": "scheduled_review_decision",
                                "block": b.id,
                                "review_round": task.review_round,
                                **decision.model_dump(),
                            },
                        )
                        if decision.decision != "defer":
                            self._apply(
                                self.agent(name),
                                Action(
                                    kind=decision.decision,
                                    task=task.id,
                                    text=decision.reason,
                                    expression="neutral",
                                    reflection="Scheduled peer proposal review",
                                    importance=5,
                                    valence=0,
                                    arousal=0,
                                ),
                                tick,
                                day,
                            )
                        continue
                    if not task.done and task.lifecycle != "review":
                        action = Action(
                            kind="work",
                            task=b.task,
                            place=(
                                self.env.office.location.get(name)
                                if b.release_when_unavailable
                                else "office"
                            ),
                            expression="neutral",
                            reflection=b.text,
                            importance=3,
                            valence=0,
                            arousal=0,
                        )
                        if self._apply(self.agent(name), action, tick, day) is None:
                            worked.add(name)
        for revision in policy.revisions:
            if (revision.day, revision.tick) != (day, tick % self.day_span):
                continue
            for task_id in revision.defer:
                task = self.env.org.tasks[task_id]
                task.forced_block_until = self.last_tick + 1
                task.due = max(task.due, self.last_tick + 1 + task.remaining)
                self.env.deferred.add(task_id)
                self._log(tick, "task", actor=task_id, payload={"change": "deferred_next_version"})
            for task_id, due in revision.expedite.items():
                self.env.org.tasks[task_id].due = due
                self._log(
                    tick, "task", actor=task_id, payload={"change": "priority_due", "due": due}
                )
            for name in revision.recipients:
                self.agent(name).observe(
                    revision.text,
                    tick=tick,
                    importance=8,
                    valence=0,
                    arousal=0,
                    subjects=[revision.actor],
                )
            self._log(
                tick,
                "intervention",
                actor=revision.actor,
                payload={
                    "kind": "executive_direction",
                    "text": revision.text,
                    "recipients": revision.recipients,
                },
            )
        return reserved, worked

    def _apply_schedule(self, tick: int, day: int) -> None:
        """Apply deterministic scenario shocks, interventions, and meeting starts."""
        within_day = tick % self.day_span
        scenario = self.cfg.scenario
        for shock in scenario.shocks:
            if (shock.day, shock.tick) != (day, within_day):
                continue
            changed = self.env.apply_shock(
                shock.kind,
                tick=tick,
                task=shock.task,
                resource=shock.resource,
                amount=shock.amount,
                until_tick=shock.until_tick,
            )
            if shock.kind == "evaluation_announcement":
                self.env.org.promotion_slots = scenario.promotion_slots
            self._log(
                tick,
                "shock",
                actor=shock.agent or "scenario",
                target=shock.task or shock.resource,
                payload={
                    "id": shock.id,
                    "event_id": shock.event_id,
                    "kind": shock.kind,
                    "changed_state": changed,
                },
            )
        for intervention in scenario.interventions:
            if (intervention.day, intervention.tick) != (day, within_day):
                continue
            changed = self._apply_intervention(intervention, tick)
            self._log(
                tick,
                "intervention",
                actor=intervention.actor,
                target=intervention.target or intervention.task,
                payload={"id": intervention.id, "kind": intervention.kind} | changed,
            )
        for meeting in scenario.meetings:
            if (meeting.day, meeting.tick) == (day, within_day):
                self._open_scheduled_meeting(meeting, tick)

    def _apply_intervention(self, intervention, tick: int) -> dict:
        if intervention.kind == "workload_redistribution":
            task = self.env.org.tasks[intervention.task]
            before = task.owner
            task.owner = intervention.target
            task.lifecycle = "ready"
            return {"task": task.id, "owner_before": before, "owner_after": task.owner}
        if intervention.kind == "deadline_adjustment":
            task = self.env.org.tasks[intervention.task]
            before = task.due
            task.due += intervention.amount
            return {"task": task.id, "due_before": before, "due_after": task.due}
        if intervention.kind == "resource_adjustment":
            before = self.env.office.capacity[intervention.target]
            self.env.office.adjust_capacity(intervention.target, intervention.amount)
            return {
                "resource": intervention.target,
                "capacity_before": before,
                "capacity_after": self.env.office.capacity[intervention.target],
            }
        if intervention.kind == "private_mediation":
            if intervention.target is None:
                raise ValueError(f"Intervention {intervention.id} needs a mediation target")
            self._open_private_intervention(
                intervention.id, intervention.actor, intervention.target, tick
            )
            return {"private_session": True, "mediator": intervention.actor}
        return {"clarification": True, "tick": tick}

    # --- messages ---

    def _dm_id(self, a: str, b: str, day: int) -> str:
        first, second = sorted((a, b))
        return f"dm:{first}:{second}:{day}"

    def _send(self, agent: Agent, action: Action, tick: int, day: int) -> None:
        """Append one message to the pair's thread for the day; the receiver reads it next tick."""
        name, target = agent.name, action.target
        sid = self._dm_id(name, target, day)
        thread = self.threads.get(sid)
        if thread is None:
            thread = self.threads[sid] = Thread()
            self.sessions[sid] = _meta(sid, "message", [name, target], None, tick, public=False)
        # ConvoKit wants the root utterance to carry the conversation's own id.
        thread.add(
            Utterance(
                id=sid if not thread.utterances else f"{sid}:{len(thread.utterances)}",
                speaker=name,
                text=action.text,
                reply_to=None if not thread.utterances else thread.utterances[-1].id,
                timestamp=tick,
            )
        )
        provenance = "hearsay" if action.kind == "gossip" else "direct"
        self.outbox.setdefault(target, []).append(
            Message(
                sender=name,
                text=action.text,
                tick=tick,
                session_id=sid,
                provenance=provenance,
                subject=action.subject,
            )
        )
        if self.cfg.weekly_operations:
            self.outstanding.setdefault((name, target), tick)
        else:
            self.outstanding[(name, target)] = tick
        self.outstanding.pop((target, name), None)
        if self.cfg.weekly_operations:
            self.requests.pop(f"{target}>{name}", None)
            self.env.chase_counts.pop(f"{target}>{name}", None)
            if target in self.env._chase_targets(name, action):
                request = self.requests.setdefault(
                    f"{name}>{target}",
                    {"since": tick, "text": action.text, "reminded": False, "escalated": False},
                )
                if self.env.chase_counts.get(f"{name}>{target}", 0) >= 2:
                    request["reminded"] = True
        self._record_post(agent, action, sid, tick)

    # --- sessions ---

    def _open_private_intervention(
        self, intervention_id: str, actor: str, target: str, tick: int
    ) -> None:
        names = [actor, target]
        if any(name in self.busy for name in names):
            return
        place = "focus_room" if "focus_room" in self.env.office.places else None
        if place is not None:
            free = self.env.office.free(place)
            if free is not None and free < 2:
                return
            for name in names:
                self.env.office.location[name] = place
        sid = f"private:{intervention_id}:{tick}"
        root = Utterance(
            id=sid,
            speaker=actor,
            text="Clarify the work issue privately and agree on the next observable action.",
            reply_to=None,
            timestamp=tick,
        )
        self.threads[sid] = Thread([root])
        self.sessions[sid] = _meta(sid, "private", names, place, tick, public=False)
        self._start(
            sid,
            "private",
            names,
            place,
            tick,
            public=False,
            keep_open=True,
            rule="turn_taking",
            turns=1,
        )
        self.live[sid].participants[0].last_seen = 1
        self.scheduled_end[sid] = tick

    def _summarize(self, tick: int) -> None:
        """Owners write the summary of work that reached review or done this tick, in parallel;
        it goes on the task's record, where reviewers and dependants read it."""
        tasks = [self.env.org.tasks[t] for t in dict.fromkeys(self._to_summarize)]
        self._to_summarize = []
        # Whoever did most of the work writes it (p0_kickoff: an owner who never touched T02
        # wrote that it was still blocked).
        writers = [max(t.worked_by, key=t.worked_by.get) if t.worked_by else t.owner for t in tasks]
        jobs = [(t, w) for t, w in zip(tasks, writers) if w is not None]
        written = self._judge(
            [
                lambda t=t, w=w: self.agent(w).summarize(self.env.task_view(w, t.id), tick)
                for t, w in jobs
            ]
        )
        for (task, writer), (summary, document) in zip(jobs, written):
            task.summary = summary
            payload = {"change": "summary", "summary": summary}
            if document is not None:  # a deliverable: the document goes on file with it
                task.document = document
                payload["document"] = document
            self._log(tick, "task", actor=task.id, target=writer, payload=payload)
            self._task_receipt(task.id, tick)

    def _open_scheduled_meeting(self, meeting, tick: int) -> None:
        if self.cfg.weekly_operations:
            for sid in {self.busy[n] for n in meeting.participants if n in self.busy}:
                self.live[sid].finish("calendar")
                self._close(sid, tick)
        names = [meeting.organizer, *[n for n in meeting.participants if n != meeting.organizer]]
        if meeting.rule == "everyone":
            names = [name for name in names if name not in self.busy]
        if len(names) < 2 or any(name in self.busy for name in names):
            self._log(
                tick,
                "rejected",
                actor=meeting.organizer,
                payload={"reason": f"meeting {meeting.id} has a busy participant"},
            )
            return
        if self.cfg.weekly_operations:
            for outsider in self.env.office.occupants(meeting.place):
                if outsider not in names:
                    self.env.office.location[outsider] = "office"
        free = self.env.office.free(meeting.place)
        outsiders = [name for name in names if self.env.office.location[name] != meeting.place]
        if free is not None and free < len(outsiders):
            self._log(
                tick,
                "rejected",
                actor=meeting.organizer,
                payload={"reason": f"meeting place {meeting.place} is full"},
            )
            return
        for name in names:
            self.env.office.location[name] = meeting.place
        kind = "meeting" if meeting.public else "private"
        sid = f"{kind}:{meeting.id}:{meeting.day}"
        root = Utterance(
            id=sid,
            speaker=meeting.organizer,
            text=meeting.agenda,
            reply_to=None,
            timestamp=tick,
            source_kind="agenda" if self.cfg.source_grounding else "generated_speech",
        )
        self.threads[sid] = Thread([root])
        self.sessions[sid] = _meta(sid, kind, names, meeting.place, tick, public=meeting.public) | {
            "agenda": meeting.agenda,
            "scheduled_end": tick + meeting.duration_ticks - 1,
        }
        self._start(
            sid,
            kind,
            names,
            meeting.place,
            tick,
            public=meeting.public,
            keep_open=True,
            rule=meeting.rule,
            # `everyone` fits every participant's turn into the meeting's duration.
            turns=-(-len(names) // meeting.duration_ticks) if meeting.rule == "everyone" else 1,
        )
        self.live[sid].participants[0].last_seen = 1
        self.scheduled_end[sid] = tick + meeting.duration_ticks - 1

    def _open_session(self, agent: Agent, action: Action, tick: int, day: int) -> Rejected | None:
        name = agent.name
        if name in self.busy:  # spoken to first this tick: one conversation at a time
            joined = {p.agent.name for p in self.live[self.busy[name]].participants}
            others = [t for t in action.targets or [action.target] if t and t not in joined]
            if not others:
                return None  # the people I meant to talk to are in it already
            if action.kind == "chat":
                return Rejected(action=action, reason=f"{name} is in a session")
            note = action.model_copy(update={"kind": "message", "target": others[0], "targets": []})
            self._send(agent, note, tick, day)  # the rest is said in writing
            return None
        if action.kind == "chat":
            # Plan §1-7 would answer a busy partner asynchronously; a `chat` carries no text, so
            # the loop refuses it and the agent can `message` next tick instead.
            target = action.target
            sid = self._dm_id(name, target, day)
            if target in self.busy or sid not in self.threads:
                why = "is in a session" if target in self.busy else "has no thread with you today"
                return Rejected(action=action, reason=f"{target} {why}")
            self._start(sid, "message", [name, target], None, tick)
            return None
        # A talk is with the people it names (the environment has checked they are here); those
        # already in a session are left out, and with nobody free there is no talk to open.
        free = [other for other in action.targets if other not in self.busy]
        if not free:
            busy = ", ".join(action.targets)
            return Rejected(
                action=action,
                reason=f"{busy} {'is' if len(action.targets) == 1 else 'are'} in a session",
            )
        place = self.env.env_view(name).place
        sid = f"talk:{tick}:{name}"
        root = Utterance(id=sid, speaker=name, text=action.text, reply_to=None, timestamp=tick)
        self.threads[sid] = Thread([root])
        self.sessions[sid] = _meta(sid, "talk", [name, *free], place, tick, public=True)
        self._start(sid, "talk", [name, *free], place, tick)
        self.live[sid].participants[0].last_seen = 1  # the opener wrote the root
        self._record_post(agent, action, sid, tick)
        return None

    def _start(
        self,
        sid: str,
        kind: str,
        names: list[str],
        place: str | None,
        tick: int,
        *,
        public: bool | None = None,
        keep_open: bool = False,
        rule: str | None = None,
        turns: int | None = None,
    ) -> None:
        instructions = (
            {"talk": TALK, "message": MESSAGE, "meeting": MEETING, "private": PRIVATE}
            if self.cfg.prompt_style == "engine"
            else human_instructions(self.cfg.language)
        )[kind]
        self.live[sid] = Session(
            id=sid,
            kind=kind,
            participants=[Participant(self.agent(n)) for n in names],
            thread=self.threads[sid],
            rng=self.rng,
            instructions=instructions,
            rule=rule or ("event_driven" if kind == "talk" else "bidding"),
            turns_per_tick=turns or self.cfg.turns_per_tick.get(kind, 1),
            pool=self.pool,
            keep_open=keep_open,
            public_override=public,
        )
        for name in names:
            self.busy[name] = sid
        payload = {"kind": kind, "participants": names, "start": True}
        self._log(tick, "session", actor=names[0], session=sid, location=place, payload=payload)

    def _step(self, sid: str, tick: int) -> None:
        session = self.live[sid]
        before = len(session.thread.utterances)
        events = session.step(tick)
        for event in events:
            self._log(tick, "decision", actor=event["agent"], session=sid, payload=event)
        posted_at = {e["utterance_id"]: i for i, e in enumerate(events) if e.get("posted")}
        for utterance in session.thread.utterances[before:]:
            at = posted_at[utterance.id]
            for participant in session.participants:
                agent = participant.agent
                if utterance.speaker == agent.name:
                    event = events[at]
                    agent.observe(
                        f"I said: {utterance.text}",
                        tick=tick,
                        importance=event["importance"],
                        valence=event["valence"],
                        arousal=event["arousal"],
                        session_id=sid,
                    )
                else:
                    # The listener's own appraisal: the first judgement it made after hearing it.
                    later = (e for e in events[at + 1 :] if e["agent"] == agent.name)
                    verdict = next((e for e in later if "valence" in e), None)
                    agent.observe(
                        f"{utterance.speaker} said: {utterance.text}",
                        tick=tick,
                        valence=verdict["valence"] if verdict else 0,
                        subjects=[utterance.speaker],
                        session_id=sid,
                    )
        if sid in self.scheduled_end and tick >= self.scheduled_end[sid]:
            session.finish("scheduled_end")
        if session.finished is not None:
            self._close(sid, tick)

    def _close_all(self, tick: int, reason: str) -> None:
        for sid in list(self.live):
            self.live[sid].finish(reason)
            self._close(sid, tick)

    def _close(self, sid: str, tick: int) -> None:
        session = self.live.pop(sid)
        self.scheduled_end.pop(sid, None)
        if self.cfg.source_grounding and "agenda" in self.sessions[sid]:
            # Also support legacy checkpoints whose Utterance lacked source metadata.
            root = session.thread.utterances[0]
            if root.id == sid:
                session.thread.utterances[0] = root.model_copy(update={"source_kind": "agenda"})
        outcomes = session.outcomes()
        if self.cfg.relation_appraisal == "llm":  # each looks back on the others, in parallel
            thread, names = session.thread, list(outcomes)
            judged = self._judge(
                [lambda n=n: self.agent(n).appraise(thread, outcomes[n], tick) for n in names]
            )
            outcomes = dict(zip(names, judged))
        for name, outcome in outcomes.items():
            self.busy.pop(name, None)
            for row in self.agent(name).apply_outcome(outcome, tick):
                self._log(tick, "outcome", actor=name, target=row["b"], session=sid, payload=row)
        if session.kind == "meeting":  # what was said, for whoever acts on it (an assigner)
            notes = [
                f"{u.speaker}: {u.text[:400]}"
                for u in session.thread.utterances
                if not self.cfg.source_grounding or u.source_kind == "generated_speech"
            ]
            for participant in session.participants:
                self.meeting_notes[participant.agent.name] = notes
        if session.kind != "message":
            self.sessions[sid]["end"] = tick  # a DM thread stays open for async messages
        payload = {"kind": session.kind, "end": session.finished}
        opener = session.participants[0].agent.name
        self._log(tick, "session", actor=opener, session=sid, payload=payload)

    # --- end of tick ---

    @traced("memory_write_embedding")
    def _embed(self) -> None:
        """One embed call per tick for every agent's new records."""
        pending = [
            (agent, id_, text)
            for agent in self.agents
            for id_, text in agent.memory.pending_texts()
        ]
        if not pending:
            return
        with audit_context(
            agent=None,
            agents=sorted({a.name for a, _, _ in pending}),
            texts_by_agent=dict(Counter(a.name for a, _, _ in pending)),
        ):
            vectors = self.llm.embed([text for _, _, text in pending])
        for (agent, id_, _), vector in zip(pending, vectors):
            agent.memory.set_embeddings({id_: vector})

    def _flush(self) -> list[dict]:
        memory_rows, retrieval_rows = [], []
        for agent in self.agents:
            rows, log = agent.memory.drain()
            memory_rows += rows
            retrieval_rows += [{"agent_id": agent.name} | row for row in log]
        self.writer.write_tick(self._events, memory_rows, retrieval_rows)
        self._events = []
        return retrieval_rows

    def _log(self, tick: int, kind: str, *, actor: str, **fields) -> None:
        day = tick // self.day_span
        self._events.append(Event(tick=tick, day=day, kind=kind, actor=actor, **fields))


def _meta(
    sid: str, kind: str, names: list[str], place: str | None, tick: int, *, public: bool
) -> dict:
    return {"id": sid, "kind": kind, "participants": names, "place": place, "start": tick,
            "end": None, "public": public}  # fmt: skip


def _rng_state(rng: random.Random) -> list:
    version, internal, gauss = rng.getstate()
    return [version, list(internal), gauss]


def _rng_state_from(state: list) -> tuple:
    version, internal, gauss = state
    return version, tuple(internal), gauss
