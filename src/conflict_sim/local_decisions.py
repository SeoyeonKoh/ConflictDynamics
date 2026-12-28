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
    if loop.cfg.integrated_operational_context:
        facts = agent._base_payload() | facts
        facts["recent_direct_interactions"] = [
            {"id": r.id, "tick": r.created_tick, "subjects": r.subjects, "text": r.description}
            for r in agent.memory.records
            if r.created_tick <= loop.tick_now
            and r.type == "utterance"
            and (r.description.startswith("I said:") or " said:" in r.description)
        ][-10:]
        facts["execution_contract"] = (
            "This is an executable local choice; speech and document approval alone do not "
            "activate it. Consider your received interaction and the prior recorded choice. "
            "You may retain, change or defer; explain a change of position rather than inventing "
            "earlier execution. The local response task is not measured validation or staffing."
        )
    if loop.cfg.decision_scope_grounding:
        facts["action_scope"] = {
            "maintain_full_acceptance": "Keep the external acceptance requirement in place; not a readiness claim.",  # noqa: E501
            "offer_conditional_path": "Offer an internal contingent path; not a customer waiver or launch approval.",  # noqa: E501
            "protect_existing_delivery": "Retain the existing owned queue; requires no new portfolio approval.",  # noqa: E501
            "offer_bounded_validation": "Authorize the bounded preparation task within Engineering; not measured results or opening coverage.",  # noqa: E501
            "defer_for_evidence": "Name a concrete missing fact for this LOCAL action, evidence owner and revisit trigger. Future launch evidence is not automatically prerequisite to choosing a local preparation/retain action.",  # noqa: E501
        }
        facts["scope_boundary"] = (
            "Choose local work/position, not readiness or a customer commitment. It is legitimate to defer but explain why the missing fact prevents this specific local action."  # noqa: E501
        )
    if loop.cfg.operational_decision_context:
        from .agent.workflow import role_context

        facts["role_action_ledger"] = role_context(agent)
    schema = create_model(
        "LocalTeamChoice", choice=(Literal[tuple(ROLES[person])], ...), reason=(str, ...)
    )
    if loop.cfg.decision_scope_grounding:
        schema = create_model(
            "LocalTeamChoice",
            choice=(Literal[tuple(ROLES[person])], ...),
            reason=(str, ...),
            missing_fact=(str, ...),
            evidence_owner=(str, ...),
            revisit_trigger=(str, ...),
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
            and (loop.cfg.person_attribution_context or not t.done)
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
    if loop.cfg.operational_decision_context:
        row.update(
            action_type="local_position_or_preparation",
            authority_owner=person,
            already_decided_as_of=tick,
            response_task_owner=(duplicate or own_task).owner,
            proposed_operational_owner=None,
            accepted_operational_owner=None,
            operational_owner_status="not_established_by_this_local_choice",
        )
    if loop.cfg.decision_scope_grounding:
        row["evidence_plan"] = {
            k: getattr(result, k, "") for k in ("missing_fact", "evidence_owner", "revisit_trigger")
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
    if loop.cfg.operational_decision_context:
        for name in ("HDS-001", "HDS-002", "HDS-003", "HDS-005", "HDS-006"):
            loop.agent(name)._decision_records[key] = dict(row)
        loop.agent("HDS-001").observe(
            "Received local decision record: " + json.dumps(row),
            tick=tick,
            type="observation",
            importance=7,
            subjects=[person],
        )
    loop._task_receipt(row["task"], tick)


def decide_local_work(loop, tick):
    if loop.cfg.decision_scope_grounding:
        people = []
        for person in ROLES:
            if tick == 22 and f"0:{person}" not in loop.local_choices:
                people.append((person, 0))
            elif (
                tick >= loop.cfg.decision_recheck_min_tick
                and f"0:{person}" in loop.local_choices
                and f"1:{person}" not in loop.local_choices
            ):
                prior = loop.local_choices[f"0:{person}"]
                if (
                    loop.cfg.independent_decision_recheck
                    or loop.env.org.tasks[prior["task"]].done
                    or tick >= 64
                ):
                    people.append((person, 1))
        choices = loop._judge([lambda p=p, c=c: choose(loop, p, c) for p, c in people])
        for (person, cycle), result in zip(people, choices):
            apply_choice(loop, person, cycle, result, tick)
        return
    cycle = {22: 0, 38: 1}.get(tick)
    if cycle is None:
        return
    people = [person for person in ROLES if f"{cycle}:{person}" not in loop.local_choices]
    choices = loop._judge([lambda person=person: choose(loop, person, cycle) for person in people])
    # Both choices see the same observed prior state, then apply in a fixed order.
    for person, result in zip(people, choices):
        apply_choice(loop, person, cycle, result, tick)


def configure_v17(cfg, recheck_min_tick=38):
    cfg = configure_v16(cfg)
    data = cfg.model_dump()
    data.update(decision_scope_grounding=True, decision_recheck_min_tick=recheck_min_tick)
    data["scenario"]["id"] = f"release_quality_v17_recheck_{recheck_min_tick}"
    for a in data["agents"]:
        if a["name"] in ROLES:
            a["backstory"].append(
                "Your local decision concerns preparation/requirements or retaining an existing queue, not certifying launch. You may retain an existing position or authorize bounded preparation without pretending unknown results or customer consent exist. Portfolio reassignment remains with Minjae Kim, Team Manager. A valid deferral must state the missing local fact and review trigger; it is not prohibited."  # noqa: E501
            )
    from .models import Config

    return Config.model_validate(data)


def configure_v18(cfg, recheck_min_tick=38):
    cfg = configure_v17(cfg, recheck_min_tick)
    data = cfg.model_dump()
    data["person_attribution_context"] = True
    data["scenario"]["id"] = "release_quality_v18_actor_context_en"
    # Same experimental trait values for directly exposed workers; no increased weights.
    for worker, lead in [("HDS-003", "HDS-002"), ("HDS-006", "HDS-005"), ("HDS-008", "HDS-005")]:
        data["cognitive_bias"][worker] = dict(data["cognitive_bias"][lead])
    for meeting in data["scenario"]["meetings"]:
        if meeting["id"].startswith("interteam_reply") or meeting["id"] in {
            "progress_check",
            "formation_review",
        }:
            meeting["agenda"] = (
                "Discuss one still-unresolved local request using received work records. "
                "The actual lead can accept, decline, retain a position or offer an alternative "
                "within their remit; assigned workers explain their own work "
                "and practical effects. "
                "Respond to the counterpart's position rather than only reciting readiness status. "
                "If relevant, explain how the observed interaction affects future collaboration. "
                "Your interpretation and agreement remain your own; no emotion, blame or outcome "
                "is required. Name who decides and who performs; do not imply customer consent."
            )
    from .models import Config

    return Config.model_validate(data)


def configure_v19(cfg, recheck_min_tick=38, *, early_calendar=True, incremental_appraisal=True):
    cfg = configure_v18(cfg, recheck_min_tick)
    data = cfg.model_dump()
    data["scenario"]["id"] = "release_quality_v19_early_adaptation_calibrated_appraisal_en"
    data["incremental_appraisal_calibration"] = incremental_appraisal
    if not early_calendar:
        from .models import Config

        return Config.model_validate(data)
    tasks = {t["id"]: t for t in data["environment"]["org"]["tasks"]}
    work_slots = [
        (0, 22, 2),
        (0, 28, 4),
        (1, 0, 4),
        (1, 6, 6),
        (1, 14, 2),
        (1, 20, 4),
        (1, 28, 4),
        (2, 0, 4),
        (2, 6, 6),
    ]
    review_slots = [(1, 14, 2), (1, 26, 2), (2, 14, 2), (2, 20, 2)]
    for key in ("X-plan-rework", "X-eng-rework"):
        task = tasks[key]
        task["arrives"] = 22
        task["due"] = 46
        # Original effort, predecessors, reviewers and free review decision are unchanged.
        for i, (day, tick, duration) in enumerate(work_slots):
            data["weekly_operations"]["blocks"].append(
                {
                    "id": f"adaptation-work-{key}-{i}",
                    "day": day,
                    "tick": tick,
                    "duration_ticks": duration,
                    "participants": [task["owner"]],
                    "kind": "preparation",
                    "task": key,
                    "release_when_unavailable": True,
                    "text": "Protected response or genuine revision to the received proposal. "
                    "This consumes existing work time and delays other work. If unavailable, "
                    "awaiting review or complete, release to other assigned work.",
                }
            )
        for i, (day, tick, duration) in enumerate(review_slots):
            data["weekly_operations"]["blocks"].append(
                {
                    "id": f"adaptation-review-{key}-{i}",
                    "day": day,
                    "tick": tick,
                    "duration_ticks": duration,
                    "participants": list(task["reviewers"]),
                    "kind": "task_review",
                    "task": key,
                    "release_when_unavailable": True,
                    "text": "Review the actual received adaptation: approve, request a specific "
                    "correction or defer. No outcome required; if not ready, release the slot.",
                }
            )
    data["environment"]["weekly_operations"] = data["weekly_operations"]
    from .models import Config

    return Config.model_validate(data)


def configure_v20(
    cfg,
    recheck_min_tick=38,
    *,
    source_grounding=True,
    appraisal_evidence=True,
    operational_context=True,
    early_calendar=True,
    incremental_appraisal=True,
):
    """Independent provenance, measurement and authority treatments; no outcome targets."""
    cfg = configure_v19(
        cfg,
        recheck_min_tick,
        early_calendar=early_calendar,
        incremental_appraisal=incremental_appraisal,
    )
    data = cfg.model_dump()
    data["scenario"]["id"] = "release_quality_v20_evidence_authority_en"
    data.update(
        source_grounding=source_grounding,
        appraisal_evidence_grounding=appraisal_evidence,
        operational_decision_context=operational_context,
    )
    for task in data["environment"]["org"]["tasks"]:
        if task["id"].startswith("X-"):
            task["artifact_type"] = "proposal"
    from .models import Config

    return Config.model_validate(data)


def configure_v21(cfg, recheck_min_tick=38):
    """Align information and decision opportunity; no change to choices, costs or sentiment."""
    cfg = configure_v20(cfg, recheck_min_tick)
    return cfg.model_copy(
        update={
            "integrated_operational_context": True,
            "independent_decision_recheck": True,
            "scenario": cfg.scenario.model_copy(
                update={"id": "release_quality_v21_integrated_decisions_en"}
            ),
        }
    )


def configure_v22(cfg, recheck_min_tick=38):
    """Executable, authority-checked proposals and reassignment; no imposed allocation."""
    cfg = configure_v21(cfg, recheck_min_tick)
    return cfg.model_copy(
        update={
            "received_allocation_actions": True,
            "environment": cfg.environment.model_copy(update={"allow_owned_reassignment": True}),
            "scenario": cfg.scenario.model_copy(
                update={"id": "release_quality_v22_executable_allocation_en"}
            ),
        }
    )
