import importlib
import json
from pathlib import Path

import pytest

from conflict_sim.intervention_redesign import (
    MANAGER,
    PARTICIPANTS,
    REVIEWS,
    TASK,
    VOTERS,
    Choice,
    Contract,
    install,
    preflight,
    select,
)
from conflict_sim.intervention_trial import digest
from conflict_sim.models import Config


@pytest.fixture
def data(monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(repo / "scripts"))
    audit = importlib.import_module("audit_actionable_candidates")
    validation = importlib.import_module("validate_intervention_redesign")
    if not (validation.SOURCE / "FINAL.json").exists():
        pytest.skip("Local frozen research checkpoint absent")
    cfg = Config.model_validate(json.loads((validation.STUDY / "resolved_config.json").read_text()))
    state = json.loads((validation.SOURCE / "FINAL.json").read_text())
    return audit, validation, cfg, state


@pytest.fixture
def world(data, tmp_path):
    audit, v, cfg, state = data
    folder = tmp_path / "world"
    folder.mkdir()
    loop = audit.build_loop(v.SOURCE, folder, cfg, state)
    loop.tick_now = 62
    loop.env.org.now = 62
    yield loop, folder, v.catalog(cfg, state)
    loop.close()
    loop.writer.close()


def choice(cid=None, plan=None):
    return dict(
        choice="modify" if plan else "candidate" if cid else "keep_current",
        candidate_id=cid,
        reason="Deliberate checker choice, not model behavior",
        modified_solution=plan,
    )


@pytest.mark.parametrize("arm", ["T1", "T2", "T3"])
@pytest.mark.parametrize("accept", [True, False])
def test_real_environment_transition_is_separate_from_acceptance(world, arm, accept):
    loop, folder, options = world
    before = {p: loop.agent(p).state.snapshot() for p in PARTICIPANTS}
    c = Contract(loop, arm, folder, options, "bounded_HDS-014")
    c.decide({p: choice("bounded_HDS-014" if accept else None) for p in VOTERS}, 62)
    assert loop.env.org.tasks[TASK].owner == ("HDS-014" if accept or arm == "T3" else "HDS-005")
    assert loop.env.org.tasks[TASK].worked == 0
    assert {p: loop.agent(p).state.snapshot() for p in PARTICIPANTS} == before


def test_recipient_veto_is_real_and_missing_or_unknown_choice_is_not_acceptance(world):
    w, f, catalog = world
    yes = {p: choice("bounded_HDS-014") for p in VOTERS}
    no = yes | {"HDS-014": choice()}
    assert select(w, "T2", no, catalog, "bounded_HDS-014") is None
    for malformed in [dict(list(yes.items())[:-1]), yes | {"HDS-014": choice("invented")}]:
        with pytest.raises(ValueError):
            select(w, "T2", malformed, catalog, "bounded_HDS-014")
    assert w.env.org.tasks[TASK].owner == "HDS-005"


def test_semantic_agreement_ignores_descriptive_ruling_and_rationale(world):
    w, f, catalog = world
    plan = dict(
        ruling="change", rationale="One reason", assignments=[], deadlines=[dict(task=TASK, due=74)]
    )
    positions = {
        p: choice(plan=plan | dict(ruling="retain" if i else "change", rationale=p))
        for i, p in enumerate(VOTERS)
    }
    assert select(w, "T1", positions, catalog, "bounded_HDS-014") is not None
    positions["HDS-014"] = choice()
    assert select(w, "T1", positions, catalog, "bounded_HDS-014") is None


@pytest.mark.parametrize(
    "bad",
    [
        dict(assignments=[dict(task=TASK, target="HDS-999")], deadlines=[dict(task=TASK, due=74)]),
        dict(assignments=[], deadlines=[dict(task=TASK, due=63)]),
        dict(assignments=[dict(task="Q-perf", target="HDS-014")], deadlines=[]),
    ],
)
def test_impossible_or_out_of_scope_plan_is_rejected_without_partial_mutation(world, bad):
    w, f, catalog = world
    before = digest(w.env.snapshot())
    plan = dict(ruling="change", rationale="Adversarial checker proposal", **bad)
    result = preflight(w, plan, 62)
    assert result["rejected"]
    assert digest(w.env.snapshot()) == before
    c = Contract(w, "T2", f, catalog, "bounded_HDS-014")
    r = c.decide({p: choice(plan=plan) for p in VOTERS}, 62)
    assert r["implemented"]["applied"] == []
    assert digest(w.env.snapshot()) == before


def test_completed_and_future_work_cannot_be_reallocated(world):
    w, f, catalog = world
    from conflict_sim.intervention_redesign import materialize

    plan = materialize(w, next(o for o in catalog if o["id"] == "bounded_HDS-014"))
    t = w.env.org.tasks[TASK]
    t.done_tick = 61
    assert preflight(w, plan, 62)["rejected"]
    t.done_tick = None
    t.activation = None
    t.spec = t.spec.model_copy(update={"arrives": 1000000})
    assert preflight(w, plan, 62)["rejected"]
    assert t.owner == "HDS-005"


def test_scope_preserves_revision_right_and_does_not_hard_lock_owner(world):
    w, f, catalog = world
    c = Contract(w, "T3", f, catalog, "bounded_HDS-014")
    no = {p: choice() for p in VOTERS}
    c.decide(no, 62)
    with pytest.raises(ValueError):
        c.decide(no, 63)
    with pytest.raises(ValueError):
        c.decide(no, 63, revision_reason="Appeal")
    # Explicit manager decision to restore the original state remains lawful.
    w.tick_now = 63
    r = c.decide(
        no, 63, manager_choice=choice("original_allocation"), revision_reason="Recorded appeal"
    )
    assert w.env.org.tasks[TASK].owner == "HDS-005" and w.env.org.tasks[TASK].due == 88
    assert r["revision_reason"] == "Recorded appeal"


def test_control_install_is_exact_no_op_without_a_baseline_run(world, tmp_path):
    w, f, catalog = world
    before = digest(w.checkpoint(include_live=True))
    hook = w.before_tick
    target = tmp_path / "no-output"
    assert install(w, "C0", target, catalog, "bounded_HDS-014") is None
    assert w.before_tick is hook and digest(w.checkpoint(include_live=True)) == before
    assert not target.exists()


@pytest.mark.parametrize("arm", ["T1", "T2", "T3"])
def test_same_meeting_opportunities_but_different_manager_authority(world, arm):
    w, f, catalog = world
    # Observe closure/appraisal opportunities only; return the existing outcome, not a model score.
    called = []
    for agent in w.agents:

        def appraise(thread, outcome, tick, p=agent.name):
            called.append((p, tick))
            return outcome

        agent.appraise = appraise
    c = Contract(w, arm, f, catalog, "bounded_HDS-014")
    sid = c.open_meeting(60)
    s = w.live[sid]
    assert set(p.agent.name for p in s.participants) == set(PARTICIPANTS)
    assert s.turns_per_tick == 8 and len(s.facilitation_stages) == 4
    s.turn_cursor = 8
    c.manager_turn(s, lambda t: False, 61, True)
    text = s.thread.utterances[-1].text
    assert s.thread.utterances[-1].source_kind == "intervention_statement"
    assert (
        ("prescribe no solution" in text)
        if arm == "T1"
        else str(next(o for o in catalog if o["id"] == "bounded_HDS-014")) in text
    )
    for tick in REVIEWS:
        review = w.live[c.open_meeting(tick)]
        assert len(review.facilitation_stages) == 2 and review.turns_per_tick == 8
        assert set(p.agent.name for p in review.participants) == set(PARTICIPANTS)
        review.turn_cursor = 0
        c.manager_turn(review, lambda t: False, tick, False)
    review.finish("free-opportunity-check")
    w._close(review.id, 69)
    assert ("HDS-014", 69) in called


def test_formal_record_reaches_completion_boundary_including_direct_speech(world):
    from types import SimpleNamespace

    w, f, catalog = world
    c = Contract(w, "T3", f, catalog, "bounded_HDS-014")
    c.decide({p: choice() for p in VOTERS}, 62)
    captured = []
    for pid in PARTICIPANTS:
        w.agent(pid).llm = SimpleNamespace(complete=lambda **kw: captured.append(kw) or "No API")
    c.expose_to_judgments()
    for pid in PARTICIPANTS:
        for text in ["Human action", '{"kind":"appraisal"}', "Direct speech"]:
            w.agent(pid).llm.complete(system="S", prompt=text, model="unused", schema=None)
            assert "binding_managerial_decision" in captured[-1]["prompt"]
            assert "HDS-014" in captured[-1]["prompt"]
            assert captured[-1]["prompt"].count("Received formal intervention record") == 1
    with pytest.raises(ValueError, match="newer"):
        Contract(w, "T3", f, catalog, "bounded_HDS-014")
    w.tick_now = 63  # checkpoint is next tick; decision62 is now committed
    restored = Contract(w, "T3", f, catalog, "bounded_HDS-014")
    assert restored.view() == c.view()
    with pytest.raises(ValueError, match="another"):
        Contract(w, "T2", f, catalog, "bounded_HDS-014")


def test_missing_ledger_cannot_silently_resume_past_decision(world):
    w, f, catalog = world
    w.tick_now = 63
    with pytest.raises(ValueError, match="matching"):
        Contract(w, "T3", f, catalog, "bounded_HDS-014")


def test_full_hearing_delivers_equal_invitations_and_allows_voluntary_silence(world):
    from collections import Counter

    from conflict_sim.models import Decision

    w, f, catalog = world
    c = Contract(w, "T3", f, catalog, "bounded_HDS-014")
    called = []
    for a in w.agents:

        def decide(thread, instructions, seen, tick, p=a.name):
            return Decision(
                urge=0 if p == "HDS-014" else 1,
                reply_to=None,
                reflection="Checker explicitly declines or objects",
                expression="neutral",
                importance=3,
                valence=0,
                arousal=0,
            )

        def speak(*a, **k):
            return "I object to this transfer; this is checker speech, not observed behavior."

        def appraise(thread, outcome, tick, p=a.name):
            called.append(p)
            return outcome

        a.decide = decide
        a.speak = speak
        a.appraise = appraise
    sid = c.open_meeting(60)
    s = w.live[sid]
    s.step(60)
    s.step(61)
    invitations = Counter(d["agent"] for d in s.decisions if d.get("facilitated_invitation"))
    assert invitations == Counter({p: 4 for p in PARTICIPANTS})
    assert not any(u.speaker == "HDS-014" for u in s.thread.utterances)
    assert any(d.get("reason") == "declined_invitation" for d in s.decisions)
    s.finish("checker end")
    w._close(sid, 62)
    assert "HDS-014" in called


@pytest.mark.parametrize("arm", ["T1", "T2", "T3"])
def test_initial_and_scheduled_revision_hook_with_declining_checker_choices(world, arm):
    w, f, catalog = world
    asked = []
    for a in w.agents:

        def ask(*args, p=a.name, **kwargs):
            asked.append(p)
            return Choice.model_validate(choice())

        a._ask = ask
        a.appraise = lambda thread, outcome, tick: outcome
    w.tick_now = 60
    c = install(w, arm, f, catalog, "bounded_HDS-014")
    w.before_tick()
    initial = w.live["meeting:contract_60:1"]
    initial.finish("checker end")
    w._close(initial.id, 62)
    w.tick_now = 62
    w.before_tick()
    assert set(asked) == set(VOTERS)
    assert w.env.org.tasks[TASK].owner == ("HDS-014" if arm == "T3" else "HDS-005")
    w.tick_now = 68
    w.before_tick()
    review = w.live["meeting:contract_68:2"]
    review.finish("checker end")
    w._close(review.id, 69)
    w.tick_now = 69
    w.before_tick()
    assert len([r for r in c.history if r["kind"] == "decision"]) == 2
    w.before_tick()
    assert len([r for r in c.history if r["kind"] == "decision"]) == 2
    assert (MANAGER in asked) == (arm == "T3")


def test_completed_work_review_does_not_invent_new_assignment_judgment(world):
    w, f, catalog = world
    c = install(w, "T3", f, catalog, "bounded_HDS-014")
    c.decide({p: choice() for p in VOTERS}, 62)
    w.tick_now = 69
    w.env.org.tasks[TASK].done_tick = 66
    w.before_tick()  # NoAPI would fail if an unnecessary model judgment were attempted.
    assert c.history[-1]["kind"] == "review_closed"
    assert w.env.org.tasks[TASK].owner == "HDS-014"


def test_duplicate_conflicting_operations_are_not_last_write_wins(world):
    w, f, catalog = world
    p = dict(
        ruling="change",
        rationale="Checker conflicting plan",
        assignments=[dict(task=TASK, target="HDS-014"), dict(task=TASK, target="HDS-005")],
        deadlines=[],
    )
    assert preflight(w, p, 62)["rejected"][0]["reason"] == "duplicate_or_conflicting_operations"
    assert w.env.org.tasks[TASK].owner == "HDS-005"


def test_recovery_bundle_contains_matching_engine_ledger_and_memory(world, data, tmp_path):
    import hashlib
    import shutil

    w, f, catalog = world
    c = Contract(w, "T3", f, catalog, "bounded_HDS-014")
    c.decide({p: choice() for p in VOTERS}, 62)
    import sqlite3

    # Real runs clone this source DB before opening the writer. Seed the checker likewise.
    audit, validation, cfg, _ = data
    with sqlite3.connect(f"file:{validation.SOURCE / 'memory.sqlite'}?mode=ro", uri=True) as db:
        db.backup(w.writer.db)
        expected_records = db.execute("select count(*) from records").fetchone()[0]
    bundle = c.save_recovery_bundle()
    with sqlite3.connect(bundle / "memory.sqlite") as db:
        assert db.execute("select count(*) from records").fetchone()[0] == expected_records
    assert expected_records > 0
    manifest = json.loads((bundle / "manifest.json").read_text())
    for name, sha in manifest["sha256"].items():
        assert hashlib.sha256((bundle / name).read_bytes()).hexdigest() == sha
    state = json.loads((bundle / "checkpoint.json").read_text())
    assert state["tick"] == 63
    folder = tmp_path / "resumed"
    folder.mkdir()
    shutil.copy2(bundle / "intervention_contract.json", folder / "intervention_contract.json")
    audit, validation, cfg, _ = data
    resumed = audit.build_loop(bundle, folder, cfg, state)
    try:
        restored = install(resumed, "T3", folder, catalog, "bounded_HDS-014")
        assert restored.history == c.history
        assert resumed.env.org.tasks[TASK].owner == "HDS-014"
        assert restored.initial_work == c.initial_work
    finally:
        resumed.close()
        resumed.writer.close()


def test_recurrent_deviation_and_return_are_all_recorded(world):
    w, f, catalog = world
    c = Contract(w, "T3", f, catalog, "bounded_HDS-014")
    c.decide({p: choice() for p in VOTERS}, 62)
    task = w.env.org.tasks[TASK]
    for tick, owner in [(63, "HDS-005"), (64, "HDS-014"), (65, "HDS-005")]:
        task.owner = owner  # instrumentation adversary, not an experimental action
        c.monitor(tick)
    assert len([r for r in c.history if r["kind"] == "unregistered_change"]) == 3


@pytest.mark.parametrize("tier,allowed", [("flex", True), ("default", False), (None, False)])
def test_real_sdk_mock_transport_confirms_flex_and_zero_sdk_retries(tier, allowed):
    import httpx
    from openai import OpenAI

    from conflict_sim.intervention_redesign import install_flex_wire_guard
    from conflict_sim.llm import OpenAIBackend

    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-6-luna",
                "service_tier": tier,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "offline"},
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    client = OpenAI(
        api_key="offline-not-a-key",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    backend = OpenAIBackend(client, flex=True, flex_fallback=False)
    install_flex_wire_guard(backend)
    try:
        if allowed:
            assert (
                backend.complete(
                    system="S", prompt="P", model="gpt-6-luna", temperature=0, json_mode=False
                )
                == "offline"
            )
        else:
            with pytest.raises(Exception):
                backend.complete(
                    system="S", prompt="P", model="gpt-6-luna", temperature=0, json_mode=False
                )
        assert len(seen) == 1
        assert seen[0]["service_tier"] == "flex"
        assert backend._flex_client.max_retries == 0
    finally:
        client.close()


def test_embedding_is_not_misrepresented_as_flex_and_requires_separate_permission():
    from types import SimpleNamespace

    import httpx

    from conflict_sim.intervention_redesign import install_flex_wire_guard

    client = httpx.Client()
    backend = SimpleNamespace(
        flex=True, flex_fallback=False, client=SimpleNamespace(_client=client)
    )
    request, _ = install_flex_wire_guard(backend)
    try:
        with pytest.raises(RuntimeError, match="Embedding"):
            request(
                httpx.Request("POST", "https://api.openai.com/v1/embeddings", json={"input": ["x"]})
            )
        with pytest.raises(RuntimeError, match="Non-Flex"):
            request(
                httpx.Request(
                    "POST",
                    "https://api.openai.com/v1/chat/completions",
                    json={"service_tier": "default"},
                )
            )
    finally:
        client.close()


def test_live_hearing_resume_preserves_manager_script_and_cursor(world, data, tmp_path):
    import shutil

    from conflict_sim.intervention_redesign import validate_recovery_bundle

    w, f, catalog = world
    w.tick_now = 60
    c = install(w, "T2", f, catalog, "bounded_HDS-014")
    sid = c.open_meeting(60)
    session = w.live[sid]
    session.turn_cursor = 8  # native checkpoint after two complete stages
    bundle = c.save_recovery_bundle()
    state = validate_recovery_bundle(bundle)
    audit, _, cfg, _ = data
    dest = tmp_path / "hearing-resume"
    dest.mkdir()
    shutil.copy2(bundle / "intervention_contract.json", dest / "intervention_contract.json")
    resumed = audit.build_loop(bundle, dest, cfg, state)
    try:
        install(resumed, "T2", dest, catalog, "bounded_HDS-014")
        live = resumed.live[sid]
        assert live.turn_cursor == 8
        live._facilitated_turn(61)
        assert "nonbinding proposal" in live.thread.utterances[-1].text
        assert live.turn_cursor == 9
    finally:
        resumed.close()
        resumed.writer.close()
    (bundle / "intervention_contract.json").write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        validate_recovery_bundle(bundle)


def test_final_tick_observer_records_all_affected_people_and_recovery(world):
    w, f, catalog = world
    c = install(w, "T3", f, catalog, "bounded_HDS-014")
    c.decide({p: choice() for p in VOTERS}, 62)
    w.tick_now = 75
    w.env.org.tasks[TASK].owner = "HDS-005"
    w.on_tick(w, [], [])
    row = json.loads((f / "v25_state_window.jsonl").read_text())
    assert row["tick_exclusive"] == 76
    assert set(row["agents"]) == set(PARTICIPANTS)
    assert row["tasks"][TASK]["owner"] == "HDS-005"
    assert c.history[-1]["kind"] == "unregistered_change"
    assert (f / "recovery/next-76/manifest.json").exists()


def test_offline_validation_uses_independent_state_and_correct_source_digest(tmp_path):
    import sys
    from copy import deepcopy

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import validate_intervention_redesign as validation

    if not (validation.SOURCE / "FINAL.json").exists():
        pytest.skip("needs the unpublished v23 run records in runs/")
    state = json.loads((validation.SOURCE / "FINAL.json").read_text())
    expected = digest(deepcopy(state))
    output = tmp_path / "validation"
    validation.validate(output)
    protocol = json.loads((output / "PROTOCOL.json").read_text())
    assert protocol["source_checkpoint_sha256"] == expected
    assert json.loads((output / "FREE_VALIDATION.json").read_text())["frozen_inputs_unchanged"]
