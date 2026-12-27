# ruff: noqa: E501  (predefined candidate audit descriptions)
"""Deterministic candidate construction from a frozen actual operational state.

No LLM calls, invented staff, new measured facts, workload changes, or outcome-based ranking.
"""

import argparse
import json
import math
import random
import tempfile
from pathlib import Path

from conflict_sim.agent import Agent
from conflict_sim.environment import Environment
from conflict_sim.intervention_levels import apply_solution
from conflict_sim.intervention_trial import atomic, digest
from conflict_sim.loop import Loop
from conflict_sim.models import Action, Config
from conflict_sim.storage import RunWriter, read_memory

REPO = Path(__file__).resolve().parents[1]
OLD = REPO / "runs/autonomous-interventions-20261227"


class NoAPI:
    def complete(self, **kw):
        raise AssertionError("Candidate audit must never call an API")

    def embed(self, *a, **kw):
        raise AssertionError("Candidate audit must never embed")


def build_loop(source, folder, cfg, state):
    backend = NoAPI()
    loop = Loop(
        cfg,
        [Agent(a, cfg, backend) for a in cfg.agents],
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(1),
        RunWriter(folder),
    )
    loop.restore(state, read_memory(source, readonly=True))
    loop.env.org.now = state["tick"]
    return loop


def free_slots(cfg, person, start, end):
    blocks = list(cfg.scenario.meetings) + list(cfg.weekly_operations.blocks)
    lunch = cfg.weekly_operations.lunch_start_tick
    result = []
    for tick in range(start, end):
        day, within = divmod(tick, cfg.ticks_per_day)
        if within in (0, cfg.ticks_per_day - 1) or lunch <= within < lunch + 4:
            continue
        if any(
            person in b.participants
            and b.day == day
            and b.tick <= within < b.tick + b.duration_ticks
            for b in blocks
        ):
            continue
        result.append(tick)
    return result


def changed_signature(plan):
    return dict(
        ruling=plan["ruling"],
        assignments=sorted(plan["assignments"], key=lambda x: (x["task"], x["target"])),
        deadlines=sorted(plan["deadlines"], key=lambda x: (x["task"], x["due"])),
    )


def audit():
    source = OLD / "bridge"
    state = json.loads((source / "FINAL.json").read_text())
    cfg = Config.model_validate(json.loads((OLD / "branches/C0/resolved_config.json").read_text()))
    at = state["tick"]
    apply_tick = at + 2
    with tempfile.TemporaryDirectory(prefix="v24-audit-") as scratch:
        loop = build_loop(source, Path(scratch) / "initial", cfg, state)
        try:
            arrived = [
                t for t in loop.env.org.tasks.values() if loop.env.org.arrived(t) and not t.done
            ]
            deferred = [
                t
                for t in arrived
                if (t.activation or {}).get("choice") == "defer_for_evidence"
                and t.lifecycle != "review"
                and t.remaining <= 4
            ]
            if not deferred:
                raise ValueError(
                    "No actually activated bounded information task; cannot invent one"
                )
            task = min(deferred, key=lambda t: (t.remaining, t.due, t.id))
            owner = task.owner
            meetings = [
                b.day * cfg.ticks_per_day + b.tick
                for b in cfg.weekly_operations.blocks + cfg.scenario.meetings
                if "engineering_coordination" in b.id
                and owner in b.participants
                and b.day * cfg.ticks_per_day + b.tick > apply_tick
            ]
            due = min(task.due, min(meetings) - 2) if meetings else task.due
            required = math.ceil(
                (task.spec.effort_ticks - task.worked)
                / ((1 - cfg.stress_work_penalty) * cfg.interrupted_work_rate)
            )
            queues = {
                a.name: [
                    dict(
                        task=t.id,
                        remaining_effort=round(t.spec.effort_ticks - t.worked, 4),
                        due=t.due,
                        depends_on=list(t.spec.depends_on),
                        lifecycle=t.lifecycle,
                    )
                    for t in arrived
                    if a.name in t.workers
                ]
                for a in cfg.agents
            }
            facts = dict(
                as_of_tick=at,
                task=task.id,
                scope=task.spec.description,
                activation=task.activation,
                owner=owner,
                remaining_effort_ticks=task.spec.effort_ticks - task.worked,
                previous_due=task.due,
                operational_due=due,
                existing_coordination_tick=min(meetings) if meetings else None,
                required_work_slots_upper_bound=required,
                min_work_rate=(1 - cfg.stress_work_penalty) * cfg.interrupted_work_rate,
                resource_meaning="Effort and opportunity cost, not extra capacity or observed test results.",
                staff=[
                    dict(id=a.name, title=a.title, skills=a.skills, queue=queues[a.name])
                    for a in cfg.agents
                ],
            )
            candidates = [
                dict(
                    id="status_quo",
                    feasible=True,
                    active=False,
                    solution=dict(
                        ruling="retain",
                        rationale="Keep existing owners, deadlines and workload.",
                        assignments=[],
                        deadlines=[],
                    ),
                )
            ]
            rejected = []
            skills = {
                "technical_risk",
                "quality_reporting",
                "integration_testing",
                "failure_analysis",
            }
            for spec in cfg.agents:
                if not skills.intersection(spec.skills):
                    continue
                queue = queues[spec.name]
                slots = free_slots(cfg, spec.name, apply_tick, due)
                reason = []
                if any(q["due"] < apply_tick and q["remaining_effort"] > 0 for q in queue):
                    reason.append("Existing overdue queue; do not add a new noncritical duty")
                if len(slots) < required:
                    reason.append("Insufficient conservative scheduled capacity")
                if not loop.env.org.can("HDS-001", "assign", task.spec.authority_scope):
                    reason.append("No manager authority")
                if reason:
                    rejected.append(dict(target=spec.name, reasons=reason))
                    continue
                plan = dict(
                    ruling="change",
                    rationale=f"Complete bounded evidence coordination for the recorded deferral before the existing engineering coordination. {spec.name} performs at most {required} work slots for {task.spec.effort_ticks - task.worked:g} remaining effort ticks; this displaces their current queue time and does not validate performance, create support coverage or imply consent. Unknown findings must remain UNKNOWN.",
                    assignments=[]
                    if spec.name == owner
                    else [dict(task=task.id, target=spec.name)],
                    deadlines=[] if due == task.due else [dict(task=task.id, due=due)],
                )
                if not plan["assignments"] and not plan["deadlines"]:
                    continue
                cid = "bound_" + spec.name
                candidate = dict(
                    id=cid,
                    active=True,
                    solution=plan,
                    target=spec.name,
                    conservative_free_slots=slots,
                    work_slot_bound=required,
                    completion_tick_upper_bound=slots[required - 1] + 1,
                    existing_remaining_effort=sum(q["remaining_effort"] for q in queue),
                )
                check = build_loop(source, Path(scratch) / cid, cfg, state)
                try:
                    before = check.env.org.tasks[task.id].snapshot()
                    effect = apply_solution(check, plan, apply_tick, "free_candidate_validation")
                    if not effect["applied"] or effect["rejected"]:
                        rejected.append(
                            dict(
                                target=spec.name,
                                reasons=["Native environment application rejected"],
                                effect=effect,
                            )
                        )
                        continue
                    t = check.env.org.tasks[task.id]
                    assert t.worked == before["worked"] and t.worked_by == before["worked_by"]
                    assert t.owner == spec.name and t.due == due
                    progress_before = t.worked
                    check.env.office.location[spec.name] = "office"
                    for tick in slots[:required]:
                        if t.done:
                            break
                        a = Action(
                            kind="work",
                            task=t.id,
                            expression="neutral",
                            reflection="NoAPI functional work, not model behavior",
                            importance=1,
                            valence=0,
                            arousal=0,
                        )
                        assert (
                            check.env.apply(
                                spec.name,
                                a,
                                tick,
                                work_rate=(1 - cfg.stress_work_penalty) * cfg.interrupted_work_rate,
                            )
                            is None
                        )
                    assert t.done and t.worked > progress_before
                    for tid, old in state["env"]["org"]["tasks"].items():
                        if tid != task.id:
                            actual = check.env.org.tasks[tid]
                            assert (
                                actual.owner == old["owner"]
                                and actual.due == old["due"]
                                and actual.worked == old["worked"]
                            )
                    candidate.update(
                        feasible=True,
                        free_verification=dict(
                            effect=effect,
                            completed_within_work_slot_bound=True,
                            other_tasks_unchanged=True,
                            model_behavior_measured=False,
                        ),
                    )
                    candidates.append(candidate)
                finally:
                    check.close()
                    check.writer.close()
            active = [c for c in candidates if c.get("active") and c.get("feasible")]
            if not active:
                raise ValueError("No safe non-noop candidate. Do not manufacture one")
            selected = min(
                active,
                key=lambda c: (
                    c["completion_tick_upper_bound"],
                    c["existing_remaining_effort"],
                    c["target"],
                ),
            )
            return dict(
                version="actionable_candidate_catalog_v1",
                checkpoint_sha256=digest(state),
                as_of_tick=at,
                rule="Before LLM outcomes: arrived open bounded clarification only; authority, actual existing role/skills, no added load to overdue queues, worst-rate calendar capacity before next existing coordination minus two ticks. Rank by earliest conservative completion, then smaller existing remaining effort, then canonical ID.",
                common_facts=facts,
                candidates=candidates,
                selected_id=selected["id"],
                selected_solution=selected["solution"],
                rejected=rejected,
                boundary="This is real reassignment/prioritization of an existing information task, not measured validation. No future/dormant task activation, new staff, new facts, performance claims or psychological outcomes.",
            )
        finally:
            loop.close()
            loop.writer.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit()
    atomic(args.output, result)
    print(
        json.dumps(
            dict(
                selected=result["selected_id"],
                solution=result["selected_solution"],
                feasible=[c["id"] for c in result["candidates"]],
                rejected=result["rejected"],
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
