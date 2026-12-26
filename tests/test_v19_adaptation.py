import json
from collections import Counter
from types import SimpleNamespace

import pytest
from test_v16_fixes import world
from test_v17_adaptive import V17Fixture
from test_v18_actor_context import prepare

from conflict_sim.local_decisions import configure_v18, configure_v19
from conflict_sim.models import Outcome, TaskReviewDecision, Thread, Utterance
from conflict_sim.nightly_design import build_condition


class AdaptationFixture(V17Fixture):
    def complete(self, **request):
        schema = request.get("schema")
        if schema and schema.__name__ == "TaskReviewDecision":
            task = json.loads(request["prompt"])["review_task"]
            reject = task["id"].endswith("-rework") and not task.get("rejections")
            return json.dumps(
                dict(
                    decision="reject" if reject else "approve",
                    reason="Demo-only specific correction."
                    if reject
                    else "Demo-only usable proposal.",
                )
            )
        return super().complete(**request)


def test_v19_keeps_roles_and_effort_but_advances_real_opportunities():
    old = configure_v18(build_condition("D", 1401, "demo"))
    new = configure_v19(build_condition("D", 1401, "demo"))
    assert new.person_attribution_context and new.incremental_appraisal_calibration
    assert new.cognitive_bias == old.cognitive_bias
    for key in ("X-plan-rework", "X-eng-rework"):
        a = next(t for t in old.environment.org.tasks if t.id == key)
        b = next(t for t in new.environment.org.tasks if t.id == key)
        assert b.arrives == 22 and b.due == 46
        assert b.effort_ticks == a.effort_ticks and b.depends_on == a.depends_on
        assert b.reviewers == a.reviewers
    assert all(
        b.release_when_unavailable
        for b in new.weekly_operations.blocks
        if b.id.startswith("adaptation-")
    )


@pytest.mark.parametrize("choice", ["approve", "reject", "defer"])
def test_generated_review_outcome_remains_free(tmp_path, monkeypatch, choice):
    w = world(tmp_path)
    try:
        w.cfg = configure_v19(build_condition("D", 1401, "demo"))
        for a in w.agents:
            a.config = w.cfg
        t = w.env.org.tasks["X-eng-rework"]
        t.lifecycle = "review"
        t.review_round = 1
        t.document = "Demo proposal"
        t.worked = t.spec.effort_ticks
        w.env.advance(46)
        w.env.office.location["HDS-002"] = "office"
        monkeypatch.setattr(
            w.agent("HDS-002"),
            "review_task",
            lambda *a: TaskReviewDecision(decision=choice, reason="Demo fixture within role."),
        )
        w._calendar(46, 1)
        assert t.done == (choice == "approve")
        assert bool(t.rejections) == (choice == "reject")
        if choice == "reject":
            w.env.org.tasks["X-plan"].done_tick = 20
            w.env.office.location["HDS-006"] = "office"
            for tick in range(52, 56):
                w.env.advance(tick)
                w._calendar(tick, 1)
            assert t.rejections[0]["actual_revision_work_ticks"] > 0
    finally:
        w.close()
        w.writer.close()


def test_incremental_rubric_restored_without_forcing_negative_score(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        prepare(w)
        w.cfg = configure_v19(build_condition("D", 1401, "demo"))
        a = w.agent("HDS-003")
        a.config = w.cfg
        seen = {}

        def ask(instructions, payload, *args):
            seen.update(instructions=instructions, payload=payload)
            return SimpleNamespace(
                appraisals=[
                    SimpleNamespace(
                        person="HDS-005",
                        valence=0.3,
                        arousal=0.1,
                        reason="New concrete help was received.",
                    )
                ]
            )

        monkeypatch.setattr(a, "_ask", ask)
        thread = Thread(
            [Utterance(id="s", speaker="HDS-005", text="New help.", reply_to=None, timestamp=40)]
        )
        result = a.appraise(thread, Outcome(session_id="s", public=True), 40)
        assert "ordinarily neutral" in seen["instructions"]
        assert "not the prior relationship again" in seen["instructions"]
        assert result.received[0].valence == 0.3
        assert seen["payload"]["role_action_ledger"]["you_are"] == a.name
    finally:
        w.close()
        w.writer.close()


def test_full_demo_prepares_adaptations_early_without_double_work(tmp_path, monkeypatch):
    from test_nightly import plan

    import conflict_sim.experiment as experiment
    from conflict_sim.nightly import Batch

    monkeypatch.setattr(experiment, "DemoBackend", AdaptationFixture)
    cfg = configure_v19(build_condition("D", 1401, "demo"))
    b = Batch(tmp_path, plan(revision="v16", conditions=["D"], budget_parent=None))
    folder = tmp_path / "pilot/replicate-1"
    assert b.run_job("baseline/1", cfg, folder, "D", 1401)
    state = json.loads((folder / "checkpoints/day-999999.json").read_text())
    assert state["tick"] == 96
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
    for key in ["X-plan-rework", "X-eng-rework"]:
        ready = [
            e["tick"]
            for e in events
            if e["actor"] == key and e["payload"].get("change") == "review"
        ]
        assert ready and min(ready) < 64
    work = Counter(
        (e["tick"], e["actor"])
        for e in events
        if e["kind"] == "action" and e["payload"].get("kind") == "work"
    )
    assert max(work.values()) == 1


def test_unknown_charge_reserve_is_counted_on_resume_but_not_actual_usage(tmp_path):
    from conflict_sim.intervention_trial import SharedBudget, uncertainty_tokens, usage_in

    (tmp_path / "budget_uncertainty.json").write_text(json.dumps({"reserved_tokens": 39573}))
    budget = SharedBudget(tmp_path, 12015948, 9000000)
    assert budget.previous == 39573 and uncertainty_tokens(tmp_path) == 39573
    assert usage_in(tmp_path)["total"] == 0
    (tmp_path / "budget_uncertainty.json").write_text(json.dumps({"reserved_tokens": -1}))
    with pytest.raises(ValueError):
        SharedBudget(tmp_path, 12015948, 9000000)
