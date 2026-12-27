# ruff: noqa: E501  (explicit experimental protocol text)
"""Opt-in intervention contracts. No baseline changes and no API execution entrypoint."""

import json
import math
import os
import shutil
import sqlite3
from copy import deepcopy
from types import SimpleNamespace
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .intervention_levels import Solution, apply_solution
from .intervention_trial import atomic, digest, load
from .models import MeetingSpec, Utterance
from .usage_audit import audit_context, current_context

MANAGER = "HDS-001"
VOTERS = ("HDS-002", "HDS-005", "HDS-014")
PARTICIPANTS = (MANAGER, *VOTERS)
TASK = "L-005-defer_for_evidence-1"
REVIEWS = (68,)


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["keep_current", "candidate", "modify"]
    candidate_id: str | None
    reason: str
    modified_solution: Solution | None


def operations(plan):
    """A descriptive ruling or different reasons do not change operational agreement."""
    return dict(
        assignments=sorted(plan["assignments"], key=lambda x: (x["task"], x["target"])),
        deadlines=sorted(plan["deadlines"], key=lambda x: (x["task"], x["due"])),
    )


def materialize(loop, option):
    task = loop.env.org.tasks[option["task"]]
    return dict(
        ruling="change",
        rationale=option["rationale"],
        assignments=[]
        if task.owner == option["owner"]
        else [dict(task=task.id, target=option["owner"])],
        deadlines=[] if task.due == option["due"] else [dict(task=task.id, due=option["due"])],
    )


def resolve(loop, choice, catalog):
    choice = Choice.model_validate(choice)
    if choice.choice == "keep_current":
        return dict(ruling="retain", rationale=choice.reason, assignments=[], deadlines=[])
    if choice.choice == "candidate":
        options = {o["id"]: o for o in catalog}
        if choice.candidate_id not in options:
            raise ValueError("Choose an actually supplied candidate")
        return materialize(loop, options[choice.candidate_id])
    if choice.choice == "modify" and choice.modified_solution is not None:
        return choice.modified_solution.model_dump()
    raise ValueError("A complete actual choice is required; no default acceptance")


def select(loop, arm, positions, catalog, common_id, manager_choice=None, revision=False):
    if arm not in ("T1", "T2", "T3"):
        raise ValueError("Unknown treatment")
    if set(positions) != set(VOTERS):
        raise ValueError("Hear every affected stakeholder including the prospective recipient")
    plans = [resolve(loop, positions[p], catalog) for p in VOTERS]
    if arm == "T3":
        if revision:
            if manager_choice is None:
                raise ValueError("A revision needs an explicit managerial decision")
            return resolve(loop, manager_choice, catalog)
        return materialize(loop, next(o for o in catalog if o["id"] == common_id))
    if any(operations(p) != operations(plans[0]) for p in plans[1:]):
        return None
    return plans[0]


def available_slots(loop, person, start, through):
    """Known calendar only; in-office treatment meetings add no compulsory travel slots."""
    cfg = loop.cfg
    blocked = {60, 61, *REVIEWS}
    blocks = list(cfg.scenario.meetings) + list(cfg.weekly_operations.blocks)
    slots = []
    for tick in range(start, through + 1):
        day, within = divmod(tick, loop.day_span)
        if tick in blocked or within in (0, cfg.ticks_per_day - 1):
            continue
        lunch = cfg.weekly_operations.lunch_start_tick
        if lunch <= within < lunch + 4:
            continue
        occupied = False
        for b in blocks:
            if (
                person not in b.participants
                or b.day != day
                or not b.tick <= within < b.tick + b.duration_ticks
            ):
                continue
            task_id = getattr(b, "task", None)
            released = (
                getattr(b, "release_when_unavailable", False)
                or getattr(b, "kind", None) == "task_review"
            )
            if task_id and released and loop.env.org.tasks[task_id].done:
                continue
            occupied = True
        if not occupied:
            slots.append(tick)
    return slots


def preflight(loop, solution, tick):
    """Run the existing validators on a private environment copy before any real mutation."""
    if len(solution["assignments"]) > 1 or len(solution["deadlines"]) > 1:
        return dict(
            applied=[],
            rejected=[dict(reason="duplicate_or_conflicting_operations")],
            operational_delivery=False,
        )
    unknown = [
        r["task"] for r in solution["assignments"] + solution["deadlines"] if r["task"] != TASK
    ]
    if unknown:
        return dict(
            applied=[],
            rejected=[dict(task=t, reason="outside_declared_intervention_scope") for t in unknown],
            operational_delivery=False,
        )
    if any(r["target"] not in VOTERS for r in solution["assignments"]):
        return dict(
            applied=[],
            rejected=[dict(reason="unheard_recipient_requires_new_procedure")],
            operational_delivery=False,
        )
    task = loop.env.org.tasks[TASK]
    owner = next((r["target"] for r in solution["assignments"] if r["task"] == TASK), task.owner)
    due = next((r["due"] for r in solution["deadlines"] if r["task"] == TASK), task.due)
    required = math.ceil(
        max(task.spec.effort_ticks - task.worked, 0)
        / ((1 - loop.cfg.stress_work_penalty) * loop.cfg.interrupted_work_rate)
    )
    if solution["assignments"] or solution["deadlines"]:
        if len(available_slots(loop, owner, tick, due)) < required:
            return dict(
                applied=[],
                rejected=[dict(reason="insufficient_actual_calendar_capacity")],
                operational_delivery=False,
            )
    env = deepcopy(loop.env)
    env.org.now = tick
    actors = {p: SimpleNamespace(name=p, observe=lambda *a, **k: None) for p in loop.by_name}
    proxy = SimpleNamespace(
        env=env,
        day_span=loop.day_span,
        by_name=actors,
        agent=lambda p: actors[p],
        _apply=lambda a, x, t, d: env.apply(a.name, x, t),
        _task_receipt=lambda *a, **k: None,
        _log=lambda *a, **k: None,
    )
    return apply_solution(proxy, solution, tick, "native_preflight_only")


def operational_state(loop, tick):
    task = loop.env.org.tasks[TASK]
    return dict(
        as_of_tick=tick,
        task=TASK,
        owner=task.owner,
        due=task.due,
        nominal_remaining_effort=max(task.spec.effort_ticks - task.worked, 0),
        accepted_work_ticks=dict(task.worked_by),
        done_tick=task.done_tick,
        minutes_per_tick=15,
        task_completion_is_not_validation_evidence=True,
    )


class Contract:
    """Records and exposes authority; never locks assignments or writes psychological scores."""

    def __init__(self, loop, arm, folder, catalog, common_id):
        self.loop, self.arm, self.folder = loop, arm, folder
        self.catalog, self.common_id = catalog, common_id
        self.path = folder / "intervention_contract.json"
        saved = load(self.path, {})
        self.history = saved.get("history", [])
        self.initial_work = saved.get(
            "initial_work", {tid: dict(t.worked_by) for tid, t in loop.env.org.tasks.items()}
        )
        self.initial_tick = saved.get("initial_tick", loop.tick_now)
        if saved and saved.get("identity") != digest(
            dict(arm=arm, catalog=catalog, common_id=common_id)
        ):
            raise ValueError("Decision ledger belongs to another protocol or condition")
        if not saved and loop.tick_now > 62:
            raise ValueError("Resume requires the matching decision ledger")
        if self.history and self.history[-1]["tick"] >= loop.tick_now:
            raise ValueError("External decision ledger is newer than the restored checkpoint")

    def view(self):
        latest = next((r for r in reversed(self.history) if r.get("kind") == "decision"), None)
        return dict(
            arm=self.arm,
            actual=operational_state(self.loop, self.loop.tick_now),
            accounting_start_tick=self.initial_tick,
            latest_recorded_decision=latest,
            next_reviews=[t for t in REVIEWS if t >= self.loop.tick_now],
            effective_until_review=next(
                (t for t in REVIEWS if t >= self.loop.tick_now), self.loop.last_tick + 1
            ),
            operational_burden_since_install={
                p: dict(
                    accepted_target_work_ticks=self.loop.env.org.tasks[TASK].worked_by.get(p, 0)
                    - self.initial_work.get(TASK, {}).get(p, 0),
                    accepted_other_work_ticks=sum(
                        t.worked_by.get(p, 0) - self.initial_work.get(tid, {}).get(p, 0)
                        for tid, t in self.loop.env.org.tasks.items()
                        if tid != TASK
                    ),
                    open_queue_effort=sum(
                        max(t.spec.effort_ticks - t.worked, 0)
                        for t in self.loop.env.org.tasks.values()
                        if t.owner == p and self.loop.env.org.arrived(t) and not t.done
                    ),
                )
                for p in PARTICIPANTS
            },
            decision_rights="manager_after_hearing" if self.arm == "T3" else "affected_parties",
            procedure="Report disagreement and new constraints. Request a reasoned revision; "
            "do not treat dissent as inability. An adopted plan remains the recorded commitment "
            "until review or an explicit reasoned revision. The record is not an environment lock. "
            "No agreement, work, emotion or relationship direction is required.",
            candidates_are_proposals=True,
        )

    def save(self):
        atomic(
            self.path,
            dict(
                identity=digest(dict(arm=self.arm, catalog=self.catalog, common_id=self.common_id)),
                history=self.history,
                initial_tick=self.initial_tick,
                initial_work=self.initial_work,
                latest_received_record=self.view(),
            ),
        )

    def save_recovery_bundle(self):
        """Call only after native end-of-tick memory flush; publish a complete generation."""
        self.monitor(self.loop.tick_now)
        self.save()
        checkpoint = self.loop.checkpoint(include_live=True)
        generation = self.folder / "recovery" / f"next-{checkpoint['tick']}"
        pending = generation.with_name(generation.name + ".pending")
        pending.mkdir(parents=True, exist_ok=False)
        atomic(pending / "checkpoint.json", checkpoint)
        shutil.copy2(self.path, pending / "intervention_contract.json")
        with sqlite3.connect(pending / "memory.sqlite") as db:
            self.loop.writer.db.backup(db)
        files = ("checkpoint.json", "intervention_contract.json", "memory.sqlite")
        import hashlib

        atomic(
            pending / "manifest.json",
            dict(
                next_tick=checkpoint["tick"],
                sha256={
                    name: hashlib.sha256((pending / name).read_bytes()).hexdigest()
                    for name in files
                },
            ),
        )
        os.rename(pending, generation)
        atomic(self.folder / "RECOVERY.json", dict(generation=str(generation)))
        return generation

    def publish(self):
        receipt = "Recorded intervention state (administrative, not generated speech): " + str(
            self.view()
        )
        for p in PARTICIPANTS:
            self.loop.agent(p).observe(
                receipt,
                tick=self.loop.tick_now,
                importance=5,
                subjects=[MANAGER],
                valence=0,
                arousal=0,
            )
        self.save()

    def decide(self, positions, tick, manager_choice=None, revision_reason=None):
        revision = any(r.get("kind") == "decision" for r in self.history)
        if revision and not revision_reason:
            raise ValueError("Record why a previous decision is being revised")
        plan = select(
            self.loop, self.arm, positions, self.catalog, self.common_id, manager_choice, revision
        )
        before = operational_state(self.loop, tick)
        if plan is None:
            effect = dict(applied=[], rejected=[], operational_delivery=False)
        else:
            checked = preflight(self.loop, plan, tick)
            effect = (
                dict(applied=[], rejected=checked["rejected"], operational_delivery=False)
                if checked["rejected"]
                else apply_solution(
                    self.loop,
                    plan,
                    tick,
                    "binding_managerial_decision"
                    if self.arm == "T3"
                    else "joint_stakeholder_agreement",
                )
            )
        record = dict(
            kind="decision",
            tick=tick,
            arm=self.arm,
            positions=positions,
            manager_choice=manager_choice,
            revision_reason=revision_reason,
            selected_plan=plan,
            agreed=plan is not None if self.arm != "T3" else None,
            before=before,
            implemented=effect,
            after=operational_state(self.loop, tick),
        )
        self.history.append(record)
        self.loop._log(tick, "intervention", actor=MANAGER, payload=record)
        self.publish()
        return record

    def monitor(self, tick):
        decisions = [r for r in self.history if r.get("kind") == "decision"]
        if not decisions:
            return
        expected = decisions[-1]["after"]
        now = operational_state(self.loop, tick)
        changed = {
            k: dict(decided=expected[k], actual=now[k])
            for k in ("owner", "due")
            if expected[k] != now[k]
        }
        signature = digest(changed)
        seen = [r for r in self.history if r.get("kind") == "unregistered_change"]
        if (changed or seen) and (not seen or seen[-1]["signature"] != signature):
            self.history.append(
                dict(
                    kind="unregistered_change",
                    tick=tick,
                    signature=signature,
                    changes=changed,
                    action="recorded only; not rolled back",
                    allocation_history=self.loop.env.org.tasks[TASK].allocation_history[-2:],
                )
            )
            self.publish()

    def expose_to_judgments(self):
        """Attach at the final participant completion boundary, including direct speech."""
        contract = self

        class ReceivedRecord:
            def __init__(self, backend, pid):
                self.backend, self.pid = backend, pid

            def __getattr__(self, key):
                return getattr(self.backend, key)

            def complete(self, **kwargs):
                if contract.history:
                    packet = contract.view()
                    latest = packet.get("latest_recorded_decision")
                    if latest:
                        # Actual state is already at packet.actual. Keep public reasons and
                        # operations but avoid repeating the whole before/after state twice.
                        packet["latest_recorded_decision"] = {
                            k: v for k, v in latest.items() if k not in ("before", "after")
                        }
                    kwargs["prompt"] += (
                        "\nReceived formal intervention record (administrative): "
                        + json.dumps(packet, ensure_ascii=False)
                    )
                context = current_context()
                with audit_context(
                    agent=self.pid,
                    tick=contract.loop.tick_now,
                    call_type=context.get("call_type") or "intervention_choice",
                ):
                    return self.backend.complete(**kwargs)

        for pid in PARTICIPANTS:
            agent = self.loop.agent(pid)
            agent.llm = ReceivedRecord(agent.llm, pid)

    def open_meeting(self, tick):
        initial = tick == 60
        mid = f"contract_{tick}"
        agenda = dict(
            actual=operational_state(self.loop, tick),
            purpose="hear constraints before choice"
            if initial
            else "review actual work, displaced work and objections",
            proposal_options=self.catalog,
            conditions="Never invent evidence, staffing or customer consent.",
        )
        spec = MeetingSpec(
            id=mid,
            day=tick // self.loop.day_span,
            tick=tick % self.loop.day_span,
            duration_ticks=2 if initial else 1,
            organizer=MANAGER,
            participants=list(PARTICIPANTS),
            agenda=str(agenda),
            place="office",
            public=True,
            rule="turn_taking",
        )
        sid = f"meeting:{mid}:{spec.day}"
        if sid in self.loop.live:
            return sid
        self.loop._open_scheduled_meeting(spec, tick)
        session = self.loop.live[sid]
        session.rule, session.turns_per_tick = "facilitated", 8
        session.facilitation_stages = (
            [
                "Hear each role and actual queue",
                "Check recorded facts and proposals",
                "State decision rights",
                "State choices and objections",
            ]
            if initial
            else [
                "Compare actual progress and displaced queue work",
                "Hear interpretations, objections and revision requests; no required reaction",
            ]
        )
        original = session._facilitated_turn
        session._facilitated_turn = lambda t: self.manager_turn(session, original, t, initial)
        return sid

    def manager_turn(self, session, original, tick, initial):
        index = session.turn_cursor
        participant = session.participants[index % len(session.participants)]
        if participant.agent.name != MANAGER:
            return original(tick)
        stage = index // len(session.participants)
        option = next(o for o in self.catalog if o["id"] == self.common_id)
        if initial:
            role = {
                "T1": "I prescribe no solution. The affected parties decide among the supplied options.",
                "T2": "I recommend the following nonbinding proposal. Parties may reject or modify it: ",
                "T3": "I decide the following proposal within existing authority after hearing all positions: ",
            }[self.arm]
            if self.arm in ("T2", "T3"):
                role += str(option)
            text = [
                "State your actual obligations and constraints, including the receiving QA queue.",
                "Correct recorded facts and distinguish proposals from implemented state.",
                role,
                "State your own choice and objections, if any. Agreement, hostility and completion are not required.",
            ][min(stage, 3)]
        else:
            text = (
                "Review actual progress, non-target work displaced and unresolved evidence: "
                + str(operational_state(self.loop, tick))
                if stage == 0
                else "Each affected person may interpret the events and request a reasoned revision. "
                + str(self.view())
            )
        session.turn_cursor += 1
        u = Utterance(
            id=f"{session.thread.utterances[0].id}:sim:{len(session.thread.utterances)}",
            speaker=MANAGER,
            text=text,
            reply_to=session.thread.utterances[-1].id,
            timestamp=tick,
            source_kind="intervention_statement",
        )
        session.thread.add(u)
        participant.last_seen = len(session.thread.utterances)
        session.decisions.append(
            dict(
                tick=tick,
                session=session.id,
                agent=MANAGER,
                posted=True,
                facilitated_invitation=True,
                stage=stage,
                utterance_id=u.id,
                spontaneous_generation=False,
                reason="precommitted_intervention_statement",
                importance=3,
                valence=0,
                arousal=0,
            )
        )
        return True


def install(loop, arm, folder, catalog, common_id):
    if arm == "C0":
        return None  # no wrapping, meetings, receipts, files, configuration or state changes
    contract = Contract(loop, arm, folder, catalog, common_id)
    contract.expose_to_judgments()
    # Session fields survive engine checkpoints, Python method overrides do not.
    for start in (60, *REVIEWS):
        sid = f"meeting:contract_{start}:{start // loop.day_span}"
        if sid in loop.live:
            session = loop.live[sid]
            original = session._facilitated_turn
            session._facilitated_turn = (
                lambda tick, session=session, original=original, initial=start == 60: (
                    contract.manager_turn(session, original, tick, initial)
                )
            )
    previous = loop.before_tick

    def before():
        if previous:
            previous()
        tick = loop.tick_now
        contract.monitor(tick)
        if tick in (60, *REVIEWS):
            contract.open_meeting(tick)
        if tick == 62 and not any(r.get("kind") == "decision" for r in contract.history):
            positions = {}
            for p in VOTERS:
                agent = loop.agent(p)

                def valid(reply):
                    resolve(loop, reply.model_dump(), catalog)

                reply = agent._ask(
                    "Choose keep_current, candidate with supplied candidate_id, "
                    "or modify with complete operations. "
                    "Your operational choice and reason enter a shared decision record. "
                    "No acceptance, refusal, emotion or task completion is required. "
                    "2 effort ticks means nominal30 minutes, not2 hours; "
                    "actual work may take longer.",
                    agent._base_payload()
                    | dict(
                        hearing=[
                            u.model_dump()
                            for u in loop.threads[
                                f"meeting:contract_60:{60 // loop.day_span}"
                            ].utterances[1:]
                        ],
                        actual=operational_state(loop, tick),
                        candidates=catalog,
                        manager_recommendation=common_id if arm in ("T2", "T3") else None,
                        decision_rights=contract.view()["decision_rights"],
                    ),
                    Choice,
                    "intervention choice",
                    valid,
                )
                positions[p] = reply.model_dump()
            contract.decide(positions, tick)
        if tick in tuple(t + 1 for t in REVIEWS):
            if any(
                r.get("kind") == "review_closed" and r["tick"] == tick for r in contract.history
            ):
                return
            if loop.env.org.tasks[TASK].done:
                contract.history.append(
                    dict(
                        kind="review_closed",
                        tick=tick,
                        actual=operational_state(loop, tick),
                        reason="Work complete; no new assignment judgment needed",
                    )
                )
                contract.publish()
                return
            positions = {}
            for p in VOTERS:
                agent = loop.agent(p)
                reply = agent._ask(
                    "State your public operational choice after the actual-work review. "
                    "Use keep_current, a supplied candidate, or a complete modification. "
                    "No preferred choice or emotional direction is required.",
                    agent._base_payload()
                    | dict(candidates=catalog, actual=operational_state(loop, tick)),
                    Choice,
                    "intervention review",
                    lambda r: resolve(loop, r.model_dump(), catalog),
                )
                positions[p] = reply.model_dump()
            managerial = None
            if arm == "T3":
                manager = loop.agent(MANAGER)
                reply = manager._ask(
                    "After hearing affected people, explicitly retain or revise your decision. "
                    "Keep_current is allowed. Give your reason; native constraints still apply.",
                    manager._base_payload()
                    | dict(
                        positions=positions,
                        candidates=catalog,
                        actual=operational_state(loop, tick),
                    ),
                    Choice,
                    "managerial review",
                    lambda r: resolve(loop, r.model_dump(), catalog),
                )
                managerial = reply.model_dump()
            contract.decide(
                positions,
                tick,
                manager_choice=managerial,
                revision_reason="Scheduled review of actual work and stakeholder positions",
            )
            contract.history.append(dict(kind="review_closed", tick=tick))
            contract.save()

    loop.before_tick = before
    previous_after = loop.on_tick

    def after(current, events, retrievals):
        # Native tick has flushed its memories. Capture the final tick as well.
        contract.monitor(current.tick_now)
        snapshot = dict(
            tick_exclusive=current.tick_now + 1,
            agents={p: current.agent(p).state.snapshot() for p in PARTICIPANTS},
            tasks={
                tid: dict(
                    owner=t.owner,
                    due=t.due,
                    worked=t.worked,
                    worked_by=dict(t.worked_by),
                    done_tick=t.done_tick,
                    allocation_history=t.allocation_history,
                )
                for tid, t in current.env.org.tasks.items()
            },
            contract=contract.view(),
        )
        with (folder / "v25_state_window.jsonl").open("a") as stream:
            stream.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
        if previous_after:
            previous_after(current, events, retrievals)
        contract.save_recovery_bundle()

    loop.on_tick = after
    return contract


def install_flex_wire_guard(backend, *, allow_standard_embeddings=False):
    """Opt-in transport fence; never silently interpret embeddings as Flex requests."""
    if not backend.flex or backend.flex_fallback:
        raise ValueError("Flex must be enabled and fallback disabled")
    client = backend.client._client

    def request(req):
        if req.url.host != "api.openai.com":
            raise RuntimeError("Unapproved API destination")
        payload = json.loads(req.content)
        if req.url.path.endswith("/chat/completions"):
            if payload.get("service_tier") != "flex":
                raise RuntimeError("Non-Flex completion blocked before dispatch")
        elif req.url.path.endswith("/embeddings"):
            if not allow_standard_embeddings:
                raise RuntimeError(
                    "Embedding cache miss requires explicit standard-embedding approval"
                )
        else:
            raise RuntimeError("Unapproved API route")

    def response(resp):
        if resp.request.url.path.endswith("/chat/completions") and resp.status_code < 400:
            resp.read()
            if resp.json().get("service_tier") != "flex":
                raise RuntimeError("Provider did not confirm Flex; stop without fallback")

    client.event_hooks.setdefault("request", []).append(request)
    client.event_hooks.setdefault("response", []).append(response)
    return request, response


def validate_recovery_bundle(generation):
    """Fail closed before opening a writer; callers restore this generation's memory too."""
    import hashlib

    manifest = load(generation / "manifest.json")
    for name in ("checkpoint.json", "intervention_contract.json", "memory.sqlite"):
        if hashlib.sha256((generation / name).read_bytes()).hexdigest() != manifest["sha256"][name]:
            raise ValueError("Recovery generation checksum mismatch")
    checkpoint = load(generation / "checkpoint.json")
    ledger = load(generation / "intervention_contract.json")
    if checkpoint["tick"] != manifest["next_tick"]:
        raise ValueError("Recovery generation tick mismatch")
    if any(r["tick"] >= checkpoint["tick"] for r in ledger["history"]):
        raise ValueError("Recovery ledger contains an uncommitted tick")
    return checkpoint
