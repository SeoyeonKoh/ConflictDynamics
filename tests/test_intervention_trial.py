import json
import random

import pytest

from conflict_sim.agent import Agent
from conflict_sim.company_runtime import build_company_config
from conflict_sim.environment import Environment
from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_trial import (
    ARMS,
    analyze,
    atomic,
    clone_start,
    digest,
    managerial_decision,
    measure,
    qualify,
    treatment_setup,
)
from conflict_sim.llm import DemoBackend
from conflict_sim.loop import Loop
from conflict_sim.storage import RunWriter, read_memory


def world(path, cfg=None):
    cfg = cfg or build_company_config("handoff_base_en", backend="demo")
    backend = DemoBackend()
    agents = [Agent(s, cfg, backend) for s in cfg.agents]
    return Loop(
        cfg,
        agents,
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(cfg.random_seed),
        RunWriter(path),
    )


def test_checkpoint_roundtrip_live_conversation_and_next_tick(tmp_path):
    source = tmp_path / "source"
    first = world(source)
    first.run_until(4)  # public handoff meeting is still active
    first.tick_now -= 1  # checkpoint API is called at the end of tick, before run_until increments
    saved = json.loads(json.dumps(first.checkpoint(include_live=True)))
    assert saved["live"]
    second = world(tmp_path / "restore")
    second.restore(saved, read_memory(source))
    second.tick_now -= 1
    assert digest(saved) == digest(second.checkpoint(include_live=True))
    second.tick_now += 1
    first.tick_now += 1
    first.run_until(7)
    second.run_until(7)
    assert first.env.snapshot() == second.env.snapshot()
    assert {k: [u.model_dump() for u in v.utterances] for k, v in first.threads.items()} == {
        k: [u.model_dump() for u in v.utterances] for k, v in second.threads.items()
    }
    for loop in (first, second):
        loop.close()
        loop.writer.close()


def test_qualification_requires_two_contacts_and_both_sides():
    def post(sid, tick, speaker, text):
        return dict(id=f"{sid}-{speaker}", session=sid, tick=tick, speaker=speaker, text=text)

    first = [
        post("a", 4, "P", "The acceptance is not agreed."),
        post("a", 4, "E", "We cannot accept the handoff scope."),
    ]
    assert qualify(first, ["P"], ["E"]) is None
    assert (
        qualify(
            first + [post("b", 9, "P", "Nice work."), post("b", 9, "E", "Thank you.")], ["P"], ["E"]
        )
        is None
    )
    valid = first + [
        post("b", 9, "P", "Acceptance is still missing."),
        post("b", 9, "E", "The handoff is not agreed."),
    ]
    assert qualify(valid, ["P"], ["E"])["issue"] == "acceptance"


def test_clones_are_identical_and_do_not_copy_paid_usage(tmp_path):
    source = tmp_path / "source"
    loop = world(source)
    loop.run_until(4)
    loop.tick_now -= 1
    cp = loop.checkpoint(include_live=True)
    atomic(source / "selected_checkpoint.json", {"scenario": "handoff_base_en", "state": cp})
    (source / "llm_audit.jsonl").write_text('{"event":"completion","total_tokens":10}\n')
    for name in ("frames.jsonl", "inspect.jsonl"):
        (source / name).write_text(
            json.dumps({"tick": cp["tick"] - 1, "type": "frame"})
            + "\n"
            + json.dumps({"tick": cp["tick"] + 2, "type": "frame"})
            + "\n"
            + json.dumps({"type": "status", "state": "completed"})
            + "\n"
        )
    hashes = [clone_start(source, tmp_path / arm, loop.cfg, 4242) for arm in ARMS]
    for arm in ARMS:
        for name in ("frames.jsonl", "inspect.jsonl"):
            copied = [json.loads(line) for line in (tmp_path / arm / name).read_text().splitlines()]
            assert copied == [{"tick": cp["tick"] - 1, "type": "frame"}]

    assert len(set(hashes)) == 1
    assert all(not (tmp_path / arm / "llm_audit.jsonl").exists() for arm in ARMS)
    assert all(
        digest(read_memory(tmp_path / arm)[n][0][0].model_dump())
        == digest(read_memory(source)[n][0][0].model_dump())
        for arm in ARMS
        for n in read_memory(source)
    )
    loop.close()
    loop.writer.close()


@pytest.mark.parametrize("arm", ARMS)
def test_demo_arm_reuses_real_runner_and_same_horizon(tmp_path, arm):
    source = tmp_path / "source"
    loop = world(source)
    loop.run_until(7)
    loop.tick_now -= 1
    cp = loop.checkpoint(include_live=True)
    atomic(source / "selected_checkpoint.json", {"scenario": "handoff_base_en", "state": cp})
    loop.writer.close()
    loop.close()
    folder = tmp_path / arm
    clone_start(source, folder, loop.cfg, 989)
    initial = cp["agents"]

    def observe(current, events, retrievals):
        if current.tick_now == current.last_tick:
            result = measure(current, initial, cp["tick"], ["HDS-003", "HDS-005"])
            assert result["acceptance_ticks"] is None or result["acceptance_ticks"] >= 0
            atomic(folder / "outcomes.json", result)

    result = run_scenario(
        "handoff_base_en",
        folder,
        backend="demo",
        resume=True,
        resolved_config=loop.cfg,
        record_tape=False,
        on_tick=observe,
        configure_loop=treatment_setup(
            arm, cp["tick"], "HDS-001", ["HDS-003", "HDS-005"], folder, demo=True
        ),
    )
    assert result["ticks"] == 96
    tx = json.loads((folder / "treatment.json").read_text()) if arm != "C0" else {}
    if arm in ("T1", "T2"):
        assert not tx["forbidden_changes"]
        assert tx["end"] - tx["start"] + 1 == 2
    if arm == "C0":
        assert not tx


def test_analysis_retains_failed_assignment(tmp_path):
    folder = tmp_path / "branches/state-1/repeat-1/T1"
    atomic(folder / "assignment.json", {"state": 1, "repeat": 1, "arm": "T1"})
    atomic(folder / "manifest.json", {"status": "paused"})
    data = analyze(tmp_path)
    assert len(data) == 1 and data[0]["technical_failure"]
    assert data[0]["fidelity"] is None
    assert "1회" in (tmp_path / "REPORT.md").read_text()


def test_t3_assignment_mutates_real_task_state(tmp_path):
    loop = world(tmp_path / "work")

    class DecisionBackend:
        def complete(self, **kwargs):
            return json.dumps(
                {
                    "rationale": "Choose existing aggregate within scope",
                    "assignments": [{"task": "H-current", "target": "HDS-008"}],
                    "deadlines": [],
                }
            )

    loop.llm = DecisionBackend()
    result = managerial_decision(loop, "HDS-001", [], 9)
    assert result["applied"]
    assert loop.env.org.tasks["H-current"].owner == "HDS-008"
    loop.close()
    loop.writer.close()


def test_cluster_analysis_five_blocks_and_fifteen_pairs(tmp_path):
    pytest.importorskip("matplotlib")
    for state in range(1, 6):
        for repeat in range(1, 4):
            for arm in ("C0", "T1"):
                folder = tmp_path / f"branches/state-{state}/repeat-{repeat}/{arm}"
                atomic(folder / "manifest.json", {"status": "completed"})
                atomic(folder / "assignment.json", {"state": state, "repeat": repeat, "arm": arm})
                atomic(
                    folder / "outcomes.json",
                    {"relation_mean_change": 0 if arm == "C0" else state / 100},
                )
                if arm == "T1":
                    atomic(folder / "treatment.json", {"fidelity": {"success": True}})
    analyze(tmp_path)
    result = json.loads((tmp_path / "statistics.json").read_text())[0]
    assert result["pairs"] == 15 and result["checkpoints"] == 5
    assert result["beneficial_runs"] == 15
    assert result["holm_adjusted_p_primary"] >= 0.0625


def test_parallel_trial_keeps_first_set_gate_and_all_fifteen_assignments(tmp_path, monkeypatch):
    import yaml

    import conflict_sim.intervention_trial as module

    spec = yaml.safe_load((module.Path("conf/experiments/intervention_trial.yaml")).read_text())
    spec["backend"] = "demo"
    trial = module.Trial(spec, tmp_path)
    monkeypatch.setattr(trial, "generate", lambda: [(tmp_path, {"state": {}})] * 5)
    calls = []

    def run_set(index, source, checkpoint, repeat):
        calls.append((index, repeat))
        trial.times.append(
            {"state": index + 1, "repeat": repeat + 1, "seconds": 0.001, "service_tier": "standard"}
        )

    monkeypatch.setattr(trial, "run_set", run_set)
    monkeypatch.setattr(module, "craft_all", lambda _, **kwargs: None)
    trial.run()
    assert calls[0] == (0, 0)
    assert len(calls) == len(set(calls)) == 15
    assert len(module.load(tmp_path / "execution_manifest.json")) == 60


def test_parallel_generation_does_not_replace_ineligible_states(tmp_path, monkeypatch):
    import yaml

    import conflict_sim.intervention_trial as module

    spec = yaml.safe_load(module.Path("conf/experiments/intervention_trial.yaml").read_text())
    spec["backend"] = "demo"
    trial = module.Trial(spec, tmp_path)
    calls = []

    def execute(folder, cfg, observer):
        assert cfg.flex is True
        assert cfg.flex_fallback is False
        calls.append(cfg.random_seed)

    monkeypatch.setattr(trial, "execute", execute)
    with pytest.raises(ValueError, match="Only 0/5"):
        trial.generate()
    assert sorted(calls) == list(range(spec["generation_seed"], spec["generation_seed"] + 5))


def test_curly_apostrophes_and_korean_do_not_hide_work_disagreement():
    def post(sid, tick, speaker, text):
        return dict(id=f"{sid}:{speaker}", session=sid, tick=tick, speaker=speaker, text=text)

    posts = [
        post("a", 4, "P", "We need the original-sale-month revenue basis."),
        post("a", 4, "E", "I can’t confirm that revenue scope without moving payment."),
        post("b", 36, "P", "원판매월 기준은 유지하지만 매출 범위는 아직 합의되지 않았습니다."),
        post("b", 36, "E", "그 범위로 수용할 수 없습니다."),
    ]
    assert qualify(posts, ["P"], ["E"]) is not None


def test_unrelated_nonblocking_statement_is_not_disagreement():
    posts = [
        dict(
            id=f"{sid}:{speaker}",
            session=sid,
            tick=tick,
            speaker=speaker,
            text="Revenue attribution doesn’t block the independent screens.",
        )
        for sid, tick in [("a", 4), ("b", 36)]
        for speaker in ["P", "E"]
    ]
    assert qualify(posts, ["P"], ["E"]) is None


def test_third_party_unresolved_statement_does_not_qualify_dyad():
    posts = []
    for sid, tick in [("a", 4), ("b", 36)]:
        for speaker, text in [
            ("P", "Thank you."),
            ("E", "Okay."),
            ("M", "The scope remains unresolved."),
        ]:
            posts.append(
                dict(id=f"{sid}:{speaker}", session=sid, tick=tick, speaker=speaker, text=text)
            )
    assert qualify(posts, ["P"], ["E"]) is None


def test_observer_translation_skips_english_and_preserves_original():
    from conflict_sim.translation import english_observer_posts

    english = [{"id": "e", "speaker": "A", "text": "I cannot commit to that coverage."}]

    def forbidden(**kwargs):
        raise AssertionError("English must not trigger translation")

    output, meta = english_observer_posts(english, forbidden)
    assert output == english and meta["calls"] == 0
    original = [{"id": "k", "speaker": "A", "text": "그 지원은 약속할 수 없습니다."}]

    def translate(**kwargs):
        return json.dumps(
            {"translations": [{"id": "k", "text": "I cannot commit to that support."}]}
        )

    output, meta = english_observer_posts(original, translate)
    assert original[0]["text"] == "그 지원은 약속할 수 없습니다."
    assert output[0]["speaker"] == "A" and output[0]["id"] == "k"
    assert meta["records"][0]["original"] == original[0]["text"]
    assert "cannot" in output[0]["text"]


def test_observer_translation_rejects_dropped_ids():
    from conflict_sim.translation import english_observer_posts

    with pytest.raises(ValueError, match="omitted"):
        english_observer_posts(
            [{"id": "k", "text": "지원 불가"}], lambda **_: json.dumps({"translations": []})
        )
