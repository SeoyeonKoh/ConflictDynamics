import json
import random
from datetime import datetime, timedelta

import pytest
import yaml
from test_early_exchange_bias import FixtureBackend

from conflict_sim.agent import Agent, workflow
from conflict_sim.agent import human as hm
from conflict_sim.environment import Environment
from conflict_sim.intervention_trial import atomic
from conflict_sim.local_decisions import LocalChoice, apply_choice, configure_v16
from conflict_sim.loop import Loop
from conflict_sim.nightly import KST, Batch, Plan, family_budget
from conflict_sim.nightly_design import build_condition
from conflict_sim.storage import RunWriter


class ChoiceFixture(FixtureBackend):
    def complete(self, **request):
        schema = request.get("schema")
        if schema and schema.__name__ == "LocalTeamChoice":
            payload = json.loads(request["prompt"])
            return json.dumps(
                {
                    "choice": next(iter(payload["allowed_choices"])),
                    "reason": "A bounded local choice, demo only.",
                }
            )
        return super().complete(**request)


def world(path):
    cfg = configure_v16(build_condition("D", 1400, "demo"))
    backend = ChoiceFixture()
    return Loop(
        cfg,
        [Agent(a, cfg, backend) for a in cfg.agents],
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(1400),
        RunWriter(path),
    )


def test_duplicate_task_labels_round_trip_to_original_task(tmp_path):
    w = world(tmp_path)
    try:
        d = hm.Directory(w.cfg)
        assert d.title["W-external-backend"] != d.title["W-external-web"]
        for tid in ["W-external-backend", "W-external-web"]:
            assert d.by_title[d.title[tid]] == tid
        reply = dict(
            thought="Work on my maintenance.",
            kind="work",
            task=d.title["W-external-backend"],
            person=None,
            people=[],
            about=None,
            place=d.place("office"),
            say=None,
            rating=None,
            face="neutral",
            importance=1,
            valence=0,
            arousal=0,
        )
        action = hm.to_action(d, reply, w.env.env_view("HDS-006"))
        assert action.task == "W-external-backend"
        w.env.advance(24)
        assert w.env.apply("HDS-006", action, 24) is None
    finally:
        w.close()
        w.writer.close()


def test_revision_cost_is_worker_linked_not_reviewer_or_owner_assumption(tmp_path):
    w = world(tmp_path)
    try:
        task = w.env.org.tasks["X-eng-rework"]
        w.env.advance(40)
        task.lifecycle = "review"
        task.worked = task.spec.effort_ticks
        task.worked_by = {"HDS-006": 9}
        w.env.org.reject(task, "HDS-002", "Specific correction", 40)
        for t in range(41, 44):
            w.env.org.work(task, t, "HDS-006", rate=0.25)
        w._task_receipt(task.id, 43)
        receipt = w.agent("HDS-002")._task_receipts[task.id]
        assert receipt["actual_revision_work_by"] == {"HDS-006": 3}
        assert receipt["rejections"][0]["by"] == "HDS-002"
        assert workflow.bias_context(w.agent("HDS-002"))["personally_borne_revision_ticks"] == 0
        text = "My review has already taken 3 revision ticks."
        assert workflow.speech_error(w.agent("HDS-002"), text)
        assert (
            workflow.speech_error(w.agent("HDS-002"), "I disagree and distrust that promise.")
            is None
        )
        assert "personally performed=0" in "\n".join(
            hm.task_receipts(hm.Directory(w.cfg), w.agent("HDS-002"))
        )
    finally:
        w.close()
        w.writer.close()


def test_choices_create_real_other_team_work_and_resume_without_duplicates(tmp_path):
    w = world(tmp_path / "one")
    try:
        w.tick_now = 22
        w.env.advance(22)
        before = {a.name: a.state.snapshot() for a in w.agents}
        apply_choice(
            w,
            "HDS-002",
            0,
            LocalChoice(choice="maintain_full_acceptance", reason="Need an actual impact response"),
            22,
        )
        apply_choice(
            w,
            "HDS-005",
            0,
            LocalChoice(choice="protect_existing_delivery", reason="Existing obligations remain"),
            22,
        )
        tasks = [t for t in w.env.org.tasks.values() if t.activation]
        assert {t.owner for t in tasks} == {"HDS-005", "HDS-003"}
        assert all(t.spec.arrives == 22 for t in tasks)
        assert {a.name: a.state.snapshot() for a in w.agents} == before
        for task in tasks:
            w.env.org.work(task, 23, task.owner, rate=1)
            w._task_receipt(task.id, 23)
            assert task.worked_by == {task.owner: 1}
        apply_choice(
            w,
            "HDS-002",
            1,
            LocalChoice(choice="maintain_full_acceptance", reason="Still need response"),
            38,
        )
        assert len([t for t in w.env.org.tasks.values() if t.activation]) == 2
        w.tick_now = 23
        state = w.checkpoint(include_live=True)
        restored = world(tmp_path / "two")
        try:
            restored.restore(
                state, {a.name: (a.memory.records, a.memory.vectors) for a in w.agents}
            )
            assert restored.local_choices == w.local_choices
            for task in tasks:
                actual = restored.env.org.tasks[task.id]
                assert actual.activation == task.activation and actual.spec.arrives == 22
            # Re-entering the same schedule never reissues the choice or creates another task.
            apply_choice(
                restored,
                "HDS-002",
                0,
                LocalChoice(choice="offer_conditional_path", reason="Must not replace"),
                22,
            )
            assert restored.local_choices == w.local_choices
        finally:
            restored.close()
            restored.writer.close()
    finally:
        w.close()
        w.writer.close()


def test_defer_and_conditional_cooperation_are_not_forced_rejection(tmp_path):
    w = world(tmp_path)
    try:
        w.tick_now = 22
        w.env.advance(22)
        apply_choice(
            w,
            "HDS-002",
            0,
            LocalChoice(choice="offer_conditional_path", reason="A valid internal option"),
            22,
        )
        apply_choice(
            w,
            "HDS-005",
            0,
            LocalChoice(choice="offer_bounded_validation", reason="Can offer preparation"),
            22,
        )
        tasks = [t for t in w.env.org.tasks.values() if t.activation]
        assert {t.owner for t in tasks} == {"HDS-003", "HDS-006"}
        assert all(not t.rejections for t in w.env.org.tasks.values())
        apply_choice(
            w, "HDS-005", 1, LocalChoice(choice="defer_for_evidence", reason="Need more facts"), 38
        )
        assert any(
            t.activation and t.activation["choice"] == "defer_for_evidence"
            for t in w.env.org.tasks.values()
        )
    finally:
        w.close()
        w.writer.close()


def test_inherited_family_budget_cannot_reset_or_be_claimed_twice(tmp_path, monkeypatch):
    import conflict_sim.nightly as n

    monkeypatch.setattr(n, "REPO", tmp_path)
    parent = tmp_path / "runs/old"
    parent.mkdir(parents=True)
    atomic(parent / "STATUS.json", {"status": "waiting_for_semantic_review"})
    (parent / "llm_audit.jsonl").write_text(
        json.dumps(
            {
                "event": "completion",
                "input_tokens": 1_000_000,
                "output_tokens": 0,
                "total_tokens": 1_000_000,
            }
        )
        + "\n"
    )
    data = yaml.safe_load(open("conf/research/v16_revised_baseline.yaml"))
    data.update(budget_parent=str(parent), backend="demo")
    root = tmp_path / "runs/new"
    root.mkdir()
    bad = Plan.model_validate(data | {"aggregate_token_cap": 36_000_000})
    with pytest.raises(ValueError, match="ceiling"):
        with family_budget(root, bad):
            pass
    good = Plan.model_validate(data)
    with family_budget(root, good):
        with pytest.raises(RuntimeError, match="in use"):
            with family_budget(root, good):
                pass


def test_v16_full_demo_has_choice_work_without_fixed_speech_or_hostility(tmp_path, monkeypatch):
    import conflict_sim.experiment as experiment

    monkeypatch.setattr(experiment, "DemoBackend", ChoiceFixture)
    data = yaml.safe_load(open("conf/research/v16_revised_baseline.yaml"))
    data.update(
        backend="demo",
        craft=False,
        budget_parent=None,
        stop_at_kst=(datetime.now(KST) + timedelta(hours=6)).isoformat(),
    )
    batch = Batch(tmp_path, Plan.model_validate(data))
    cfg = configure_v16(build_condition("D", 1400, "demo"))
    parent = tmp_path / "seed-1400-D"
    parent.mkdir()
    folder = parent / "replicate-1"
    assert batch.run_job("baseline/1400/D", cfg, folder, "D", 1400)
    summary = json.loads((folder / "summary.json").read_text())
    assert summary["ticks"] == 96
    activated = [t for t in summary["tasks"].values() if t.get("activation")]
    assert len(activated) >= 2
    assert sum(sum(t["worked_by"].values()) for t in activated) > 0
    state = json.loads((folder / "checkpoints/day-999999.json").read_text())
    assert len(state["local_choices"]) == 4
    assert (parent / "baseline_gate_review.json").exists()
    assert (
        json.loads((parent / "baseline_gate_review.json").read_text())["eligible_for_intervention"]
        is False
    )


def test_public_craft_observer_excludes_private_agendas_and_orders_time(tmp_path, monkeypatch):
    pytest.importorskip("convokit")
    from conflict_sim import score

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    records = [
        {
            "id": "agenda",
            "speaker": "A",
            "timestamp": 0,
            "text": "Fixed agenda",
            "conversation_id": "m",
            "reply-to": None,
        },
        {
            "id": "late",
            "speaker": "B",
            "timestamp": 20,
            "text": "Public response",
            "conversation_id": "m",
            "reply-to": "agenda",
        },
        {
            "id": "private",
            "speaker": "B",
            "timestamp": 3,
            "text": "Private thought",
            "conversation_id": "p",
            "reply-to": None,
        },
        {
            "id": "early",
            "speaker": "A",
            "timestamp": 4,
            "text": "Public talk",
            "conversation_id": "talk",
            "reply-to": None,
        },
    ]
    (corpus / "utterances.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    (corpus / "conversations.json").write_text(
        json.dumps(
            {
                "m": {"meta": {"public": True, "kind": "meeting"}},
                "p": {"meta": {"public": False}},
                "talk": {"meta": {"public": True, "kind": "talk"}},
            }
        )
    )
    monkeypatch.setattr(score, "completed_corpus", lambda _: corpus)

    def forecast(c, forecaster, weights, device):
        us = list(c.iter_utterances())
        assert [u.id for u in us] == ["early", "late"]
        return {
            "series": [
                {
                    "id": u.id,
                    "speaker": u.speaker.id,
                    "timestamp": u.timestamp,
                    "p": 0.3,
                    "forecast": 0,
                }
                for u in us
            ],
            "model": {"forecaster": "CRAFT"},
            "threshold": 0.570617,
        }

    monkeypatch.setattr(score, "forecast", forecast)
    r = score.score_public_run(tmp_path, forecaster=object())
    assert r["metrics"]["n_utterances"] == 2
    assert [u["timestamp"] for u in r["series"]] == [4, 20]
    assert not (tmp_path / "scores.json").exists()
    assert (tmp_path / "public-scores.json").exists()
