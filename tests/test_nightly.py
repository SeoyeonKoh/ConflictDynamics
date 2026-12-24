import json
import random
from datetime import datetime, timedelta

import pytest
import yaml

from conflict_sim.agent import Agent, workflow
from conflict_sim.environment import Environment
from conflict_sim.llm import DemoBackend
from conflict_sim.loop import Loop
from conflict_sim.models import Action
from conflict_sim.nightly import KST, Batch, Plan, extract
from conflict_sim.nightly_design import build_condition, record_experience
from conflict_sim.storage import RunWriter


def plan(**updates):
    data = yaml.safe_load(open("conf/research/overnight_factorial.yaml"))
    data.update(
        backend="demo",
        craft=False,
        stop_at_kst=(datetime.now(KST) + timedelta(hours=12)).isoformat(),
    )
    return Plan.model_validate(data | updates)


def world(tmp_path, condition="D"):
    cfg = build_condition(condition, 1400, "demo")
    backend = DemoBackend()
    return Loop(
        cfg,
        [Agent(a, cfg, backend) for a in cfg.agents],
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(1400),
        RunWriter(tmp_path),
    )


def test_factorial_changes_orthogonal_bundles_and_common_control():
    a, b, c, d = [build_condition(x, 1400, "demo") for x in "ABCD"]
    assert a.environment == c.environment and b.environment == d.environment
    assert a.cognitive_bias == b.cognitive_bias and c.cognitive_bias == d.cognitive_bias
    assert all(x.flex and not x.flex_fallback and x.max_days == 3 for x in (a, b, c, d))
    assert len(b.environment.org.tasks) == len(a.environment.org.tasks) + 2
    assert a.random_seed == b.random_seed == c.random_seed == d.random_seed
    assert c.cognitive_bias["HDS-002"].initial_activation == 0.45
    assert a.environment.uncapped_review_tasks  # no mandatory approval after two returns


def test_real_cost_dedup_no_invented_emotion_and_checkpoint_restore(tmp_path):
    w = world(tmp_path)
    try:
        w.tick_now = 25
        w.env.advance(25)
        task = w.env.org.tasks["X-plan"]
        task.worked_by = {"HDS-002": 4}
        task.due = 20
        a = w.agent("HDS-002")
        before = a.state.snapshot() if hasattr(a.state, "snapshot") else a.snapshot()["state"]
        record_experience(w)
        first = dict(a._experienced_events)
        record_experience(w)
        assert a._experienced_events == first
        assert len(first) == 2
        context = workflow.bias_context(a)
        assert context["observed_exposure"] == 0.25  # work + delay share one source, not .5
        assert context["activation"] > 0.45
        assert a.snapshot()["state"] == before
        assert all(
            r.valence == r.arousal == 0
            for r in a.memory.records
            if "Observed team work" in r.description
        )
        clone = Agent(a.spec, a.config, w.llm)
        clone.restore(a.snapshot(), a.memory.records, a.memory.vectors)
        assert clone._experienced_events == a._experienced_events
    finally:
        w.close()
        w.writer.close()


def test_authority_skill_and_no_forced_rejection(tmp_path):
    w = world(tmp_path)
    try:
        e = w.env
        e.advance(25)
        t = e.org.tasks["Q-existing"]
        t.request = t.owner
        actor = next(n for n in e.org.agents if e.org.can(n, "approve", t.spec.authority_scope))
        assert (
            e.apply(
                actor,
                Action(
                    kind="approve",
                    task=t.id,
                    expression="neutral",
                    reflection="Review",
                    importance=1,
                    valence=0,
                    arousal=0,
                ),
                25,
            )
            is not None
        )
        work = e.org.tasks["W-external-backend"]
        e.office.location["HDS-002"] = "office"
        assert (
            e.apply(
                "HDS-002",
                Action(
                    kind="help",
                    task=work.id,
                    expression="neutral",
                    reflection="Help",
                    importance=1,
                    valence=0,
                    arousal=0,
                ),
                25,
            )
            is not None
        )
        peer = e.org.tasks["X-plan"]
        peer.lifecycle = "review"
        peer.rejections = [{"by": "HDS-005", "tick": 1, "note": "defect"}] * 2
        assert (
            e.apply(
                "HDS-005",
                Action(
                    kind="reject",
                    task=peer.id,
                    text="A concrete unresolved defect",
                    expression="neutral",
                    reflection="Review",
                    importance=1,
                    valence=0,
                    arousal=0,
                ),
                25,
            )
            is None
        )
        assert not peer.done
    finally:
        w.close()
        w.writer.close()


def test_plan_never_increases_budget():
    with pytest.raises(ValueError):
        plan(aggregate_token_cap=36_000_001)
    with pytest.raises(ValueError):
        plan(observation_ticks=32)
    with pytest.raises(ValueError):
        plan(seeds=[1, 1, 2])


def test_failed_or_pending_gate_never_intervenes(tmp_path, monkeypatch):
    batch = Batch(tmp_path, plan())
    monkeypatch.setattr(batch, "run_set", lambda *a: True)
    (tmp_path / "baselines").mkdir()
    for i in range(12):
        folder = tmp_path / "baselines" / str(i)
        folder.mkdir()
        (folder / "baseline_gate_review.json").write_text(json.dumps({"status": "pending"}))
    assert batch.run() == "waiting_for_semantic_review"
    assert not (tmp_path / "interventions").exists()
    assert json.loads((tmp_path / "REVIEW_QUEUE.json").read_text())["reviewed_eligible_states"] == 0


def test_incomplete_is_not_zero_or_semantic_success(tmp_path):
    (tmp_path / "manifest.json").write_text('{"status":"paused"}')
    result = extract(tmp_path)
    assert not result["completed"] and result["relationship_conflict"] is None
    assert result["ticks"] is None


def test_real_four_arm_demo_set_completes_and_skips_without_paid_calls(tmp_path, monkeypatch):
    from test_early_exchange_bias import FixtureBackend

    import conflict_sim.experiment as experiment

    monkeypatch.setattr(experiment, "DemoBackend", FixtureBackend)
    batch = Batch(tmp_path, plan())
    jobs = []
    for condition in "ABCD":
        parent = tmp_path / condition
        parent.mkdir()
        jobs.append(
            dict(
                name=f"baseline/1400/{condition}",
                cfg=build_condition(condition, 1400, "demo"),
                folder=parent / "replicate-1",
                condition=condition,
                seed=1400,
            )
        )
    assert batch.run_set("baseline-1", jobs)
    assert all(j["status"] == "completed" for j in batch.state["jobs"].values())
    assert all(j["metrics"]["ticks"] == 96 for j in batch.state["jobs"].values())
    assert batch.run_set("baseline-1", jobs)
    assert all(j["skipped_existing"] for j in batch.state["jobs"].values())
    assert batch.state["completed_jobs"] == 4
    assert not (tmp_path / "interventions").exists()


def test_one_run_pauses_and_resumes_exact_safe_tick(tmp_path, monkeypatch):
    from test_early_exchange_bias import FixtureBackend

    import conflict_sim.experiment as experiment
    import conflict_sim.nightly as nightly

    monkeypatch.setattr(experiment, "DemoBackend", FixtureBackend)
    real = nightly.run_scenario
    batch = Batch(tmp_path, plan())
    cfg = build_condition("A", 1400, "demo")
    parent = tmp_path / "A"
    parent.mkdir()
    folder = parent / "replicate-1"

    def interrupted(*args, **kwargs):
        original = kwargs["on_tick"]

        def tick(loop, events, retrievals):
            original(loop, events, retrievals)
            if loop.tick_now == 14:
                kwargs["stop"].set()

        kwargs["on_tick"] = tick
        return real(*args, **kwargs)

    monkeypatch.setattr(nightly, "run_scenario", interrupted)
    assert not batch.run_job("baseline/1400/A", cfg, folder, "A", 1400)
    assert json.loads((folder / "checkpoints/day-999999.json").read_text())["tick"] == 15
    monkeypatch.setattr(nightly, "run_scenario", real)
    resumed = Batch(tmp_path, plan())
    assert resumed.run_job("baseline/1400/A", cfg, folder, "A", 1400)
    assert json.loads((folder / "summary.json").read_text())["ticks"] == 96
    observations = [
        json.loads(line)["tick"]
        for line in (folder / "observations.jsonl").read_text().splitlines()
    ]
    assert observations == list(range(96))
    assert json.loads((parent / "baseline_gate_review.json").read_text())["reviewed_by"] is None
