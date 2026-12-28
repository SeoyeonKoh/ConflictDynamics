import importlib.util
import json
import random
from pathlib import Path

import pytest

from conflict_sim.agent import Agent
from conflict_sim.company_runtime import build_company_config
from conflict_sim.environment import Environment
from conflict_sim.intervention_trial import (
    atomic,
    clone_start,
    digest,
    fidelity,
    managerial_decision,
)
from conflict_sim.llm import DemoBackend
from conflict_sim.loop import Loop
from conflict_sim.models import Config
from conflict_sim.storage import RunWriter

spec = importlib.util.spec_from_file_location(
    "checkpoint_pilot",
    Path(__file__).resolve().parents[1] / "scripts/run_checkpoint_interventions.py",
)
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def world(path, strict=False):
    cfg = build_company_config("release_quality_v14_early_exchange_bias_en").model_copy(
        update={"trial_strict_work_adjustment": strict}
    )
    backend = DemoBackend()
    return Loop(
        cfg,
        [Agent(s, cfg, backend) for s in cfg.agents],
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(1400),
        RunWriter(path),
    )


def test_actual_fork_slot_avoids_calendar_lunch_and_day_boundary():
    cfg = build_company_config("release_quality_v14_early_exchange_bias_en")
    tick = pilot.first_free_tick(cfg, 37, ["HDS-001", "HDS-002", "HDS-005"], 96)
    assert tick == 58
    assert pilot.first_free_tick(cfg, 94, ["HDS-001", "HDS-002", "HDS-005"], 96) == 94
    assert pilot.first_free_tick(cfg, 95, ["HDS-001", "HDS-002", "HDS-005"], 96) == 96


def test_failed_gate_cannot_create_trial(tmp_path):
    with pytest.raises(ValueError, match="passed public"):
        pilot.prepare(tmp_path, tmp_path / "trial", {"status": "failed"})
    assert not (tmp_path / "trial").exists()


def test_none_seed_preserves_original_rng_and_clones_exactly(tmp_path):
    src = tmp_path / "source"
    loop = world(src)
    try:
        loop.tick_now = 20
        state = loop.checkpoint(include_live=True)
        atomic(src / "selected_checkpoint.json", {"scenario": loop.cfg.scenario.id, "state": state})
        (src / "events.jsonl").write_text("")
        hashes = [
            clone_start(src, tmp_path / arm, loop.cfg, None) for arm in ("C0", "T1", "T2", "T3")
        ]
        assert hashes == [digest(state)] * 4
        assert all(
            json.loads((tmp_path / arm / "checkpoints/day-999999.json").read_text())["rng"]
            == state["rng"]
            for arm in ("C0", "T1", "T2", "T3")
        )
        end = state["tick"] + 96
        cfg = loop.cfg.model_copy(update={"max_days": 4, "end_tick_exclusive": end})
        loop.cfg = cfg
        assert loop.last_tick + 1 - state["tick"] == 96
    finally:
        loop.close()
        loop.writer.close()


@pytest.mark.parametrize("mode", ["noop", "external", "change", "retain"])
def test_strict_t3_requires_real_internal_adjustment(tmp_path, monkeypatch, mode):
    loop = world(tmp_path / mode, True)
    try:
        internal = loop.env.org.tasks["W-002"]
        old = internal.due
        decision = {
            "ruling": "retain" if mode == "retain" else "change",
            "rationale": "Observed trade-off.",
            "assignments": [],
            "deadlines": []
            if mode == "retain"
            else [
                {
                    "task": "Q-existing" if mode == "external" else "W-002",
                    "due": old if mode == "noop" else old + 4,
                }
            ],
        }
        monkeypatch.setattr(loop.llm, "complete", lambda **kwargs: json.dumps(decision))
        result = managerial_decision(loop, "HDS-001", [], 30)
        assert bool(result["applied"]) == (mode == "change")
        assert internal.due == (old + 4 if mode == "change" else old)
        record = {
            "decision": result,
            "utterances": [
                {"speaker": "HDS-002", "text": "My position."},
                {"speaker": "HDS-005", "text": "My position."},
            ],
        }
        assert fidelity("T3", record, ["HDS-002", "HDS-005"])["success"] == (mode == "change")
    finally:
        loop.close()
        loop.writer.close()


@pytest.mark.parametrize("arm", ["C0", "T1", "T2", "T3"])
def test_demo_branch_observes_full_96_ticks_from_same_late_checkpoint(tmp_path, monkeypatch, arm):
    # Pure plumbing fixture: no paid API or claim that demo speech meets the real conflict gate.
    from test_early_exchange_bias import FixtureBackend

    import conflict_sim.experiment as experiment
    from conflict_sim.intervention_trial import treatment_setup

    cfg = build_company_config("release_quality_v14_early_exchange_bias_en", backend="demo")
    backend = FixtureBackend()
    src = tmp_path / "source"
    loop = Loop(
        cfg,
        [Agent(s, cfg, backend) for s in cfg.agents],
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(1400),
        RunWriter(src),
    )
    loop.run_until(27)
    loop.tick_now -= 1
    state = loop.checkpoint(include_live=True)
    atomic(src / "selected_checkpoint.json", {"scenario": cfg.scenario.id, "state": state})
    loop.close()
    loop.writer.close()
    fork = state["tick"]
    end = fork + 96
    cfg = Config.model_validate(
        cfg.model_dump()
        | {"max_days": 4, "end_tick_exclusive": end, "trial_strict_work_adjustment": True}
    )
    folder = tmp_path / arm
    clone_start(src, folder, cfg, None)
    monkeypatch.setattr(experiment, "DemoBackend", FixtureBackend)
    observed = []
    result = experiment.run_scenario(
        cfg.scenario.id,
        folder,
        backend="demo",
        resolved_config=cfg,
        resume=True,
        record_tape=False,
        allow_repeated=True,
        on_tick=lambda world, events, retrievals: observed.append(world.tick_now),
        configure_loop=treatment_setup(arm, fork, "HDS-001", ["HDS-002", "HDS-005"], folder, True),
    )
    assert result["run_status"] == "completed"
    assert observed == list(range(fork, end))
    if arm == "T3":
        record = json.loads((folder / "treatment.json").read_text())
        assert record["fidelity"]["success"] is False  # no actual change in demo, kept as assigned


def test_agent_runtime_context_survives_fork_without_resetting_day_memory(tmp_path):
    from conflict_sim.models import PlanItem

    loop = world(tmp_path / "context")
    try:
        agent = loop.agent("HDS-002")
        agent._ate = (1, 16)
        agent._left = 1
        agent._planned_tick = 40
        agent._afternoon_day = 1
        agent._day_start = 32
        agent._planned = ["Finish the recorded revision"]
        agent._morning = {"X-plan": 0.5}
        agent._place = "office"
        agent._recalled = ["Actual prior exchange"]
        agent._offers = {"X-plan"}
        agent._stalled = {("X-plan", 32): 2}
        agent._basis = {"X-plan": ("owner", True, "in_progress", 1)}
        agent._spent = [PlanItem(kind="rest", until=48, text="Finished block")]
        state = json.loads(json.dumps(agent.snapshot()))
        copy = Agent(agent.spec, agent.config, loop.llm)
        copy.restore(state, agent.memory.records, agent.memory.vectors)
        assert json.loads(json.dumps(copy.snapshot())) == state
        assert (
            copy._ate == (1, 16) and copy._basis == agent._basis and copy._stalled == agent._stalled
        )
    finally:
        loop.close()
        loop.writer.close()
