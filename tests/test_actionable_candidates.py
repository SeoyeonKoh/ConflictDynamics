import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from conflict_sim.intervention_levels import (
    PARTIES,
    CandidatePosition,
    candidate_agreement,
    level_setup,
)


def plans():
    retain = dict(ruling="retain", rationale="Keep", assignments=[], deadlines=[])
    active = dict(
        ruling="change",
        rationale="Check existing evidence",
        assignments=[dict(task="L-1", target="HDS-014")],
        deadlines=[dict(task="L-1", due=74)],
    )
    return active, dict(
        candidates=[dict(id="status_quo", solution=retain), dict(id="bounded", solution=active)],
        selected_id="bounded",
    )


def test_choice_is_not_agreement_or_automatic_assignment():
    active, context = plans()
    yes = dict(
        choice="candidate", candidate_id="bounded", reason="Own choice", modified_solution=None
    )
    no = dict(choice="status_quo", candidate_id=None, reason="Decline", modified_solution=None)
    assert candidate_agreement({PARTIES[0]: yes, PARTIES[1]: no}, active, context) is None
    assert candidate_agreement({PARTIES[0]: yes}, active, context) is None
    for bad in (None, "invented_candidate"):
        invalid = yes | dict(candidate_id=bad)
        assert candidate_agreement({p: invalid for p in PARTIES}, active, context) is None
    assert candidate_agreement({p: yes for p in PARTIES}, active, context) == active
    assert candidate_agreement({p: no for p in PARTIES}, active, context)["assignments"] == []


def test_same_operations_can_have_different_reasons_and_alternative_ids():
    active, context = plans()
    positions = {
        p: dict(
            choice="modify",
            candidate_id=None,
            reason=p,
            modified_solution=active | dict(rationale=p),
        )
        for p in PARTIES
    }
    assert candidate_agreement(positions, active, context) == active
    positions[PARTIES[1]]["modified_solution"] = active | dict(deadlines=[dict(task="L-1", due=75)])
    assert candidate_agreement(positions, active, context) is None
    with pytest.raises(ValidationError):
        CandidatePosition.model_validate(dict(choice="accept", reason="bad"))


def test_control_does_not_read_or_disclose_candidate_dossier(tmp_path):
    loop = SimpleNamespace(before_tick=None, tick_now=60)
    level_setup("C0", 60, tmp_path, {}, candidate_context={"invalid": "must not read"})(loop)
    loop.before_tick()
    assert list(tmp_path.iterdir()) == []


def test_real_checkpoint_candidate_native_changes_and_no_capacity_fallback(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    audit = importlib.import_module("audit_actionable_candidates")
    if not (audit.OLD / "bridge/FINAL.json").exists():
        pytest.skip("Local research checkpoint is not distributed")
    result = audit.audit()
    assert result["selected_id"] == "bound_HDS-014"
    selected = next(c for c in result["candidates"] if c["id"] == result["selected_id"])
    assert selected["solution"]["assignments"]
    assert selected["work_slot_bound"] == 6
    assert selected["free_verification"]
    monkeypatch.setattr(audit, "free_slots", lambda *args: [])
    with pytest.raises(ValueError):
        audit.audit()
