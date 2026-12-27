# ruff: noqa: E501  (protocol descriptions)
"""Offline only: restore frozen state and probe intervention transitions; no baseline run."""

import argparse
import hashlib
import json
import math
import tempfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from audit_actionable_candidates import OLD, build_loop

from conflict_sim.intervention_redesign import (
    MANAGER,
    PARTICIPANTS,
    REVIEWS,
    TASK,
    VOTERS,
    Contract,
    available_slots,
)
from conflict_sim.intervention_trial import atomic, digest, load
from conflict_sim.models import Action, Config

REPO = Path(__file__).resolve().parents[1]
SOURCE = OLD / "bridge"
STUDY = REPO / "runs/actionable-interventions-v24-final-20261227"


def fingerprint():
    files = [
        SOURCE / "FINAL.json",
        SOURCE / "memory.sqlite",
        STUDY / "resolved_config.json",
        OLD / "branches/C0/state_window.jsonl",
        STUDY / "protocol.json",
        STUDY / "RESULTS.json",
        STUDY / "candidate_audit.json",
    ]
    return {str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def catalog(cfg, state):
    task = state["env"]["org"]["tasks"][TASK]
    spec = next(t for t in cfg.environment.org.tasks if t.id == TASK)
    needed = math.ceil(
        (spec.effort_ticks - task["worked"])
        / ((1 - cfg.stress_work_penalty) * cfg.interrupted_work_rate)
    )
    recorded_queues = {
        a["id"]: sum(q["remaining_effort"] for q in a["queue"])
        for a in load(STUDY / "candidate_audit.json")["common_facts"]["staff"]
    }
    options = [
        dict(
            id="original_allocation",
            task=TASK,
            owner=task["owner"],
            due=task["due"],
            rationale="Explicit original allocation; not a claim that it is still current after a revision.",
        )
    ]
    for owner in ["HDS-005", "HDS-014"]:
        feasible = []
        for due in range(74, 76):
            # Only known completed conditional blocks are released. In-office review time is counted.
            proxy = SimpleNamespace(
                cfg=cfg,
                day_span=cfg.ticks_per_day,
                env=SimpleNamespace(
                    org=SimpleNamespace(
                        tasks={
                            k: SimpleNamespace(done=v.get("done_tick") is not None)
                            for k, v in state["env"]["org"]["tasks"].items()
                        }
                    )
                ),
            )
            slots = available_slots(proxy, owner, 62, due)
            if len(slots) >= needed:
                feasible.append((due, slots))
        if not feasible:
            raise ValueError(
                "No safe declared deadline for existing recipient; do not invent capacity"
            )
        due, slots = feasible[0]
        options.append(
            dict(
                id="bounded_" + owner,
                task=TASK,
                owner=owner,
                due=due,
                safe_completion_tick=slots[needed - 1] + 1,
                existing_queue_effort=recorded_queues[owner],
                nominal_effort=spec.effort_ticks - task["worked"],
                worst_rate_work_slots=needed,
                existing_free_slots=slots,
                rationale="Existing evidence coordination only; uses existing queue time. "
                "No test result, customer agreement or staffing capacity is created. UNKNOWN stays UNKNOWN.",
            )
        )
    return options


def choice(cid=None):
    return dict(
        choice="candidate" if cid else "keep_current",
        candidate_id=cid,
        reason="Checker input, not LLM behavior",
        modified_solution=None,
    )


def diagnose():
    traces = load(STUDY / "CAUSAL_TRACES.json")
    report = load(STUDY / "RESULTS.json")
    by = {r["arm"]: r for r in report["runs"]}
    qa_appraisals = [
        x for x in traces["T3"]["appraisal_responses"] if x["context"].get("agent") == "HDS-014"
    ]
    return dict(
        source="actual v24 logs, not new generated behavior",
        target_effort=2,
        target_accepted_work={
            a: r["primary"]["target_task"]["actual_worker_ticks"] for a, r in by.items()
        },
        T3_transfer_tick=62,
        T3_manager_reversal_tick=63,
        QA_appraisal_requests=len(qa_appraisals),
        T1_remaining_at_end=2 - by["T1"]["secondary"]["target_task"]["worked_effort_delta"],
        T3_relation_timing=traces["T3"]["temporal_stages"],
        confirmed=[
            "Tiny two-effort-tick target; C0 already completed it naturally at70",
            "T3 transfer lasted one tick, with one QA work tick retained",
            "Recipient QA had no own appraisal request in the observation window",
            "Core relation changes preceded the actual work transfer",
            "T1 did not finish its small residual before observation ended",
        ],
        counterevidence=[
            "T3 already produced negative manager appraisals; emotional neutrality is not universal",
            "Small task alone cannot explain all differences",
            "Deadline88 was not yet reached by76; T1 was not shown to miss its actual deadline",
        ],
        unproven=[
            "A role reminder will prevent reversal",
            "Follow-up dialogue will change relationships",
            "Any treatment is superior",
            "Larger tasks would yield a more valid experiment",
        ],
    )


def validate(output):
    before = fingerprint()
    raw = load(STUDY / "resolved_config.json")
    cfg = Config.model_validate(raw)
    state = load(SOURCE / "FINAL.json")
    assert state["tick"] == 60 and cfg.end_tick_exclusive == 76
    assert not cfg.remaining_work_replan
    options = catalog(cfg, state)
    common = min(
        (o for o in options if o["id"] != "original_allocation"),
        key=lambda o: (o["safe_completion_tick"], o["existing_queue_effort"], o["owner"]),
    )["id"]
    results = {}
    with tempfile.TemporaryDirectory(prefix="intervention-redesign-") as tmp:
        for arm in ["T1", "T2", "T3"]:
            for mode in ["accept", "decline"]:
                folder = Path(tmp) / (arm + mode)
                folder.mkdir()
                w = build_loop(SOURCE, folder, cfg, deepcopy(state))
                try:
                    w.tick_now = 62
                    w.env.org.now = 62
                    c = Contract(w, arm, folder, options, common)
                    positions = {p: choice(common if mode == "accept" else None) for p in VOTERS}
                    effect = c.decide(positions, 62)
                    t = w.env.org.tasks[TASK]
                    results[arm + "_" + mode] = dict(
                        owner=t.owner,
                        due=t.due,
                        worked=t.worked,
                        effect=effect["implemented"],
                        scores_forced=False,
                    )
                    assert t.worked == 0 and t.done_tick is None
                    if arm == "T3" or mode == "accept":
                        assert t.owner == "HDS-014"
                    else:
                        assert t.owner == "HDS-005" and t.due == 88
                finally:
                    w.close()
                    w.writer.close()
        folder = Path(tmp) / "reversal"
        folder.mkdir()
        w = build_loop(SOURCE, folder, cfg, deepcopy(state))
        try:
            w.tick_now = 62
            w.env.org.now = 62
            c = Contract(w, "T3", folder, options, common)
            c.decide({p: choice() for p in VOTERS}, 62)

            def act(kind, target):
                return Action(
                    kind=kind,
                    task=TASK,
                    target=target,
                    place="office",
                    expression="neutral",
                    reflection="Checker native transition",
                    importance=3,
                    valence=0,
                    arousal=0,
                )

            assert w._apply(w.agent("HDS-014"), act("work", "HDS-014"), 65, 2) is None
            worked = dict(w.env.org.tasks[TASK].worked_by)
            assert w._apply(w.agent(MANAGER), act("assign", "HDS-005"), 66, 2) is None
            w.tick_now = 67
            c.monitor(67)
            assert w.env.org.tasks[TASK].owner == "HDS-005"
            assert w.env.org.tasks[TASK].worked_by == worked
            assert c.history[-1]["kind"] == "unregistered_change"
            results["reversal"] = dict(
                allowed=True, recorded=True, previous_work_preserved=True, forced_durability=False
            )
            c.open_meeting(68)
            session = w.live["meeting:contract_68:2"]
            assert set(p.agent.name for p in session.participants) == set(PARTICIPANTS)
            assert session.turns_per_tick == 8 and len(session.facilitation_stages) == 2
            results["post_event_review"] = dict(
                participants=list(PARTICIPANTS),
                turns_per_person=2,
                psychological_response_observed=False,
            )
        finally:
            w.close()
            w.writer.close()
        folder = Path(tmp) / "worst-rate"
        folder.mkdir()
        w = build_loop(SOURCE, folder, cfg, deepcopy(state))
        try:
            w.tick_now = 62
            w.env.org.now = 62
            c = Contract(w, "T3", folder, options, common)
            c.decide({p: choice() for p in VOTERS}, 62)
            selected = next(o for o in options if o["id"] == common)
            slots = selected["existing_free_slots"][: selected["worst_rate_work_slots"]]
            for tick in slots:
                w.env.org.now = tick
                action = Action(
                    kind="work",
                    task=TASK,
                    target=selected["owner"],
                    place="office",
                    expression="neutral",
                    reflection="Checker minimum-rate feasibility only",
                    importance=3,
                    valence=0,
                    arousal=0,
                )
                assert w.env.apply(selected["owner"], action, tick, work_rate=0.35) is None
            assert w.env.org.tasks[TASK].done
            results["minimum_rate_feasibility"] = dict(
                checker_only=True,
                work_rate=0.35,
                actual_llm_behavior=False,
                accepted_slots=slots,
                done_tick=w.env.org.tasks[TASK].done_tick,
            )
        finally:
            w.close()
            w.writer.close()
    after = fingerprint()
    assert before == after
    protocol = dict(
        version="intervention_only_redesign_v25_offline",
        baseline_config_sha256=before[str((STUDY / "resolved_config.json").relative_to(REPO))],
        source_checkpoint_sha256=digest(state),
        source_checkpoint=str(SOURCE / "FINAL.json"),
        start_tick=60,
        end_tick_exclusive=76,
        primary_end_exclusive=72,
        participants=list(PARTICIPANTS),
        voters=list(VOTERS),
        common_candidate=common,
        candidates=options,
        initial_hearing_ticks=[60, 61],
        decision_tick=62,
        review_ticks=list(REVIEWS),
        review_decision_ticks=[t + 1 for t in REVIEWS],
        venue="office",
        common_meeting_staff_ticks=12,
        invitations_per_person=dict(initial=4, post_event=2),
        work_or_emotional_outcomes_forced=False,
        environment_lock_added=False,
        baseline_rerun=False,
        paid_execution=False,
        flex_only_if_separately_authorized=True,
        common_elements=[
            "source state,environment,models,memory and original call policy",
            "all affected stakeholders,agenda,candidates and speaking opportunities",
            "persistent recorded/proposed/implemented state and reasoned revision record",
            "post-event meeting at68; actual work and non-target burden review",
        ],
        unique_elements={
            "T1": "No manager prescription; affected-party agreement",
            "T2": "Common nonbinding recommendation; parties accept/refuse/modify",
            "T3": "Same initial common plan; native authority checks; explicit managerial revisions",
        },
        exclusions=[
            "No baseline/environment/model/memory-parameter modification",
            "Do not enable global remaining_work_replan",
            "No locking the owner,forcing work,adding people/tasks/evidence,or changing scores",
        ],
        interpretation="New intervention package; historical C0 lacks its meetings and information. "
        "T1/T2/T3 mechanism comparisons are primary; C0 is descriptive, one frozen historical trajectory.",
    )
    output.mkdir(parents=True, exist_ok=True)
    atomic(output / "PROTOCOL.json", protocol)
    atomic(output / "DIAGNOSIS.json", diagnose())
    atomic(
        output / "FREE_VALIDATION.json",
        dict(
            api_calls=0,
            baseline_ticks_run=0,
            frozen_inputs_unchanged=before == after,
            fingerprints=before,
            native_probes=results,
            scope="Functional transitions and opportunities only; not actual LLM effects",
        ),
    )
    print(
        json.dumps(
            dict(
                api_calls=0,
                baseline_ticks_run=0,
                unchanged=before == after,
                candidate_deadlines={o["id"]: o["due"] for o in options},
                cases=list(results),
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    validate(p.parse_args().output)
