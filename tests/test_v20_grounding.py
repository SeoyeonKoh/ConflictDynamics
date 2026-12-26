import json

import pytest
from test_v16_fixes import world
from test_v17_adaptive import V17Fixture

from conflict_sim.agent import grounding
from conflict_sim.local_decisions import LocalChoice, apply_choice, configure_v19, configure_v20
from conflict_sim.models import GroundedAppraisals, Outcome, Thread, Utterance
from conflict_sim.nightly_design import build_condition


def utterance(id="speech", speaker="HDS-005", source_kind="generated_speech"):
    return Utterance(
        id=id,
        speaker=speaker,
        text="A bounded response.",
        reply_to=None,
        timestamp=23,
        source_kind=source_kind,
    )


def reply(person="HDS-005", evidence_ids=None, **kw):
    return GroundedAppraisals.model_validate(
        {
            "appraisals": [
                dict(
                    person=person,
                    valence=0.25,
                    arousal=0.1,
                    reason="New information was useful.",
                    evidence_ids=evidence_ids or ["speech"],
                    task_evidence=[],
                    new_effect_type="new_information",
                    previously_credited_memory_id=None,
                    **kw,
                )
            ]
        }
    )


def prepare(w):
    w.cfg = configure_v20(build_condition("D", 1401, "demo"))
    for a in w.agents:
        a.config = w.cfg
    return w.agent("HDS-003")


def test_agenda_only_never_calls_appraisal_or_creates_interpersonal_memory(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        a = prepare(w)
        monkeypatch.setattr(a, "_ask", lambda *args: pytest.fail("Agenda is not conduct"))
        o = Outcome(session_id="meeting:test:0", public=True)
        before = len(a.memory.records)
        assert a.appraise(Thread([utterance(source_kind="agenda")]), o, 23) == o
        assert len(a.memory.records) == before
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize("valence", [-0.4, 0.0, 0.25])
def test_real_speech_retains_free_scores_and_persists_exact_evidence(
    tmp_path, monkeypatch, valence
):
    w = world(tmp_path)
    try:
        a = prepare(w)
        captured = {}

        def ask(instructions, payload, schema, what, check):
            captured.update(payload)
            r = reply().model_copy(
                update={
                    "appraisals": [reply().appraisals[0].model_copy(update={"valence": valence})]
                }
            )
            check(r)
            return r

        monkeypatch.setattr(a, "_ask", ask)
        thread = Thread(
            [
                utterance("agenda", "HDS-002", "agenda"),
                utterance().model_copy(update={"reply_to": "agenda"}),
            ]
        )
        result = a.appraise(thread, Outcome(session_id="s", public=True), 23)
        assert captured["appraise"] == ["HDS-005"]
        assert [u["id"] for u in captured["conversation"]] == ["speech"]
        assert result.received[0].valence == valence
        assert a.memory.records[-1].evidence == ["speech"]
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize(
    "person,uid", [("HDS-002", "speech"), ("HDS-005", "missing"), ("HDS-005", "agenda")]
)
def test_invalid_actor_or_administrative_citation_fails_before_state_mutation(
    tmp_path, person, uid
):
    w = world(tmp_path)
    try:
        a = prepare(w)
        before = a.state.snapshot()
        with pytest.raises(ValueError):
            grounding.validate(
                a, reply(person, [uid]), [utterance(), utterance("agenda", person, "agenda")], 23
            )
        assert a.state.snapshot() == before
    finally:
        w.close()
        w.writer.close()


def test_worker_and_time_must_match_received_receipt(tmp_path):
    w = world(tmp_path)
    try:
        a = prepare(w)
        a._task_receipts["X-plan"] = {
            "task": "X-plan",
            "owner": "HDS-002",
            "status_as_of_tick": 22,
            "actual_work_by": {"HDS-003": 4},
        }
        r = reply().model_dump()
        r["appraisals"][0]["task_evidence"] = [
            dict(task_id="X-plan", affected_worker="HDS-003", as_of_tick=22)
        ]
        grounding.validate(a, GroundedAppraisals.model_validate(r), [utterance()], 23)
        for field, value in [
            ("affected_worker", "HDS-002"),
            ("as_of_tick", 23),
            ("task_id", "unreceived"),
        ]:
            bad = json.loads(json.dumps(r))
            bad["appraisals"][0]["task_evidence"][0][field] = value
            with pytest.raises(ValueError):
                grounding.validate(a, GroundedAppraisals.model_validate(bad), [utterance()], 23)
    finally:
        w.close()
        w.writer.close()


def test_prior_credit_must_be_same_actor_and_supplied(tmp_path):
    w = world(tmp_path)
    try:
        a = prepare(w)
        m = a.observe(
            "After old, about HDS-002: Earlier help.", tick=20, subjects=["HDS-002", a.name]
        )
        r = reply().model_dump()
        r["appraisals"][0]["previously_credited_memory_id"] = m.id
        with pytest.raises(ValueError):
            grounding.validate(a, GroundedAppraisals.model_validate(r), [utterance()], 23)
    finally:
        w.close()
        w.writer.close()


def test_recorded_retention_reaches_allocator_and_survives_checkpoint(tmp_path):
    w = world(tmp_path)
    try:
        prepare(w)
        apply_choice(
            w,
            "HDS-005",
            0,
            LocalChoice(choice="protect_existing_delivery", reason="Keep queue."),
            22,
        )
        manager = w.agent("HDS-001")
        record = manager._base_payload()["role_action_ledger"]["received_decisions"][0]
        assert record["by"] == "HDS-005" and record["tick"] == 22
        snapshot = manager.snapshot()
        manager._decision_records.clear()
        manager.restore(snapshot, list(manager.memory.records), dict(manager.memory.vectors))
        assert manager._decision_records["0:HDS-005"] == record
        assert w.agent("HDS-008")._decision_records == {}  # no omniscient team-wide private state
        apply_choice(
            w,
            "HDS-005",
            0,
            LocalChoice(choice="protect_existing_delivery", reason="Keep queue."),
            22,
        )
        assert len(manager._decision_records) == 1
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize("calendar", [False, True])
@pytest.mark.parametrize("appraisal", [False, True])
def test_calendar_and_measurement_are_independent(calendar, appraisal):
    base = build_condition("D", 1401, "demo")
    cfg = configure_v20(base, early_calendar=calendar, incremental_appraisal=appraisal)
    assert cfg.incremental_appraisal_calibration == appraisal
    assert any(b.id.startswith("adaptation-") for b in cfg.weekly_operations.blocks) == calendar
    old = configure_v19(base)
    assert cfg.cognitive_bias == old.cognitive_bias
    assert [(t.effort_ticks, t.reviewers) for t in cfg.environment.org.tasks] == [
        (t.effort_ticks, t.reviewers) for t in old.environment.org.tasks
    ]


class EvidenceFixture(V17Fixture):
    def complete(self, **request):
        if request.get("schema") and request["schema"].__name__ == "GroundedAppraisals":
            p = json.loads(request["prompt"])
            return json.dumps(
                {
                    "appraisals": [
                        dict(
                            person=person,
                            valence=0.0,
                            arousal=0.1,
                            reason="Fixture only; no behavioral inference.",
                            evidence_ids=[
                                next(u["id"] for u in p["conversation"] if u["speaker"] == person)
                            ],
                            task_evidence=[],
                            new_effect_type="none",
                            previously_credited_memory_id=None,
                        )
                        for person in p["appraise"]
                    ]
                }
            )
        return super().complete(**request)


@pytest.mark.parametrize("seed", [1400, 1401])
def test_paired_96_tick_integration_with_existing_runner(tmp_path, monkeypatch, seed):
    from test_nightly import plan

    import conflict_sim.experiment as experiment
    from conflict_sim.nightly import Batch

    monkeypatch.setattr(experiment, "DemoBackend", EvidenceFixture)
    for version, configure in [("v19", configure_v19), ("v20", configure_v20)]:
        root = tmp_path / version
        root.mkdir()
        b = Batch(root, plan(revision="v16", conditions=["D"], budget_parent=None))
        cfg = configure(build_condition("D", seed, "demo"))
        folder = root / "pilot/replicate-1"
        assert b.run_job("baseline/1", cfg, folder, "D", seed)
        state = json.loads((folder / "checkpoints/day-999999.json").read_text())
        assert state["tick"] == 96
        corpus = [
            json.loads(x) for x in (folder / "corpus/utterances.jsonl").read_text().splitlines()
        ]
        if version == "v20":
            assert all(
                u["meta"]["source_kind"] == "agenda"
                for u in corpus
                if u["id"].startswith("meeting:") and u["reply-to"] is None
            )
            assert state["agents"]["HDS-001"]["decision_records"]
