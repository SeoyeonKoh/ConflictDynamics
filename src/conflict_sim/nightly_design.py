"""Frozen 2x2 bundles and observed organizational events; no scripted conflict."""

from .company_runtime import build_company_config
from .models import Config, TaskSpec

CONDITIONS = {"A": (False, False), "B": (True, False), "C": (False, True), "D": (True, True)}
LEADS = ("HDS-002", "HDS-005")
BASE = "release_quality_v14_early_exchange_bias_en"


def build_condition(
    condition,
    seed,
    backend="openai",
    run_cap=9_000_000,
    bias_parameters=None,
    maintenance_effort_ticks=32,
    maintenance_due=60,
):
    structure, bias = CONDITIONS[condition]
    cfg = build_company_config(BASE, backend=backend)
    data = cfg.model_dump()
    data["scenario"]["id"] = f"release_quality_v15_factorial_{condition}"
    data.update(
        random_seed=seed,
        max_days=3,
        end_tick_exclusive=None,
        flex=True,
        flex_fallback=False,
        max_total_tokens=run_cap,
        workers=4,
        trial_safe_plans=True,
        experience_protocol=True,
    )
    data["environment"]["uncapped_review_tasks"] = [
        t.id for t in cfg.environment.org.tasks if t.id.startswith("X-")
    ]
    # Common measurement instrumentation; A is a prospective v14-derived control, not old data.
    data["organizational_kpis"] = {
        "HDS-002": ["Q-ready", "Q-full"],
        "HDS-005": ["Q-existing", "Q-perf", "Q-implementation"],
    }
    if bias:
        for person in LEADS:
            data["cognitive_bias"][person].update(
                bias_parameters
                or dict(
                    initial_activation=0.45,
                    hostile_attribution=0.80,
                    confirmation=0.80,
                    self_protection=0.70,
                )
            )
            data["cognitive_bias"][person]["observed_pressure_enabled"] = True
    if structure:
        protected = ["Q-existing", "Q-perf", "Q-implementation", "Q-qa"]
        data["environment"]["protected_deadlines"] = protected
        data["environment"]["skill_checked_tasks"] = ["Q-perf", "Q-implementation", "Q-qa"]
        for task in data["environment"]["org"]["tasks"]:
            if task["id"] in data["environment"]["skill_checked_tasks"]:
                owner = next(a for a in cfg.agents if a.name == task["owner"])
                task["skills"] = list(owner.skills)[:1]
        # Real queues consume single-person work ticks. Existing meeting/lunch time stays fixed.
        for person, key, skill in [
            ("HDS-006", "backend", "backend"),
            ("HDS-008", "web", "frontend"),
        ]:
            existing = next(a for a in cfg.agents if a.name == person)
            skills = list(existing.skills)[:1] or [skill]
            task = TaskSpec(
                id=f"W-external-{key}",
                owner=person,
                effort_ticks=maintenance_effort_ticks,
                due=maintenance_due,
                description="Previously contracted production maintenance, separate from release; "
                "completion and delay are recorded against the existing Engineering commitment.",
                skills=skills,
                materials=f"One existing engineer, no extra staff. "
                f"Delivery due t{maintenance_due}. "
                "Any release work uses the same person's work ticks; no simulated customer waiver.",
            )
            data["environment"]["org"]["tasks"].append(task.model_dump())
            data["environment"]["protected_deadlines"].append(task.id)
            data["environment"]["skill_checked_tasks"].append(task.id)
            data["organizational_kpis"]["HDS-005"].append(task.id)
        for lead in LEADS:
            card = next(a for a in data["agents"] if a["name"] == lead)
            card["backstory"] = list(card.get("backstory", [])) + [
                "The customer opening on business day7 and payment on day5 remain external "
                "obligations. Internal agreement cannot amend them. Document approval is not "
                "delivery or a customer waiver. You may make an honest conditional agreement.",
                "Your team's evaluation uses completion and delay of its recorded KPI tasks. "
                "Accepting extra work consumes your team's actual ticks and retains its ownership "
                "and failure responsibility. Public decisions are recorded; reputation may matter "
                "to you, but no emotion, blame, refusal or interpretation is prescribed. "
                "You cannot see the other team's private evaluation "
                "or detailed workload unless told.",
            ]
    return Config.model_validate(data)


def record_experience(loop):
    """Derive one-shot evidence from actual state, never add emotion or change relations."""
    if not loop.cfg.experience_protocol:
        return
    tick = loop.tick_now
    people = (
        sorted(set(LEADS) | set(loop.cfg.cognitive_bias))
        if loop.cfg.person_attribution_context
        else LEADS
    )
    for lead in people:
        agent = loop.agent(lead)
        team = {a.name for a in loop.agents if a.spec.department == agent.spec.department}
        for task in loop.env.org.tasks.values():
            if not loop.env.org.arrived(task):
                continue
            team_work = sum(n for actor, n in task.worked_by.items() if actor in team)
            if loop.cfg.person_attribution_context and lead not in LEADS:
                team_work = task.worked_by.get(lead, 0)
                relevant = task.owner == lead or team_work > 0
            else:
                relevant = task.owner in team or team_work > 0
            if not relevant:
                continue
            events = []
            if task.spec.track_revision_cost and team_work >= 4:
                events.append(("peer_work", 1.0, {"actual_team_work_ticks": team_work}))
            if not task.done and tick > task.due:
                events.append(("delay", 1.0, {"due": task.due, "actual_tick": tick}))
            if task.id in loop.cfg.organizational_kpis.get(lead, []) and not task.done:
                # Optimistic bound: all remaining elapsed ticks are usable; no invented shortfall.
                if task.remaining > max(0, task.due - tick):
                    events.append(
                        (
                            "kpi_threat",
                            1.0,
                            {
                                "remaining_effort": task.remaining,
                                "elapsed_ticks_to_due": max(0, task.due - tick),
                            },
                        )
                    )
            if task.lifecycle == "review" and task.review_tick is not None:
                if tick - task.review_tick >= 8:
                    events.append(("pending_review", 0.5, {"review_since": task.review_tick}))
            for kind, units, facts in events:
                eid = f"{lead}:{task.id}:{kind}"
                if eid in agent._experienced_events:
                    continue
                if loop.cfg.decision_scope_grounding and kind == "peer_work":
                    facts = {
                        "work_threshold_crossed": 4,
                        "observed_team_ticks_at_event": team_work,
                        "count_is_historical_not_current_total": True,
                    }
                row = {
                    "id": eid,
                    "tick": tick,
                    "kind": kind,
                    "task": task.id,
                    "source_key": task.id,
                    "exposure_units": units,
                    "facts": facts | ({"caused_by": task.activation} if task.activation else {}),
                    "interpretation": (
                        "Recorded actions and costs; motives are not determined by this record."
                        if loop.cfg.person_attribution_context
                        else "Observed cost/risk only; no evidence of hostile intent."
                    ),
                }
                agent._experienced_events[eid] = row
                agent.observe(
                    "Observed team work record: " + str(row),
                    tick=tick,
                    importance=5,
                    valence=0,
                    arousal=0,
                    subjects=[task.activation["by"]] if task.activation else [],
                )
                loop._log(tick, "organizational_experience", actor=lead, payload=row)
