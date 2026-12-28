import copy
import importlib
from pathlib import Path

import pytest

from conflict_sim.agent.grounding import reply_schema


@pytest.fixture
def probe(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("run_v22_appraisal_factors")


def source():
    return dict(
        system="Original signed incremental appraisal instructions",
        payload={
            "speaker": "A",
            "appraise": ["B"],
            "private_memory": ["Past interpretation"],
            "prior_directed_relationships": {"B": {"relation": 0.2}},
            "conversation": [dict(id="speech", speaker="B", text="Actual observed words")],
            "observed_workflow_evidence": [dict(task="T", actual_work_by={"A": 3})],
            "evidence_contract": dict(
                prior_appraisals=[dict(id="A:7", subjects=["B"])],
                received_task_records=[
                    dict(task="T", status_as_of_tick=4, actual_work_by={"A": 3})
                ],
            ),
        },
    )


def response(**updates):
    fields = dict(
        person="B",
        valence=-0.2,
        arousal=0.3,
        reason="A reason grounded in speech",
        evidence_ids=["speech"],
        task_evidence=[],
        new_effect_type="pressure",
        previously_credited_memory_id=None,
    )
    fields.update(updates)
    return reply_schema(["B"]).model_validate(dict(appraisals=[fields]))


def test_factor_design_balances_all_cells_with_two_repeats(probe):
    tasks = probe.design()
    assert len(tasks) == 32
    assert len({(t["case"], t["clarified"], t["history"], t["repeat"]) for t in tasks}) == 32
    assert probe.design() == tasks


def test_ablation_changes_only_declared_history_bundle(probe):
    case = source()
    before = copy.deepcopy(case)
    for c in [False, True]:
        for h in [False, True]:
            system, payload = probe.variant(case, c, h)
            assert probe.fixed_facts(payload) == probe.fixed_facts(case["payload"])
            assert payload["conversation"] == before["payload"]["conversation"]
            assert bool(payload["private_memory"]) == h
            assert bool(payload["evidence_contract"]["prior_appraisals"]) == h
            assert (probe.CONTRACT in system) == c
    assert case == before


def test_validator_accepts_negative_without_changing_score(probe):
    r = response()
    before = r.model_dump()
    assert probe.check_response(r, source()["payload"]) == []
    assert r.model_dump() == before


@pytest.mark.parametrize(
    "updates,issue",
    [
        ({"evidence_ids": ["absent"]}, "unsupplied_or_wrong_actor_speech"),
        ({"previously_credited_memory_id": "absent"}, "unsupplied_prior_credit"),
        (
            {"task_evidence": [dict(task_id="T", affected_worker="B", as_of_tick=4)]},
            "unsupported_worker_cost_reference",
        ),
        (
            {"task_evidence": [dict(task_id="T", affected_worker="A", as_of_tick=99)]},
            "unsupported_worker_cost_reference",
        ),
    ],
)
def test_invalid_model_responses_remain_failures_not_repaired_successes(probe, updates, issue):
    assert issue in probe.check_response(response(**updates), source()["payload"])


def test_removed_history_cannot_be_cited_as_present(probe):
    _, payload = probe.variant(source(), False, False)
    assert "unsupplied_prior_credit" in probe.check_response(
        response(previously_credited_memory_id="A:7"), payload
    )
