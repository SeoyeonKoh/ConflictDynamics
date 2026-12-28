import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_v16_fixes import world

from conflict_sim.agent import grounding
from conflict_sim.llm import strict_schema
from conflict_sim.local_decisions import (
    ROLES,
    LocalChoice,
    apply_choice,
    choose,
    configure_v21,
    decide_local_work,
)
from conflict_sim.models import GroundedAppraisals
from conflict_sim.nightly_design import build_condition


def configure(w, integrated=True):
    w.cfg = configure_v21(build_condition("D", 1401, "demo")).model_copy(
        update={
            "integrated_operational_context": integrated,
            "independent_decision_recheck": integrated,
        }
    )
    for a in w.agents:
        a.config = w.cfg


def test_actual_alias_failure_rejected_by_wire_schema():
    path = __import__("pathlib").Path("tests/fixtures/recorded_v20_identity_cases.json")
    data = json.loads(path.read_text())
    schema = grounding.reply_schema(["HDS-002"])
    for row in data:
        # Real failed replies pass the legacy schema and fail the new identity contract.
        GroundedAppraisals.model_validate_json(row["response"])
        with pytest.raises(ValidationError):
            schema.model_validate_json(row["response"])
    wire = json.dumps(strict_schema(schema))
    assert "HDS-002" in wire and "박소연" not in wire


@pytest.mark.parametrize("invalid", ["박소연", "HDS-999", "", None])
def test_bad_identity_cannot_bypass_schema_or_silently_change_target(invalid):
    schema = grounding.reply_schema(["HDS-002"])
    row = json.loads(
        __import__("pathlib").Path("tests/fixtures/recorded_v20_identity_cases.json").read_text()
    )[0]
    reply = json.loads(row["response"])
    reply["appraisals"][0]["person"] = invalid
    with pytest.raises(ValidationError):
        schema.model_validate(reply)


def test_ask_retries_real_invalid_response_once_without_unbounded_calls(tmp_path):
    from pathlib import Path

    w = world(tmp_path)
    try:
        configure(w)
        a = w.agent("HDS-005")
        raw = json.loads(Path("tests/fixtures/recorded_v20_identity_cases.json").read_text())[0][
            "response"
        ]
        calls = []

        class Replay:
            def complete(self, **kw):
                calls.append(kw)
                return raw

        a.llm = Replay()
        with pytest.raises(ValueError):
            a._ask(
                "Exact IDs only.",
                {"appraise": ["HDS-002"]},
                grounding.reply_schema(["HDS-002"]),
                "appraisal",
            )
        assert len(calls) == 2
        assert not a.memory.records
    finally:
        w.close()
        w.writer.close()


@pytest.mark.parametrize("person,choice", [(p, c) for p, cs in ROLES.items() for c in cs])
def test_recheck_available_with_open_response_and_all_choices_free(
    tmp_path, monkeypatch, person, choice
):
    w = world(tmp_path)
    try:
        configure(w)
        for p in ROLES:
            apply_choice(
                w, p, 0, LocalChoice(choice="defer_for_evidence", reason="Unresolved."), 22
            )
        assert all(not w.env.org.tasks[v["task"]].done for v in w.local_choices.values())

        def selected(loop, p, cycle):
            return SimpleNamespace(
                choice=choice if p == person else "defer_for_evidence",
                reason="Retain or change after interaction.",
                missing_fact="",
                evidence_owner="",
                revisit_trigger="",
            )

        monkeypatch.setattr("conflict_sim.local_decisions.choose", selected)
        w.tick_now = 38
        decide_local_work(w, 38)
        assert w.local_choices[f"1:{person}"]["choice"] == choice
        assert len(w.local_choices) == 4
        decide_local_work(w, 39)
        assert len(w.local_choices) == 4
    finally:
        w.close()
        w.writer.close()


def test_old_completion_dependency_preserved_when_treatment_off(tmp_path, monkeypatch):
    w = world(tmp_path)
    try:
        configure(w, False)
        for p in ROLES:
            apply_choice(
                w, p, 0, LocalChoice(choice="defer_for_evidence", reason="Unresolved."), 22
            )
        monkeypatch.setattr(
            "conflict_sim.local_decisions.choose",
            lambda *args: pytest.fail("Legacy gate must remain closed"),
        )
        w.tick_now = 38
        decide_local_work(w, 38)
        assert len(w.local_choices) == 2
    finally:
        w.close()
        w.writer.close()


def test_operational_choice_uses_only_received_interaction_with_time_and_personal_context(
    tmp_path, monkeypatch
):
    w = world(tmp_path)
    try:
        configure(w)
        a = w.agent("HDS-005")
        seen = {}
        a.observe("I said: I can consider bounded validation.", tick=20, subjects=[a.name])
        a.observe("HDS-002 said: Keep the distinction explicit.", tick=21, subjects=["HDS-002"])
        a.observe("I said: FUTURE DATA.", tick=99, subjects=[a.name])
        w.agent("HDS-002").observe("I said: PRIVATE OTHER DATA.", tick=21)

        def ask(instructions, payload, *args):
            seen.update(payload)
            return SimpleNamespace(
                choice="protect_existing_delivery", reason="Legitimate retention."
            )

        monkeypatch.setattr(a, "_ask", ask)
        w.tick_now = 22
        choose(w, a.name, 0)
        text = json.dumps(seen)
        assert "bounded validation" in text and "Keep the distinction" in text
        assert "FUTURE DATA" not in text and "PRIVATE OTHER DATA" not in text
        assert "cognitive_context" in seen and "private_memory" in seen
        assert len(w.local_choices) == 0  # Choosing a reply alone never activates work.
    finally:
        w.close()
        w.writer.close()
