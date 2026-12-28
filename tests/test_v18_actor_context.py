import json

from test_v16_fixes import world
from test_v17_adaptive import V17Fixture

from conflict_sim.agent import workflow
from conflict_sim.local_decisions import LocalChoice, apply_choice, configure_v18
from conflict_sim.nightly_design import build_condition, record_experience


def prepare(w):
    cfg = configure_v18(build_condition("D", 1400, "demo"))
    w.cfg = cfg
    for a in w.agents:
        a.config = cfg
    return cfg


def test_direct_worker_receives_only_own_cost_without_forced_relation(tmp_path):
    w = world(tmp_path)
    try:
        cfg = prepare(w)
        a = w.agent("HDS-003")
        assert cfg.cognitive_bias["HDS-003"] == cfg.cognitive_bias["HDS-002"]
        t = w.env.org.tasks["X-plan-rework"]
        t.worked_by = {"HDS-003": 4}
        # A colleague's work must not leak into the worker's private experience.
        w.env.org.tasks["X-plan"].worked_by = {"HDS-002": 8}
        w.tick_now = 40
        w.env.advance(40)
        before = a.state.snapshot()
        record_experience(w)
        assert any(
            e["task"] == t.id and e["kind"] == "peer_work" for e in a._experienced_events.values()
        )
        assert not any(e["task"] == "X-plan" for e in a._experienced_events.values())
        events = dict(a._experienced_events)
        record_experience(w)
        assert a._experienced_events == events and a.state.snapshot() == before
        assert workflow.bias_context(a)["observed_exposure"] > 0
        assert all("motives are not determined" in e["interpretation"] for e in events.values())
    finally:
        w.close()
        w.writer.close()


def test_actor_owner_ledger_and_factual_only_repair(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        apply_choice(
            w, "HDS-002", 0, LocalChoice(choice="defer_for_evidence", reason="Missing fact."), 22
        )
        a = w.agent("HDS-003")
        ledger = workflow.role_context(a)
        row = ledger["received_actor_records"][-1]
        assert row["operational_decision_by"] == "HDS-002"
        assert row["assigned_worker"] == "HDS-002"
        assert workflow.role_claim_error(
            a, "My local choice is to clarify the customer obligation."
        )
        assert (
            workflow.role_claim_error(a, "Soyeon chose clarification; I continue my own rework.")
            is None
        )
        assert (
            workflow.role_claim_error(w.agent("HDS-002"), "My local choice is to clarify it.")
            is None
        )
        assert a._base_payload()["role_action_ledger"]["you_are"] == "HDS-003"
    finally:
        w.close()
        w.writer.close()


def test_reaffirmation_does_not_duplicate_completed_scope(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        choice = LocalChoice(choice="protect_existing_delivery", reason="Retain queue.")
        apply_choice(w, "HDS-005", 0, choice, 22)
        old = w.local_choices["0:HDS-005"]["task"]
        w.env.org.tasks[old].done_tick = 60
        apply_choice(w, "HDS-005", 1, choice, 61)
        second = w.local_choices["1:HDS-005"]
        assert second["task"] == old and not second["new_incremental_task"]
        assert not w.env.org.arrived(w.env.org.tasks["L-005-protect_existing_delivery-1"])
    finally:
        w.close()
        w.writer.close()


def test_v18_full_96_tick_demo(tmp_path, monkeypatch):
    from test_nightly import plan

    import conflict_sim.experiment as experiment
    from conflict_sim.nightly import Batch

    monkeypatch.setattr(experiment, "DemoBackend", V17Fixture)
    cfg = configure_v18(build_condition("D", 1400, "demo"))
    b = Batch(tmp_path, plan(revision="v16", conditions=["D"], budget_parent=None))
    assert b.run_job("baseline/1", cfg, tmp_path / "pilot/replicate-1", "D", 1400)
    state = json.loads((tmp_path / "pilot/replicate-1/checkpoints/day-999999.json").read_text())
    assert state["tick"] == 96 and len(state["local_choices"]) == 4


def test_cumulative_appraisal_preserves_positive_response_and_existing_update(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from conflict_sim.models import Outcome, Thread, Utterance

    w = world(tmp_path)
    try:
        prepare(w)
        a = w.agent("HDS-003")
        a.state.relation("HDS-005").relation = -0.2
        captured = {}

        def ask(instructions, payload, *args):
            captured.update(instructions=instructions, payload=payload)
            return SimpleNamespace(
                appraisals=[
                    SimpleNamespace(
                        person="HDS-005",
                        valence=0.25,
                        arousal=0.1,
                        reason="Observed follow-through helped.",
                    )
                ]
            )

        monkeypatch.setattr(a, "_ask", ask)
        thread = Thread(
            [
                Utterance(
                    id="t",
                    speaker="HDS-005",
                    text="Here is the agreed response.",
                    reply_to=None,
                    timestamp=40,
                )
            ]
        )
        result = a.appraise(thread, Outcome(session_id="t", public=True), 40)
        assert captured["payload"]["prior_directed_relationships"]["HDS-005"]["relation"] == -0.2
        assert captured["payload"]["role_action_ledger"]["you_are"] == "HDS-003"
        assert result.received[0].valence == 0.25
        assert a.state.relation("HDS-005").relation == -0.2
        a.apply_outcome(result, 40)
        assert a.state.relation("HDS-005").relation > -0.2
    finally:
        w.close()
        w.writer.close()
