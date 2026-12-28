import json

import pytest
from test_v16_fixes import world
from test_v22_allocation import action, prepare

from conflict_sim.agent.workflow import role_context
from conflict_sim.local_decisions import choose
from conflict_sim.models import Outcome, PlanItem, Thread, Utterance


def test_actual_allocator_is_distinct_from_originator_and_prior_performer(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        t = w.env.org.tasks["W-006"]
        t.activation = {"by": "HDS-005", "tick": 1}
        w.env.org.work(t, 2, "HDS-006")
        w._task_receipt(t.id, 2)
        worker = w.agent("HDS-006")
        before = len(worker.memory.records)
        assert (
            w._apply(
                w.agent("HDS-001"),
                action(
                    kind="assign",
                    task=t.id,
                    target="HDS-008",
                    reflection="SECRET deliberation, not evidence for coworkers",
                ),
                3,
                0,
            )
            is None
        )
        assert len(worker.memory.records) == before + 1
        memory = worker.memory.records[-1]
        assert memory.valence == 0 and memory.arousal == 0
        assert {"HDS-001", "HDS-006", "HDS-008"} <= set(memory.subjects)
        receipt = worker._task_receipts[t.id]
        history = receipt["allocation_history"]
        assert history[-1]["by"] == "HDS-001"
        assert history[-1]["previous_owner"] == "HDS-006"
        assert history[-1]["accepted_owner"] == "HDS-008"
        assert history[-1]["actual_work_by_at_transition"] == {"HDS-006": 1}
        assert receipt["activation"]["by"] == "HDS-005"
        record = next(
            r for r in role_context(worker)["received_actor_records"] if r["task"] == t.id
        )
        assert record["operational_decision_by"] == "HDS-005"
        assert record["allocation_history"] == history
        assert "SECRET" not in json.dumps(receipt)
        assert t.id not in w.agent("HDS-013")._task_receipts
        # Repeated receipts and per-work facts do not invent new allocation events/memories.
        after = len(worker.memory.records)
        w._task_receipt(t.id, 4)
        assert len(worker.memory.records) == after
        w.env.office.location["HDS-008"] = "office"
        assert w.env.apply("HDS-008", action(kind="work", task=t.id), 4) is None
        w._task_receipt(t.id, 4)
        assert history[-1]["actual_work_by_at_transition"] == {"HDS-006": 1}
        assert w.agent("HDS-008")._task_receipts[t.id]["actual_work_by"] == {
            "HDS-006": 1,
            "HDS-008": 1,
        }
        snapshot = t.snapshot()
        t.allocation_history[-1]["actual_work_by_at_transition"]["HDS-006"] = 999
        t.restore(snapshot)
        assert t.allocation_history[-1]["actual_work_by_at_transition"]["HDS-006"] == 1
        snapshot.pop("allocation_history")
        t.restore(snapshot)
        assert t.allocation_history == []  # legacy restore clears stale attribution
    finally:
        w.close()
        w.writer.close()


def test_own_state_context_is_opt_in_live_and_private(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        prepare(w)
        a = w.agent("HDS-005")
        assert "own_current_state" not in a._base_payload()
        cfg = w.cfg.model_copy(update={"causal_state_context": True})
        w.cfg = cfg
        for agent in w.agents:
            agent.config = cfg
        a.state.stress, a.state.mood, a.state.workload = 0.81, -0.32, 24
        w.agent("HDS-006").state.stress = 0.999
        own = a._base_payload()["own_current_state"]
        assert own["observer"] == a.name and own["stress"] == 0.81
        assert own["mood"] == -0.32 and own["workload_ticks"] == 24
        assert ".999" not in json.dumps(own)
        own["stress"] = 0
        assert a.state.stress == 0.81
        captures = []
        before_relations = a.state.snapshot()["relations"]

        def capture(instructions, payload, *args, **kwargs):
            captures.append(payload)
            raise RuntimeError("Stop before generation; testing request construction only")

        monkeypatch.setattr(a, "_ask", capture)
        u = Utterance(
            id="observed",
            speaker="HDS-006",
            text="My received workload changed.",
            reply_to=None,
            timestamp=3,
        )
        with pytest.raises(RuntimeError, match="Stop before generation"):
            a.appraise(Thread([u]), Outcome(session_id="s", public=False), 3)
        w.tick_now = 3
        with pytest.raises(RuntimeError, match="Stop before generation"):
            choose(w, a.name, 1)
        assert all(p["own_current_state"]["stress"] == 0.81 for p in captures)
        assert all(p["own_current_state"]["mood"] == -0.32 for p in captures)
        a.state.stress = 0.12
        assert a._base_payload()["own_current_state"]["stress"] == 0.12
        # State exposure neither changes relation scores nor assumes negative interpretation.
        assert a.state.snapshot()["relations"] == before_relations
    finally:
        w.close()
        w.writer.close()


def test_semantic_allocation_change_reconsiders_once_without_tick_polling(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        prepare(w)
        manager = w.agent("HDS-001")
        w._task_receipt("W-006", 2, extra_recipients={manager.name})
        view = w._view(manager, 3, 0, "morning").model_copy(
            update={"last_meeting": ["Received tradeoff"]}
        )
        item = PlanItem(kind="work", task="W-001", until=12, text="Current queue")
        monkeypatch.setattr(manager, "_block", lambda *args: item)
        monkeypatch.setattr(manager, "_hold_inbox", lambda view, *args: view)
        monkeypatch.setattr(manager, "_stall", lambda *args: (item, False))
        calls = []
        monkeypatch.setattr(manager, "_judge", lambda *args: calls.append(1) or action(kind="rest"))
        monkeypatch.setattr(manager, "_follow", lambda *args: action(kind="work", task="W-001"))
        manager._act(view, 3)
        changed_time = view.model_copy(
            update={
                "allocation_options": [
                    o.model_copy(update={"as_of_tick": 4}) for o in view.allocation_options
                ]
            }
        )
        manager._act(changed_time, 4)
        assert len(calls) == 1
        changed_owner = view.model_copy(
            update={
                "allocation_options": [
                    o.model_copy(update={"observed_owner": "HDS-008"})
                    for o in view.allocation_options
                ]
            }
        )
        manager._act(changed_owner, 5)
        manager._act(changed_owner, 6)
        assert len(calls) == 2
    finally:
        w.close()
        w.writer.close()
