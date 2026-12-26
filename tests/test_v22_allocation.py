import json
from pathlib import Path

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


def test_recorded_v22_single_people_candidate_survives_conversion(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        d = hm.Directory(w.cfg)
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/v22_single_people_proposal.json").read_text()
        )
        reply = fixture["response"]
        # The exact observed task title/ID. Conversion does not perform the proposal.
        d.by_title[reply["task"]] = fixture["expected_task"]
        before = w.env.snapshot()
        converted = hm.to_action(d, reply, w._view(w.agent("HDS-005"), 47, 1, "afternoon"))
        assert converted.kind == "propose_allocation"
        assert converted.target == fixture["expected_target"] and converted.targets == []
        assert converted.task == fixture["expected_task"]
        assert converted.text == reply["say"] and converted.reflection == reply["thought"]
        assert converted.valence == reply["valence"] and converted.arousal == reply["arousal"]
        assert w.env.snapshot() == before
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize(
    "person,people,valid",
    [
        ("윤지호", [], True),
        (None, ["윤지호"], True),
        ("윤지호", ["윤지호", "윤지호"], True),
        (None, [], False),
        (None, ["윤지호", "김민재"], False),
        ("윤지호", ["김민재"], False),
        (None, ["unknown"], False),
        ("unknown", ["윤지호"], False),
    ],
)
def test_proposal_candidate_identity_is_unambiguous(tmp_path, person, people, valid):
    w = world(tmp_path)
    try:
        prepare(w)
        d = hm.Directory(w.cfg)
        reply = dict(
            thought="Private deliberation",
            kind="propose_allocation",
            task=d.title["W-006"],
            person=person,
            people=people,
            say="A candidate, not an assignment",
        )
        view = w._view(w.agent("HDS-006"), 2, 0, "morning")
        if valid:
            a = hm.to_action(d, reply, view)
            assert a.target == "HDS-006" and not a.targets
        else:
            with pytest.raises(ValueError):
                hm.to_action(d, reply, view)
    finally:
        w.close()
        w.writer.close()


def test_proposals_are_available_to_planning_and_rejudged_before_publication(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        prepare(w)
        a = w.agent("HDS-005")
        d = hm.Directory(w.cfg)
        view = w._view(a, 2, 0, "morning")
        assert "W-006" not in view.proposable_tasks
        w._task_receipt("W-006", 2)  # supervisor learns this actual task through its receipt
        view = w._view(a, 2, 0, "morning")
        schema = hm.plan_schema(d, a, view, ["10:00"])
        block = dict(
            kind="propose_allocation",
            task=d.title["W-006"],
            person=None,
            people=[d.who("HDS-008")],
            about=None,
            place=None,
            until="10:00",
            text="PRIVATE plan intention; not a public statement",
        )
        reply = schema.model_validate({"plan": [block]})
        plan = hm.to_plan(d, reply.model_dump(), view, 2)
        assert plan[0].target == "HDS-008" and plan[0].task == "W-006"
        assert "propose_allocation" in hm.plan_head(d) and "propose_allocation" in hm.act_head(d)
        assert "assign or transfer received work" in hm.act_head(d)
        a.plan = plan
        before = w.env.org.tasks["W-006"].snapshot()
        calls = []
        monkeypatch.setattr(a, "_recall", lambda *args: [])

        def ask(*args, **kwargs):
            calls.append(1)
            return action(
                kind="propose_allocation",
                task="W-006",
                target="HDS-008",
                text="A newly considered public candidate proposal",
            )

        monkeypatch.setattr(a, "_ask_human", ask)
        chosen = a._act(view, 2)
        assert len(calls) == 1
        assert chosen.text == "A newly considered public candidate proposal"
        assert "PRIVATE" not in chosen.text
        assert plan[0] in a._spent
        a._act(view, 3)
        assert len(calls) == 1  # the planned proposal is a single reconsideration opportunity
        assert w.env.org.tasks["W-006"].snapshot() == before
        legacy = w.cfg.model_copy(update={"received_allocation_actions": False})
        a.config = legacy
        legacy_directory = hm.Directory(legacy)
        assert "propose_allocation" not in hm.plan_head(legacy_directory)
        assert "propose_allocation" not in json.dumps(
            hm.plan_schema(legacy_directory, a, view, ["10:00"]).model_json_schema()
        )
    finally:
        w.close()
        w.writer.close()
