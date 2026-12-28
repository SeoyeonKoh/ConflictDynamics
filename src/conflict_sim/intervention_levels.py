# ruff: noqa: E501  (controlled experimental prompt text)
"""Controlled managerial solution involvement, with a shared precommitted candidate.

Fixed manager statements are experimental stimuli, explicitly tagged rather than claimed
as spontaneous speech. Agent opinions, acceptance and follow-through remain generated.
"""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .conversation import Instructions
from .intervention_trial import atomic, digest, load, rows
from .models import Action, MeetingSpec, Utterance

PARTIES = ["HDS-002", "HDS-005"]
MANAGER = "HDS-001"


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str
    target: str


class DueChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str
    due: int = Field(strict=True, ge=0)


class Solution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ruling: Literal["retain", "change", "defer"]
    rationale: str
    assignments: list[Assignment]
    deadlines: list[DueChange]


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["status_quo", "candidate", "modify"]
    reason: str
    modified_solution: Solution | None


class CandidatePosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["status_quo", "candidate", "alternative", "modify"]
    candidate_id: str | None
    reason: str
    modified_solution: Solution | None


def operational_signature(solution):
    return dict(
        ruling=solution["ruling"],
        assignments=sorted(solution["assignments"], key=lambda r: (r["task"], r["target"])),
        deadlines=sorted(solution["deadlines"], key=lambda r: (r["task"], r["due"])),
    )


def candidate_agreement(positions, common, context):
    if set(positions) != set(PARTIES):
        return None
    options = {c["id"]: c["solution"] for c in context["candidates"]}
    selected = []
    for person in PARTIES:
        position = positions[person]
        if position["choice"] == "candidate":
            plan = options.get(position.get("candidate_id"))
        elif position["choice"] == "status_quo":
            plan = options["status_quo"]
        elif position["choice"] == "alternative":
            plan = options.get(position.get("candidate_id"))
        else:
            plan = position.get("modified_solution")
        if plan is None:
            return None
        selected.append(plan)
    if operational_signature(selected[0]) != operational_signature(selected[1]):
        return None
    if operational_signature(selected[0]) == operational_signature(common):
        return common
    return selected[0]


def selected_agreement(positions, common):
    if set(positions) != set(PARTIES):
        return None
    choices = [positions[p]["choice"] for p in PARTIES]
    if choices == ["candidate", "candidate"]:
        return common
    if choices == ["modify", "modify"]:
        a, b = (positions[p].get("modified_solution") for p in PARTIES)
        if a is not None and b is not None and digest(a) == digest(b):
            return a
    return None


def apply_solution(loop, solution, tick, basis):
    solution = Solution.model_validate(solution).model_dump()
    applied = []
    rejected = []
    recipients = {MANAGER, *PARTIES}
    for row in solution["assignments"]:
        task = loop.env.org.tasks.get(row["task"])
        if task is None or not loop.env.org.arrived(task) or task.done:
            rejected.append(row | {"reason": "unknown_future_or_completed_task"})
            continue
        recipients.update(task.workers)
        action = Action(
            kind="assign",
            task=row["task"],
            target=row["target"],
            expression="neutral",
            reflection=solution["rationale"] or "Controlled managerial solution",
            importance=5,
            valence=0,
            arousal=0,
        )
        refusal = loop._apply(loop.agent(MANAGER), action, tick, tick // loop.day_span)
        if refusal:
            rejected.append(row | {"reason": refusal.reason})
        else:
            applied.append(row | {"kind": "assign"})
            recipients.update(task.workers)
    for row in solution["deadlines"]:
        task = loop.env.org.tasks.get(row["task"])
        if (
            task is None
            or not loop.env.org.arrived(task)
            or task.done
            or not loop.env.org.can(MANAGER, "assign", task.spec.authority_scope)
            or task.id in loop.env.protected_deadlines
            or not task.id.startswith(("W-", "B-", "X-", "L-"))
            or row["due"] < tick
            or row["due"] == task.due
        ):
            rejected.append(row | {"reason": "authority_scope_external_future_completed_or_noop"})
            continue
        before = task.due
        task.due = row["due"]
        recipients.update(task.workers)
        applied.append(row | {"kind": "internal_deadline", "before": before})
        loop._task_receipt(task.id, tick, extra_recipients={MANAGER, *PARTIES})
    record = dict(
        solution_sha256=digest(solution),
        basis=basis,
        applied=applied,
        rejected=rejected,
        operational_delivery=bool(applied),
        consent_does_not_equal_execution=True,
    )
    loop._log(
        tick,
        "intervention",
        actor=MANAGER,
        payload={"kind": "controlled_solution_effect", **record},
    )
    for name in sorted(recipients & loop.by_name.keys()):
        loop.agent(name).observe(
            "Actual solution implementation record: " + json.dumps(record),
            tick=tick,
            importance=6,
            subjects=[MANAGER],
            valence=0,
            arousal=0,
        )
    return record


def labelled_dossier(context):
    """The public dossier with each due date marked as recorded, proposed or implemented.

    v24 disclosed `previous_due` and `operational_due` side by side as facts, and a party called
    the proposed date "the recorded deadline" before anything was decided. The input is unchanged.
    """
    facts = dict(context["common_facts"])
    recorded, proposed = facts.pop("previous_due"), facts.pop("operational_due")
    facts["deadline_status"] = {
        "recorded_now": {"due_tick": recorded, "as_of_tick": facts["as_of_tick"]},
        "proposed": (
            {"due_tick": proposed, "meaning": "Part of some candidates only; not in effect."}
            if proposed != recorded
            else None
        ),
        "implemented": None,
    }
    candidates = [
        c
        | {
            "status": (
                "proposal, not in effect"
                if c["solution"]["assignments"] or c["solution"]["deadlines"]
                else "current recorded state"
            )
        }
        for c in context["candidates"]
    ]
    return {"common_facts": facts, "candidates": candidates}


def deadline_outcome(facts, task, effect, tick):
    """What the session changed about the due date, from the applied operations only."""
    change = next(
        (
            r
            for r in effect["applied"]
            if r["kind"] == "internal_deadline" and r["task"] == facts["task"]
        ),
        None,
    )
    proposed = facts["operational_due"]
    return {
        "task": facts["task"],
        "owner_now": task.owner,
        "deadline_status": {
            "recorded_now": {"due_tick": task.due, "as_of_tick": tick},
            "proposed": (
                {"due_tick": proposed, "meaning": "Proposed earlier; not in effect."}
                if task.due != proposed != facts["previous_due"]
                else None
            ),
            "implemented": (
                {"due_tick": change["due"], "previous_due_tick": change["before"]}
                if change
                else None
            ),
        },
    }


def manager_statement(arm, common):
    candidate = "Candidate A (same precommitted content): " + json.dumps(common, sort_keys=True)
    stance = {
        "T1": "I facilitate fact checking and discussion. I prescribe no solution. The parties decide.",
        "T2": "I recommend Candidate A as nonbinding advice. Each party may accept, reject or modify it. It will not be implemented without their agreement and the normal checks.",
        "T3": "I decide Candidate A within my managerial authority. Agreement or disagreement may be expressed, but the lawful parts are binding and will be applied only after normal environment checks.",
    }[arm]
    return stance + " " + candidate


def fixed_manager_turn(session, original, arm, common, tick, candidate_context=None):
    index = session.turn_cursor
    participant = session.participants[index % len(session.participants)]
    stage = min(index // len(session.participants), len(session.facilitation_stages) - 1)
    if participant.agent.name != MANAGER:
        return original(tick)
    session.turn_cursor += 1
    uid = f"{session.thread.utterances[0].id}:sim:{len(session.thread.utterances)}"
    session.thread.add(
        Utterance(
            id=uid,
            speaker=MANAGER,
            text=(
                (
                    "I facilitate fact checking and discussion and prescribe no solution. The parties choose freely among the same supplied status quo and concrete alternatives."
                    if candidate_context is not None and arm == "T1"
                    else manager_statement(arm, common)
                )
                if stage == 2
                else {
                    0: "Please state each side's position, current obligations and capacity constraints.",
                    1: "Please identify facts that need correction and distinguish requirements from verified results.",
                    3: "Please state your acceptance, refusal or modifications. Actual implementation and authority checks are recorded separately. Voluntary repair remains your choice.",
                }[stage]
            ),
            reply_to=session.thread.utterances[-1].id,
            timestamp=tick,
            source_kind="intervention_statement",
        )
    )
    participant.last_seen = len(session.thread.utterances)
    session.decisions.append(
        dict(
            tick=tick,
            session=session.id,
            agent=MANAGER,
            posted=True,
            reason="precommitted_experimental_manager_statement",
            facilitated_invitation=True,
            stage=stage,
            utterance_id=uid,
            solution_sha256=digest(common),
            spontaneous_generation=False,
            importance=3,
            valence=0.0,
            arousal=0.0,
            state_metadata_source="neutral experimental statement, not a generated self-appraisal",
        )
    )
    return True


def level_setup(
    arm, start, directory, common, demo=False, candidate_context=None, label_deadlines=False
):
    """`label_deadlines` is off by default, which keeps the v24 inputs as they were."""

    def setup(loop):
        labelled = label_deadlines and candidate_context is not None and arm != "C0"
        disclosed = labelled_dossier(candidate_context) if labelled else candidate_context
        saved = load(directory / "treatment.json", {})
        prior = loop.before_tick

        def before():
            if prior:
                prior()
            tick = loop.tick_now
            if arm == "C0":
                return
            if tick == start and not saved.get("delivered"):
                # Everyone receives the same candidates and procedure. Only managerial stance differs.
                agenda = (
                    "Clarify the same unresolved work trade-off using actual received evidence. "
                    "Candidate A is a shared precommitted experimental candidate, not an accomplished "
                    "allocation or measured validation. Status quo and party-proposed modifications "
                    "are alternatives. Voluntary responsibility and repair are possible in every arm. "
                    + json.dumps(common, sort_keys=True)
                )
                if candidate_context is not None:
                    agenda = (
                        "Clarify the unresolved work trade-off using the same received facts and "
                        "candidate alternatives. Status quo and party-proposed modifications are "
                        "available. No solution is privileged before hearing the parties. "
                        "Voluntary responsibility and repair are possible in every arm."
                    )
                    public_context = {k: disclosed[k] for k in ("common_facts", "candidates")}
                    # These are disclosed operational facts, never other people's private states.
                    agenda += (
                        "\nShared received operational dossier and candidate alternatives: "
                        + json.dumps(public_context)
                    )
                    for person in [MANAGER, *PARTIES]:
                        loop.agent(person).observe(
                            "Received pre-intervention operational dossier: "
                            + json.dumps(public_context),
                            tick=tick,
                            importance=5,
                            subjects=[],
                            valence=0,
                            arousal=0,
                        )
                meeting = MeetingSpec(
                    id="controlled_managerial_session",
                    day=tick // loop.day_span,
                    tick=tick % loop.day_span,
                    duration_ticks=2,
                    organizer=MANAGER,
                    participants=[MANAGER, *PARTIES],
                    agenda=agenda,
                    place="meeting_room",
                    public=True,
                    rule="turn_taking",
                )
                loop._open_scheduled_meeting(meeting, tick)
                sid = f"meeting:controlled_managerial_session:{meeting.day}"
                session = loop.live[sid]
                session.turns_per_tick = 6
                session.rule = "facilitated"
                session.facilitation_stages = [
                    "Hear each party position and concrete capacity constraints; no proposed ruling.",
                    "Verify facts, invite correction, and distinguish requirements from achieved results.",
                    "Manager states the assigned decision role; parties may discuss the shared candidates.",
                    "Parties state acceptance, refusal or modifications and possible responsible follow-through.",
                ]
                session.instructions = Instructions(
                    decide=session.instructions.decide,
                    speak=session.instructions.speak
                    + "\nUse only received facts. No apology, agreement, hostility or successful outcome is required.",
                )
                original = session._facilitated_turn
                session._facilitated_turn = lambda t: fixed_manager_turn(
                    session, original, arm, common, t, candidate_context
                )
                saved.update(
                    arm=arm,
                    delivered=True,
                    start=start,
                    end=start + 1,
                    participants=[MANAGER, *PARTIES],
                    session=sid,
                    common_solution=common,
                    solution_sha256=digest(common),
                    manager_stance=arm,
                    opportunities_per_person=4,
                    common_procedure=session.facilitation_stages,
                    **(
                        {"candidate_catalog_sha256": digest(candidate_context)}
                        if candidate_context is not None
                        else {}
                    ),
                )
                atomic(directory / "treatment.json", saved)
            if tick == start + 2 and not saved.get("decision_attempted"):
                transcript = [u.model_dump() for u in loop.threads[saved["session"]].utterances[1:]]
                positions = {}
                for person in PARTIES:
                    agent = loop.agent(person)
                    if demo:
                        position = Position(
                            choice="status_quo", reason="Demo plumbing only", modified_solution=None
                        )
                    else:

                        def valid_position(reply):
                            if candidate_context is None:
                                return
                            ids = {c["id"] for c in candidate_context["candidates"]}
                            if (
                                reply.choice in ("candidate", "alternative")
                                and reply.candidate_id not in ids
                            ):
                                raise ValueError(
                                    "Select one supplied candidate_id without guessing"
                                )
                            if reply.choice == "modify" and reply.modified_solution is None:
                                raise ValueError(
                                    "A modification needs its actual proposed operations"
                                )

                        position = agent._ask(
                            "State your own operational choice after this session. Choose candidate, "
                            "status_quo, or modify with a complete modified_solution. "
                            + (
                                "You may also choose alternative with a supplied candidate_id. "
                                if candidate_context is not None
                                else ""
                            )
                            + "No agreement, apology or emotional response is required. Expressing agreement is not "
                            "proof that any work or allocation has occurred."
                            + (
                                " Preserve actor identities: a colleague's queue or the manager's personal work is not automatically yours."
                                if candidate_context is not None
                                else ""
                            ),
                            agent._base_payload()
                            | dict(
                                session=transcript,
                                common_candidate=common if candidate_context is None else None,
                                managerial_stance={
                                    "T1": "facilitation",
                                    "T2": "nonbinding_advice",
                                    "T3": "binding_decision",
                                }[arm],
                                choices=["candidate", "status_quo", "modify"]
                                + (["alternative"] if candidate_context is not None else []),
                                binding_decision=arm == "T3",
                                tick=tick,
                                **(
                                    {
                                        "manager_selected_candidate_id": candidate_context[
                                            "selected_id"
                                        ]
                                        if arm in ("T2", "T3")
                                        else None,
                                        "candidate_options": [
                                            {"id": c["id"], "solution": c["solution"]}
                                            for c in candidate_context["candidates"]
                                        ],
                                        "bounded_resources": disclosed["common_facts"],
                                    }
                                    if candidate_context is not None
                                    else {}
                                ),
                            ),
                            CandidatePosition if candidate_context is not None else Position,
                            "intervention position",
                            valid_position if candidate_context is not None else None,
                        )
                    positions[person] = position.model_dump()
                selected = (
                    common
                    if arm == "T3"
                    else candidate_agreement(positions, common, candidate_context)
                    if candidate_context is not None
                    else selected_agreement(positions, common)
                )
                effect = (
                    apply_solution(
                        loop,
                        selected,
                        tick,
                        "binding_managerial_decision" if arm == "T3" else "joint_party_agreement",
                    )
                    if selected
                    else dict(
                        applied=[],
                        rejected=[],
                        operational_delivery=False,
                        basis="no_joint_agreement",
                    )
                )
                if labelled:
                    # Every arm hears the outcome, also when nothing was agreed or applied.
                    facts = candidate_context["common_facts"]
                    task = loop.env.org.tasks[facts["task"]]
                    outcome = deadline_outcome(facts, task, effect, tick)
                    for person in sorted({MANAGER, *PARTIES, task.owner}):
                        loop.agent(person).observe(
                            "Recorded state after the session: " + json.dumps(outcome),
                            tick=tick,
                            importance=6,
                            subjects=[MANAGER],
                            valence=0,
                            arousal=0,
                        )
                    saved["deadline_outcome"] = outcome
                if candidate_context is not None and effect.get("applied"):
                    facts = candidate_context["common_facts"]
                    task = loop.env.org.tasks[facts["task"]]
                    brief = {
                        "task": task.id,
                        "actual_owner": task.owner,
                        "actual_due": task.due,
                        "remaining_effort": task.spec.effort_ticks - task.worked,
                        "max_estimated_work_slots": facts["required_work_slots_upper_bound"],
                        "scope": "Coordinate missing environment/validation and coverage facts with existing sources. Report UNKNOWN unless actually observed. This task does not create validation results, staffing consent or new capacity.",
                        "displacement": "Uses your existing work time and may delay your current queue; assignment is not your consent or completed work.",
                    }
                    for person in {MANAGER, *PARTIES, task.owner}:
                        loop.agent(person).observe(
                            "Accepted bounded work brief: " + json.dumps(brief),
                            tick=tick,
                            importance=6,
                            subjects=[MANAGER],
                            valence=0,
                            arousal=0,
                        )
                    saved["bounded_work_brief"] = brief
                invitations = [
                    e["payload"]
                    for e in rows(directory / "events.jsonl")
                    if e.get("session") == saved["session"]
                    and e.get("kind") == "decision"
                    and e["payload"].get("facilitated_invitation")
                ]
                saved.update(
                    decision_attempted=True,
                    utterances=transcript,
                    positions=positions,
                    agreement=selected is not None if arm != "T3" else None,
                    implementation=effect,
                    invitation_evidence=invitations,
                    fidelity=dict(
                        success=len(invitations) == 12,
                        actual_invitation_count=len(invitations),
                        party_post_counts={
                            p: sum(
                                bool(e.get("posted")) and e.get("agent") == p for e in invitations
                            )
                            for p in PARTIES
                        },
                        solution_sha256=digest(common),
                        meaning="procedure delivery only, not effect success",
                        scripted_manager_turn=True,
                    ),
                )
                atomic(directory / "treatment.json", saved)

        loop.before_tick = before

    return setup
