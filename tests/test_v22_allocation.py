import json

import pytest
from test_v16_fixes import world

from conflict_sim.agent import human as hm
from conflict_sim.local_decisions import configure_v21
from conflict_sim.models import Action, PlanItem
from conflict_sim.nightly_design import build_condition


def action(**kw):
    return Action(
        **(
            dict(
                expression="neutral",
                reflection="Test action.",
                text="Public candidate proposal; no new capacity or support consent.",
                importance=3,
                valence=0.0,
                arousal=0.0,
            )
            | kw
        )
    )


def prepare(w):
    cfg = configure_v21(build_condition("D", 1401, "demo"))
    cfg = cfg.model_copy(
        update={
            "received_allocation_actions": True,
            "environment": cfg.environment.model_copy(update={"allow_owned_reassignment": True}),
        }
    )
    w.cfg = cfg
    w.env.allow_owned_reassignment = True
    for a in w.agents:
        a.config = cfg
    w.env.advance(2)
    w.tick_now = 2
    return cfg


def test_proposal_assignment_and_real_work_are_distinct_linked_events(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        t = w.env.org.tasks["W-006"]
        before = t.owner
        w.env.org.work(t, 2, "HDS-006")
        worked = t.worked
        p = action(
            kind="propose_allocation",
            task=t.id,
            target="HDS-008",
            reflection="PRIVATE deliberation must remain with the proposer.",
            text="Propose moving existing work, with a real tradeoff.",
        )
        assert w._apply(w.agent("HDS-006"), p, 2, 0) is None
        assert t.owner == before and t.worked == worked
        assert not any(e.kind == "allocation" for e in w._events)
        manager = w.agent("HDS-001")
        view = w._view(manager, 3, 0, "morning")
        option = next(o for o in view.allocation_options if o.task == t.id)
        assert option.proposed_owner == "HDS-008" and option.proposal_id
        assert "PRIVATE deliberation" not in json.dumps(manager._allocation_proposals)
        assert manager._allocation_proposals[option.proposal_id]["reason"] == p.text
        assert w.agent("HDS-013")._allocation_proposals == {}
        d = hm.Directory(w.cfg)
        assert d.title[t.id] in hm._choosable(d, view)
        assert "propose_allocation" in json.dumps(
            hm.act_schema(
                d, w.agent("HDS-006"), w._view(w.agent("HDS-006"), 3, 0, "morning")
            ).model_json_schema()
        )
        assign = action(
            kind="assign", task=t.id, target="HDS-008", reflection="Accepted actual reassignment."
        )
        assert w._apply(manager, assign, 3, 0) is None
        assert t.owner == "HDS-008" and t.worked == worked and t.lifecycle == "in_progress"
        e = next(e for e in w._events if e.kind == "allocation")
        assert option.proposal_id in e.payload["proposal_ids"]
        assert w.agent("HDS-006")._task_receipts[t.id]["owner"] == "HDS-008"
        assert w.agent("HDS-008")._task_receipts[t.id]["owner"] == "HDS-008"
        for a in [w.agent("HDS-006"), manager, w.agent("HDS-008")]:
            assert a._allocation_proposals[option.proposal_id]["resolution"]["owner"] == "HDS-008"
        assert w.env.apply("HDS-006", action(kind="work", task=t.id), 4) is not None
        w.env.office.location["HDS-008"] = "office"
        assert w.env.apply("HDS-008", action(kind="work", task=t.id), 4) is None
        assert t.worked > worked and t.worked_by["HDS-006"] == 1 and t.worked_by["HDS-008"] == 1
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize("kind,target", [("assign", "HDS-008"), ("propose_allocation", "HDS-999")])
def test_invalid_authority_or_candidate_never_changes_environment(tmp_path, kind, target):
    w = world(tmp_path)
    try:
        prepare(w)
        t = w.env.org.tasks["W-006"]
        before = t.snapshot()
        assert (
            w._apply(w.agent("HDS-006"), action(kind=kind, task=t.id, target=target), 2, 0)
            is not None
        )
        assert t.snapshot() == before
        assert not any(e.kind == "allocation" for e in w._events)
    finally:
        w.close()
        w.writer.close()


def test_unknown_private_future_and_completed_records_do_not_become_options(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        a = w.agent("HDS-001")
        assert not w._view(a, 2, 0, "morning").allocation_options
        a._task_receipts = {
            "unknown": {"task": "NOT-A-TASK", "tick": 1, "owner": "HDS-006"},
            "future": {"task": "W-006", "tick": 99, "owner": "HDS-006"},
            "done": {"task": "W-008", "tick": 1, "owner": "HDS-008", "completed": True},
        }
        assert not w._view(a, 2, 0, "morning").allocation_options
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize("lifecycle", ["review", "done"])
def test_reallocation_never_restarts_review_or_completed_work(tmp_path, lifecycle):
    w = world(tmp_path)
    try:
        prepare(w)
        t = w.env.org.tasks["W-006"]
        t.lifecycle = lifecycle
        if lifecycle == "done":
            t.done_tick = 1
        before = t.snapshot()
        assert (
            w.env.apply("HDS-001", action(kind="assign", task=t.id, target="HDS-008"), 2)
            is not None
        )
        assert t.snapshot() == before
    finally:
        w.close()
        w.writer.close()


def test_legacy_owned_assignment_stays_refused(tmp_path):
    w = world(tmp_path)
    try:
        assert not w.env.allow_owned_reassignment
        t = w.env.org.tasks["W-006"]
        before = t.snapshot()
        assert (
            w.env.apply("HDS-001", action(kind="assign", task=t.id, target="HDS-008"), 2)
            is not None
        )
        assert t.snapshot() == before
    finally:
        w.close()
        w.writer.close()


def test_allocation_prompt_is_reconsidered_once_per_received_proposal(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        prepare(w)
        a = w.agent("HDS-001")
        assert (
            w._apply(
                w.agent("HDS-006"),
                action(kind="propose_allocation", task="W-006", target="HDS-008"),
                2,
                0,
            )
            is None
        )
        item = PlanItem(kind="work", task="W-001", until=10, text="Existing queue.")
        monkeypatch.setattr(a, "_block", lambda *args: item)
        monkeypatch.setattr(a, "_hold_inbox", lambda view, *args: view)
        monkeypatch.setattr(a, "_stall", lambda *args: (item, False))
        calls = []
        monkeypatch.setattr(a, "_judge", lambda *args: calls.append(1) or action(kind="rest"))
        monkeypatch.setattr(a, "_follow", lambda *args: action(kind="work", task="W-001"))
        view = w._view(a, 3, 0, "morning")
        a._act(view, 3)
        a._act(view, 4)
        assert len(calls) == 1
        snapshot = json.loads(json.dumps(a.snapshot()))
        a._allocation_seen = None
        a._allocation_proposals.clear()
        a.restore(snapshot, list(a.memory.records), dict(a.memory.vectors))
        assert a._allocation_seen and a._allocation_proposals
    finally:
        w.close()
        w.writer.close()
