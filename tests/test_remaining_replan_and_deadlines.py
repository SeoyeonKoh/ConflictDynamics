import copy
import importlib
import json
from pathlib import Path

import pytest
from test_agent import FakeLLM, make_agent, view
from test_v16_fixes import world

from conflict_sim.agent import human as hm
from conflict_sim.agent.agent import _finish_by
from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_levels import (
    MANAGER,
    PARTIES,
    deadline_outcome,
    labelled_dossier,
    level_setup,
)
from conflict_sim.intervention_trial import atomic, clone_start
from conflict_sim.models import PlanItem, TaskView

# --- work left after the time planned to finish it ---


def task(tid="api", remaining=2, **kw):
    return TaskView(
        id=tid, description=tid, owner="B", progress=0, due=28, remaining_ticks=remaining, **kw
    )


def seen(tick, *tasks, workable=None, phase="morning"):
    ids = [t.id for t in tasks] if workable is None else workable
    return view(tick=tick, tasks=list(tasks), workable=ids, phase=phase)


def planned(on=True, *, until=3, remaining=2):
    plan = [
        {"kind": "move", "place": "office", "until": 1, "text": "Go."},
        {"kind": "work", "task": "api", "until": until, "text": "Finish it."},
        {"kind": "rest", "until": 32, "text": "Rest."},
    ]
    llm = FakeLLM(json.dumps({"plan": plan}))
    agent = make_agent(llm)
    agent.config = agent.config.model_copy(update={"remaining_work_replan": on})
    agent.plan_day(seen(0, task(remaining=remaining), phase="arrival"), tick=0)
    return agent, llm


def test_a_shortfall_asks_for_one_new_plan_after_the_cooldown():
    agent, llm = planned()
    left = task(remaining=1)
    assert agent.replan_reason(seen(2, left), 2) is None  # the block still runs
    assert agent.replan_reason(seen(3, left), 3) is None  # the shared cooldown holds
    reason = agent.replan_reason(seen(4, left), 4)
    assert reason == "api still unfinished after its planned time"
    # Leaving it is a valid answer: the new plan does not take the task up, and is not asked again.
    llm.response = json.dumps({"plan": [{"kind": "rest", "until": 32, "text": "Not today."}]})
    agent.plan_day(seen(4, left), 4, reason)
    assert all(agent.replan_reason(seen(t, left), t) is None for t in range(5, 16))


def test_no_new_plan_when_off_done_blocked_or_partial_by_design():
    left = task(remaining=1)
    off, _ = planned(on=False)
    assert off.replan_reason(seen(6, left), 6) is None
    assert "finish_by" not in off.snapshot()["runtime_context"]
    agent, _ = planned()
    assert agent.replan_reason(seen(6, task(remaining=0), workable=[]), 6) is None
    assert agent.replan_reason(seen(6, left, workable=[]), 6) is None
    # Two slots on a task of 52 were never meant to finish it.
    partial, _ = planned(remaining=52)
    assert partial.replan_reason(seen(6, task(remaining=50)), 6) is None


def test_slots_add_up_across_blocks_and_only_real_work_counts():
    def work(tid, until):
        return PlanItem(kind="work", task=tid, until=until, text="-")

    plan = [work("a", 1), PlanItem(kind="rest", until=2, text="-"), work("b", 3), work("a", 4)]
    now = seen(0, task("a", 2), task("b", 2), task("c", 1))
    assert _finish_by(plan, now, 0) == {"a": 4}
    assert _finish_by([work("unknown", 9)], now, 0) == {}


def test_the_shortfall_survives_a_checkpoint_and_older_checkpoints_load():
    agent, _ = planned()
    data = json.loads(json.dumps(agent.snapshot()))
    again, _ = planned()
    again._finish_by = {}
    again.restore(data, agent.memory.records, {})
    assert again._finish_by == {"api": 3}
    data["runtime_context"].pop("finish_by")
    again.restore(data, agent.memory.records, {})
    assert again._finish_by == {}


@pytest.mark.parametrize("language", ["English", "Korean"])
def test_the_reason_is_told_in_words(tmp_path, language):
    w = world(tmp_path)
    try:
        d = hm.Directory(w.cfg.model_copy(update={"language": language}))
        text = hm.replan_reason(d, "W-006 still unfinished after its planned time")
        assert d.task("W-006") in text and "still unfinished" not in text
        assert ("work is still left" if language == "English" else "아직 남아") in text
    finally:
        w.close()
        w.writer.close()


def test_recorded_v24_run_is_unchanged_when_off_and_replans_once_when_on(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    script = importlib.import_module("replay_remaining_work_replan")
    if not script.STUDY.exists() or not script.SOURCE.exists():
        pytest.skip("Local research runs are not distributed")
    off = script.replay(tmp_path / "off", replan=False)
    assert off["recorded_responses_unused"] == 0 and off["requests_not_in_the_study"] == []
    assert off["ticks_with_different_state"] == [] and off["ticks_completed_through"] == 75
    on = script.replay(tmp_path / "on", replan=True)
    (new,) = on["requests_not_in_the_study"]
    assert (new["tick"], new["agent"], new["call_type"]) == (68, "HDS-005", "plan_day")
    assert on["ticks_with_different_state"] == []


# --- recorded, proposed and implemented due dates ---


def dossier(tid="W-006", recorded=196, proposed=74):
    retain = dict(ruling="retain", rationale="Keep", assignments=[], deadlines=[])
    change = retain | dict(ruling="change", deadlines=[dict(task=tid, due=proposed)])
    return change, dict(
        common_facts=dict(task=tid, as_of_tick=7, previous_due=recorded, operational_due=proposed,
                          required_work_slots_upper_bound=6),
        candidates=[dict(id="status_quo", solution=retain), dict(id="sooner", solution=change)],
        selected_id="sooner",
    )  # fmt: skip


def test_a_proposed_date_is_not_a_fact_and_the_source_is_untouched():
    _, context = dossier()
    before = copy.deepcopy(context)
    public = labelled_dossier(context)
    assert context == before
    status = public["common_facts"]["deadline_status"]
    assert status["recorded_now"] == {"due_tick": 196, "as_of_tick": 7}
    assert status["proposed"]["due_tick"] == 74 and status["implemented"] is None
    assert not {"operational_due", "previous_due"} & set(public["common_facts"])
    assert [c["status"] for c in public["candidates"]] == [
        "current recorded state", "proposal, not in effect",
    ]  # fmt: skip
    assert [c["solution"] for c in public["candidates"]] == [
        c["solution"] for c in context["candidates"]
    ]
    _, same = dossier(proposed=196)
    assert labelled_dossier(same)["common_facts"]["deadline_status"]["proposed"] is None


@pytest.mark.parametrize("label", [False, True])
@pytest.mark.parametrize("arm", ["C0", "T1", "T2", "T3"])
def test_each_arm_hears_what_took_effect(tmp_path, arm, label):
    source = tmp_path / "source"
    w = world(source)
    w.run_until(7)
    w.tick_now -= 1
    state = w.checkpoint(include_live=True)
    recorded = w.env.org.tasks["W-006"].due
    cfg = w.cfg.model_copy(update={"end_tick_exclusive": state["tick"] + 4})
    atomic(source / "selected_checkpoint.json", dict(scenario=cfg.scenario.id, state=state))
    w.close()
    w.writer.close()
    common, context = dossier(recorded=recorded)
    target, loops = tmp_path / arm, []
    clone_start(source, target, cfg, None)
    setup = level_setup(
        arm, state["tick"], target, common, demo=True, candidate_context=context,
        label_deadlines=label,
    )  # fmt: skip
    result = run_scenario(
        cfg.scenario.id, target, backend="demo", resume=True, resolved_config=cfg,
        record_tape=False, configure_loop=lambda loop: (loops.append(loop), setup(loop)),
    )  # fmt: skip
    assert result["run_status"] == "completed"
    heard = {
        a.name: [m.description for m in a.memory.records if "deadline_status" in m.description]
        for a in loops[0].agents
    }
    due = loops[0].env.org.tasks["W-006"].due
    assert due == (74 if arm == "T3" else recorded)
    if arm == "C0" or not label:
        assert not any(heard.values())
        if arm != "C0":
            said = [m.description for m in loops[0].agent(MANAGER).memory.records]
            assert any('"operational_due": 74' in m for m in said)  # v24 wording, as recorded
        return
    outcome = json.loads((target / "treatment.json").read_text())["deadline_outcome"]
    status = outcome["deadline_status"]
    assert status["recorded_now"]["due_tick"] == due
    if arm == "T3":
        assert status["implemented"] == {"due_tick": 74, "previous_due_tick": recorded}
        assert status["proposed"] is None
    else:  # nothing was agreed, and that is said too
        assert status["implemented"] is None and status["proposed"]["due_tick"] == 74
    for person in [MANAGER, *PARTIES]:
        assert any(m.startswith("Recorded state after the session: ") for m in heard[person])
        assert not any("operational_due" in m for m in heard[person])
    assert not heard["HDS-013"]  # not a party: hears nothing


def test_a_refused_deadline_is_not_reported_as_implemented(tmp_path):
    w = world(tmp_path)
    try:
        _, context = dossier(recorded=w.env.org.tasks["W-006"].due)
        row = dict(task="W-006", due=74, reason="refused")
        outcome = deadline_outcome(
            context["common_facts"], w.env.org.tasks["W-006"], dict(applied=[], rejected=[row]), 9
        )
        assert outcome["deadline_status"]["implemented"] is None
        assert outcome["deadline_status"]["proposed"]["due_tick"] == 74
    finally:
        w.close()
        w.writer.close()
