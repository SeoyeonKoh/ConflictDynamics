import importlib.util
import json
from types import SimpleNamespace

import pytest
from test_v16_fixes import ChoiceFixture, world

from conflict_sim.agent.workflow import current_scope_error
from conflict_sim.local_decisions import configure_v17, decide_local_work
from conflict_sim.nightly_design import build_condition

spec = importlib.util.spec_from_file_location("adaptive", "scripts/run_adaptive_baseline.py")
adaptive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adaptive)


class V17Fixture(ChoiceFixture):
    def complete(self, **request):
        schema = request.get("schema")
        if schema and schema.__name__ == "LocalTeamChoice":
            facts = json.loads(request["prompt"])
            assert "action_scope" in facts
            assert "defer_for_evidence" in facts["allowed_choices"]
            return json.dumps(
                dict(
                    choice="defer_for_evidence",
                    reason="Missing local fact.",
                    missing_fact="Queue scope",
                    evidence_owner="Lead",
                    revisit_trigger="Clarification completed",
                )
            )
        return super().complete(**request)


def test_second_choice_waits_for_completion_and_no_extra_calls(tmp_path):
    w = world(tmp_path)
    try:
        w.cfg = configure_v17(build_condition("D", 1400, "demo"))
        backend = V17Fixture()
        for a in w.agents:
            a.config = w.cfg
            a.llm = backend
        w.tick_now = 22
        decide_local_work(w, 22)
        assert len(w.local_choices) == 2
        for c in w.local_choices.values():
            assert c["evidence_plan"]["evidence_owner"] == "Lead"
        w.tick_now = 38
        decide_local_work(w, 38)
        assert len(w.local_choices) == 2
        for c in list(w.local_choices.values()):
            w.env.org.tasks[c["task"]].done_tick = 38
        w.tick_now = 39
        decide_local_work(w, 39)
        assert len(w.local_choices) == 4
        w.tick_now = 64
        decide_local_work(w, 64)
        assert len(w.local_choices) == 4
    finally:
        w.close()
        w.writer.close()


def test_pending_round_and_ambiguous_training_claim(tmp_path):
    w = world(tmp_path)
    try:
        a = w.agent("HDS-005")
        a._task_receipts = {
            "old": dict(
                task="old",
                completed=True,
                activation=dict(by=a.name, choice="defer_for_evidence", cycle=0),
            ),
            "new": dict(
                task="new",
                completed=False,
                status_as_of_tick=39,
                activation=dict(by=a.name, choice="defer_for_evidence", cycle=1),
            ),
        }
        assert current_scope_error(
            a, "I deferred again and completed the two-tick evidence clarification."
        )
        assert (
            current_scope_error(a, "The first clarification is done; the second remains pending.")
            is None
        )
        assert current_scope_error(a, "Training is unfinished.") is None
        a._task_receipts = {
            "X-eng": dict(
                task="X-eng",
                owner="HDS-005",
                accepted_work_ticks=7,
                actual_work_by={"HDS-005": 7},
                activation=None,
            )
        }
        assert current_scope_error(a, "Engineering has spent four team ticks on the package.")
        assert (
            current_scope_error(a, "Engineering has spent seven team ticks on the package.") is None
        )
    finally:
        w.close()
        w.writer.close()


def test_gate_requires_public_exact_quote_and_study_target():
    row = dict(id="p1", text="That team keeps dismissing our work.", tick=40)
    verdict = adaptive.Verdict(
        label="met",
        utterance_id="p1",
        quote="dismissing our work",
        target="Engineering",
        basis="Attitude attribution.",
        critical_state_error_affects_trigger=False,
    )
    assert adaptive.validate_verdict(verdict, [row]) == row
    assert (
        adaptive.validate_verdict(verdict.model_copy(update={"target": "unrelated"}), [row]) is None
    )
    assert (
        adaptive.validate_verdict(
            verdict.model_copy(update={"critical_state_error_affects_trigger": True}), [row]
        )
        is None
    )
    with pytest.raises(ValueError):
        adaptive.validate_verdict(verdict.model_copy(update={"quote": "invented"}), [row])


def test_adaptation_only_returns_next_parameter():
    cfg = SimpleNamespace(decision_recheck_min_tick=38)
    cp = {"local_choices": {"0:x": {"choice": "defer_for_evidence"}}}
    assert adaptive.choose_next_min_tick(cfg, cp, {"eligible_for_intervention": False})[0] == 32
    assert cfg.decision_recheck_min_tick == 38
    assert adaptive.choose_next_min_tick(cfg, cp, {"eligible_for_intervention": True})[0] == 38


def test_v17_full_96_tick_demo_uses_existing_runner(tmp_path, monkeypatch):
    from test_nightly import plan

    import conflict_sim.experiment as experiment
    from conflict_sim.nightly import Batch

    monkeypatch.setattr(experiment, "DemoBackend", V17Fixture)
    p = plan(revision="v16", conditions=["D"], budget_parent=None)
    batch = Batch(tmp_path, p)
    cfg = configure_v17(build_condition("D", 1400, "demo"))
    assert batch.run_job("baseline/1", cfg, tmp_path / "pilot/replicate-1", "D", 1400)
    cp = json.loads((tmp_path / "pilot/replicate-1/checkpoints/day-999999.json").read_text())
    assert cp["tick"] == 96
    assert len(cp["local_choices"]) == 4
    assert all(c["choice"] == "defer_for_evidence" for c in cp["local_choices"].values())


def test_budget_change_requires_explicit_approval_and_retains_history(tmp_path):
    from test_nightly import plan

    p = plan(revision="v16", conditions=["D"], aggregate_token_cap=5_335_351)
    adaptive.freeze_plan(tmp_path, p)
    raised = p.model_copy(
        update={"aggregate_token_cap": 19_335_351, "approved_family_token_cap": 50_000_000}
    )
    with pytest.raises(ValueError):
        adaptive.freeze_plan(tmp_path, raised)
    approval = tmp_path / "approval.json"
    approval.write_text(
        json.dumps(
            dict(
                source="explicit_user_message",
                user_text="5,000만 승인",
                approved_family_token_cap=50_000_000,
                approved_child_token_cap=19_335_351,
            )
        )
    )
    adaptive.freeze_plan(tmp_path, raised, approval)
    history = json.loads((tmp_path / "BUDGET_REVISIONS.json").read_text())
    assert history[0]["before"]["aggregate_token_cap"] == 5_335_351
    assert history[0]["after"]["aggregate_token_cap"] == 19_335_351


def test_opt_in_four_exact_flex_attempts_preserve_prompt_and_charge_each(tmp_path):
    from test_llm import client_for, completion, httpx

    from conflict_sim.intervention_trial import SharedBudget
    from conflict_sim.llm import OpenAIBackend
    from conflict_sim.nightly_design import build_condition

    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200, json=completion("" if len(requests) < 4 else "Generated response.")
        )

    cfg = build_condition("D", 1400, "openai")
    with client_for(respond) as client:
        raw = OpenAIBackend(client, flex=True, flex_fallback=False)
        budget = SharedBudget(tmp_path, 9_000_000, 9_000_000, empty_response_attempts=4)
        answer = budget.wrap(raw, cfg, tmp_path).complete(
            system="Employee", prompt="Conversation", model="m", temperature=0.8, json_mode=False
        )
    assert answer == "Generated response."
    assert len(requests) == 4 and all(r == requests[0] for r in requests)
    assert requests[0]["service_tier"] == "flex"
    assert raw.usage["speak"]["calls"] == 4 and not budget.reservations
