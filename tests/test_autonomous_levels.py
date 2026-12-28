import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_intervention_trial import world
from test_v22_allocation import prepare

from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_levels import (
    PARTIES,
    apply_solution,
    level_setup,
    manager_statement,
    selected_agreement,
)
from conflict_sim.intervention_trial import atomic, clone_start, digest


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("run_autonomous_interventions")


def solution():
    return dict(
        ruling="retain",
        rationale="Common candidate without invented benefit",
        assignments=[],
        deadlines=[],
    )


def test_same_solution_different_binding_and_no_forced_repair():
    plan = solution()
    for arm in ["T1", "T2", "T3"]:
        assert json.dumps(plan, sort_keys=True) in manager_statement(arm, plan)
    assert "nonbinding" in manager_statement("T2", plan)
    assert "binding" in manager_statement("T3", plan)
    assert "prescribe no solution" in manager_statement("T1", plan)
    yes = dict(choice="candidate", reason="My choice", modified_solution=None)
    no = dict(choice="status_quo", reason="Decline", modified_solution=None)
    assert selected_agreement({PARTIES[0]: yes, PARTIES[1]: no}, plan) is None
    assert selected_agreement({p: yes for p in PARTIES}, plan) == plan
    modified = plan | {"rationale": "Party-authored change"}
    choice = dict(choice="modify", reason="A modification", modified_solution=modified)
    assert selected_agreement({p: choice for p in PARTIES}, plan) == modified


def test_independent_failure_does_not_cancel_later_arms(runner):
    seen = []

    def job(arm):
        seen.append(arm)
        if arm == "T1":
            raise ValueError("Deliberate malformed condition")
        return dict(status="completed")

    result = runner.independent_map(["C0", "T1", "T2", "T3"], job, workers=2)
    assert set(seen) == {"C0", "T1", "T2", "T3"}
    assert result["T1"]["status"] == "failed"
    assert all(result[a]["status"] == "completed" for a in ["C0", "T2", "T3"])
    assert runner.BRIDGE_CAP + runner.PLAN_CAP + 4 * runner.ARM_CAP == runner.CAP == 5500000


def test_partial_audit_tail_is_not_a_success_or_corruption(tmp_path, runner):
    p = tmp_path / "llm_audit.jsonl"
    p.write_text(
        json.dumps(dict(event="completion", input_tokens=10, output_tokens=2, total_tokens=12))
        + "\n"
        + '{"event":'
    )
    assert runner.usage_in(tmp_path)["total"] == 12
    assert runner.usage_in(tmp_path)["calls"] == 1


def test_exact_embedding_cache_preserves_order_model_and_deduplicates(tmp_path, runner):
    class Backend:
        model_embed = "fixed-test-model"

        def __init__(self):
            self.calls = []

        def embed(self, texts):
            self.calls.append(texts)
            return [[len(t), 1.0] for t in texts]

    a, b = Backend(), Backend()
    path = tmp_path / "cache.sqlite"
    first = runner.ExactCache(a, path)
    second = runner.ExactCache(b, path)
    try:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: c.embed(["same", "same", "other"]), [first, second]))
        assert results == [[[4.0, 1.0], [4.0, 1.0], [5.0, 1.0]]] * 2
        assert sum(len(x.calls) for x in [a, b]) == 1
        assert len((a.calls + b.calls)[0]) == 2
    finally:
        first.close()
        second.close()


def test_api_caps_stop_before_dispatch(tmp_path, runner, monkeypatch):
    class Backend:
        def complete(self, **kw):
            pytest.fail("Over-limit request must not be sent")

    monkeypatch.setattr(runner, "CALL_COUNTS", runner.Counter(completion=800))
    limited = runner.CallLimiter(Backend(), tmp_path)
    with pytest.raises(Exception, match="ceiling"):
        limited.complete()


@pytest.mark.parametrize("arm", ["C0", "T1", "T2", "T3"])
def test_short_free_pilot_same_horizon_and_hearing(tmp_path, arm):
    source = tmp_path / "source"
    w = world(source)
    w.run_until(7)
    w.tick_now -= 1
    state = w.checkpoint(include_live=True)
    cfg = w.cfg.model_copy(update={"end_tick_exclusive": state["tick"] + 20})
    atomic(source / "selected_checkpoint.json", dict(scenario=cfg.scenario.id, state=state))
    w.close()
    w.writer.close()
    target = tmp_path / arm
    assert clone_start(source, target, cfg, None) == digest(state)
    result = run_scenario(
        cfg.scenario.id,
        target,
        backend="demo",
        resume=True,
        resolved_config=cfg,
        record_tape=False,
        configure_loop=level_setup(arm, state["tick"], target, solution(), demo=True),
    )
    assert result["run_status"] == "completed"
    if arm == "C0":
        assert not (target / "treatment.json").exists()
    else:
        tx = json.loads((target / "treatment.json").read_text())
        assert tx["solution_sha256"] == digest(solution())
        assert tx["fidelity"]["actual_invitation_count"] == 12
        assert tx["opportunities_per_person"] == 4
        assert (
            len([u for u in tx["utterances"] if u["source_kind"] == "intervention_statement"]) == 4
        )
        assert tx["implementation"]["applied"] == []
        assert set(tx["positions"]) == set(PARTIES)


def test_binding_changes_still_require_actual_authority_and_open_work(tmp_path):
    from test_v16_fixes import world as current_world

    w = current_world(tmp_path)
    try:
        prepare(w)
        task = w.env.org.tasks["W-006"]
        before = task.worked
        plan = dict(
            ruling="change",
            rationale="A bounded actual assignment",
            assignments=[dict(task="W-006", target="HDS-008")],
            deadlines=[],
        )
        result = apply_solution(w, plan, 3, "binding_managerial_decision")
        assert result["operational_delivery"] and task.owner == "HDS-008" and task.worked == before
        assert task.allocation_history[-1]["by"] == "HDS-001"
        bad = plan | {"assignments": [dict(task="W-006", target="HDS-999")]}
        result = apply_solution(w, bad, 4, "binding_managerial_decision")
        assert not result["applied"] and result["rejected"] and task.owner == "HDS-008"
        task.spec = task.spec.model_copy(update={"arrives": 999})
        assert not apply_solution(w, plan, 4, "binding_managerial_decision")["applied"]
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize("common", [0, 350000, 700000])
def test_budget_redistribution_is_equal_and_outcome_independent(runner, common):
    cap = runner.allocate_arm_cap(common)
    assert 1200000 <= cap <= 1375000
    assert common + 4 * cap <= 5500000
