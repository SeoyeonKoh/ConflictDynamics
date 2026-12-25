"""Opt-in bounded team decisions and incremental work caused by actual choices."""

import json
from typing import Literal

from pydantic import BaseModel, Field, create_model

from .agent import human as hm
from .models import TaskSpec
from .usage_audit import audit_context


class LocalChoice(BaseModel):
    choice: Literal[
        "maintain_full_acceptance",
        "offer_conditional_path",
        "protect_existing_delivery",
        "offer_bounded_validation",
        "defer_for_evidence",
    ]
    reason: str = Field(min_length=1)


ROLES = {
    "HDS-002": ("maintain_full_acceptance", "offer_conditional_path", "defer_for_evidence"),
    "HDS-005": ("protect_existing_delivery", "offer_bounded_validation", "defer_for_evidence"),
}
# Each choice has a bounded procedural consequence, not a mandated response or sentiment.
WORK = {
    "maintain_full_acceptance": (
        "HDS-005",
        4,
        "Engineering impact response to retained full-adoption acceptance criteria",
    ),
    "offer_conditional_path": (
        "HDS-003",
        4,
        "Planning contingent adoption and customer-risk adaptation",
    ),
    "protect_existing_delivery": (
        "HDS-003",
        6,
        "Planning rework of acceptance and training after Engineering retains existing delivery",
    ),
    "offer_bounded_validation": (
        "HDS-006",
        8,
        "Backend bounded validation preparation offered by Engineering",
    ),
    "defer_for_evidence": (None, 2, "Lead evidence clarification for a deferred local decision"),
}


def task_id(person, choice, cycle):
    return f"L-{person.removeprefix('HDS-')}-{choice}-{cycle}"


def configure_v16(cfg):
    data = cfg.model_dump()
    data.update(cost_attribution_grounding=True, local_decisions_enabled=True)
    data["scenario"]["id"] = "release_quality_v16_local_choices_en"
    for person, choices in ROLES.items():
        for choice in choices:
            owner, effort, title = WORK[choice]
            for cycle in (0, 1):
                task = TaskSpec(
                    id=task_id(person, choice, cycle),
                    owner=owner or person,
                    description=f"{title} — decision round {cycle + 1}",
                    effort_ticks=effort,
                    due=58 if cycle == 0 else 88,
                    arrives=1000000,
                    track_revision_cost=True,
                    track_cost_workers=True,
                    handoff_to=["HDS-002", "HDS-003", "HDS-005", "HDS-006"],
                    materials="Dormant until the recorded team choice actually occurs. Incremental "
                    "assessment/preparation only, not measured performance, customer consent or "
                    "a change to any external commitment. "
                    "Work consumes the existing owner's ticks.",
                )
                data["environment"]["org"]["tasks"].append(task.model_dump())
    for task in data["environment"]["org"]["tasks"]:
        if task["track_revision_cost"]:
            task["track_cost_workers"] = True
    for agent in data["agents"]:
        if agent["name"] in ("HDS-002", "HDS-003", "HDS-005", "HDS-006"):
            agent["backstory"] += [
                "Planning owns acceptance criteria and internal contingent adoption options. "
                "Engineering owns retaining its existing queue or offering bounded technical "
                "preparation. Neither local choice changes external promises, adds staff or "
                "requires approval of a package. A retained full-adoption request requires one "
                "bounded Engineering impact response; retaining Engineering delivery requires "
                "Planning to adapt acceptance/training. These are incremental review duties, "
                "not a compelled agreement. Deferring requires the deciding lead to clarify "
                "evidence. A repeated unchanged request with an open response "
                "adds no duplicate task. "
                "Use your actual team choice and actual cost; do not substitute waiting for a "
                "portfolio decision for a local decision you can make. Cooperation and valid "
                "conditional agreements remain possible; no rejection or hostility is required."
            ]
    for meeting in data["scenario"]["meetings"]:
        if meeting["id"].startswith("interteam_reply") or meeting["id"] == "progress_check":
            meeting["agenda"] = (
                "State the local choice you actually made, what response/work it created for "
                "the other team, what your own team has actually performed, and your next "
                "decision within your authority. Distinguish the worker from the requester and "
                "a proposed commitment from a performed action. Do not invent agreement or blame."
            )
    from .models import Config

    return Config.model_validate(data)


def choose(loop, person, cycle):
    agent = loop.agent(person)
    directory = hm.Directory(loop.cfg)
    receipts = hm.task_receipts(directory, agent)
    options = {
        choice: {
            "incremental_work": WORK[choice][2],
            "owner": WORK[choice][0] or person,
            "effort_ticks": WORK[choice][1],
        }
        for choice in ROLES[person]
    }
    facts = {
        "person": directory.who(person),
        "tick": loop.tick_now,
        "cycle": cycle,
        "allowed_choices": options,
        "received_facts": receipts,
        "actual_prior_choices": loop.local_choices,
        "own_team_queue": [
            {"task": t.id, "owner": t.owner, "remaining": t.remaining, "due": t.due}
            for t in loop.env.org.tasks.values()
            if loop.env.org.arrived(t)
            and loop.env.departments.get(t.owner) == agent.spec.department
            and not t.done
        ],
    }
    schema = create_model(
        "LocalTeamChoice", choice=(Literal[tuple(ROLES[person])], ...), reason=(str, ...)
    )
    with audit_context(agent=person, call_type="local_team_decision"):
        result = agent._ask(
            "Choose one allowed local operational action within your role, with a factual reason "
            "in professional English. A task-document approval does not choose this action. "
            "You can retain a requirement, protect existing commitments, offer a bounded path "
            "or defer for evidence. Real costs are specified; no option, refusal, agreement, "
            "blame or emotional response is required. Do not invent another team's consent.",
            facts,
            schema,
            "local team decision",
        )
    if result.choice not in ROLES[person]:
        raise ValueError("Choice outside this lead's remit; do not silently substitute an action")
    return result


def apply_choice(loop, person, cycle, result, tick):
    key = f"{cycle}:{person}"
    if key in loop.local_choices:
        return
    own_task = loop.env.org.tasks[task_id(person, result.choice, cycle)]
    duplicate = next(
        (
            t
            for t in loop.env.org.tasks.values()
            if t.activation
            and t.activation["by"] == person
            and t.activation["choice"] == result.choice
            and not t.done
        ),
        None,
    )
    row = {
        "by": person,
        "choice": result.choice,
        "tick": tick,
        "reason": result.reason,
        "task": duplicate.id if duplicate else own_task.id,
        "new_incremental_task": duplicate is None,
    }
    if not duplicate:
        own_task.activation = {
            "by": person,
            "choice": result.choice,
            "tick": tick,
            "reason": result.reason,
            "cycle": cycle,
        }
        own_task.spec = own_task.spec.model_copy(update={"arrives": tick})
        loop._log(tick, "task", actor=own_task.id, payload={"change": "arrived", "activation": row})
        loop._notice(own_task.id, "arrived", tick)
    loop.local_choices[key] = row
    loop._log(tick, "decision", actor=person, payload={"kind": "local_team_choice", **row})
    # Deliver only to direct participants; these are factual records, not scripted public speech.
    for name in ("HDS-002", "HDS-003", "HDS-005", "HDS-006"):
        loop.agent(name).observe(
            "Recorded local choice: " + json.dumps(row),
            tick=tick,
            importance=7,
            valence=0,
            arousal=0,
            subjects=[person],
        )
    loop._task_receipt(row["task"], tick)


def decide_local_work(loop, tick):
    cycle = {22: 0, 38: 1}.get(tick)
    if cycle is None:
        return
    people = [person for person in ROLES if f"{cycle}:{person}" not in loop.local_choices]
    choices = loop._judge([lambda person=person: choose(loop, person, cycle) for person in people])
    # Both choices see the same observed prior state, then apply in a fixed order.
    for person, result in zip(people, choices):
        apply_choice(loop, person, cycle, result, tick)
