import random
from types import SimpleNamespace

import pytest

from conflict_sim.agent import Agent, workflow
from conflict_sim.agent import human as hm
from conflict_sim.company_runtime import build_company_config
from conflict_sim.environment import Environment
from conflict_sim.llm import DemoBackend
from conflict_sim.loop import Loop
from conflict_sim.models import Outcome, Thread, Utterance


def world():
    cfg = build_company_config("release_quality_v13_grounded_work_en")
    backend = DemoBackend()
    agents = [Agent(s, cfg, backend) for s in cfg.agents]
    loop = Loop(
        cfg, agents, Environment(cfg.environment, cfg.agents), backend, random.Random(1), None
    )
    return cfg, loop


def test_actual_revision_cost_is_actor_linked_preserved_and_not_forced_sentiment():
    cfg, loop = world()
    try:
        task = loop.env.org.tasks["X-eng"]
        loop.env.advance(34)
        task.lifecycle = "review"
        task.worked = 6
        task.worked_by["HDS-005"] = 7
        task.summary = "Proposal supplied, allocation unconfirmed."
        task.document = "Proposal"
        loop.env.org.reject(task, "HDS-002", "Revise the support option.", 34)
        loop._notice(task.id, "revision", 34)
        target = loop.agent("HDS-005")
        before_relations = target.state.snapshot()
        for tick in range(35, 43):
            loop.env.org.work(task, tick, actor="HDS-005", rate=0.5)
            loop._task_receipt(task.id, tick)
        row = target._task_receipts[task.id]
        assert row["actual_work_ticks"] == 15
        assert row["actual_revision_work_ticks"] == 8
        assert row["rejections"][0]["by"] == "HDS-002"
        assert row["rejections"][0]["required_effective_revision_ticks"] == 4
        assert target.state.snapshot() == before_relations  # no synthetic relation penalty
        memories = [
            r for r in target.memory.records if r.description.startswith("Workflow receipt:")
        ]
        assert any("HDS-002" in r.subjects and "HDS-005" in r.subjects for r in memories)
        assert len(memories) < 9  # progress updates do not spam milestone memories
        assert (
            target._base_payload()["observed_workflow_evidence"][0]["actual_revision_work_ticks"]
            == 8
        )
        restored = Agent(target.spec, cfg, loop.llm)
        restored.restore(target.snapshot(), target.memory.records, target.memory.vectors)
        assert restored._task_receipts == target._task_receipts
        text = "\n".join(hm.task_receipts(hm.Directory(cfg), restored))
        assert "actual revision=8 ticks" in text
        assert "X-eng" not in loop.agent("HDS-013")._task_receipts
    finally:
        loop.close()


def test_speech_rules_correct_known_factual_denial_without_restricting_opinion(monkeypatch):
    _, loop = world()
    try:
        agent = loop.agent("HDS-005")
        agent._task_receipts["X-eng"] = dict(
            task="X-eng",
            tick=33,
            lifecycle="review",
            owner=agent.name,
            actual_revision_work_ticks=8,
            document_available=True,
            rejections=[{"by": "HDS-002", "tick": 23}],
        )
        false = (
            "I have no workflow receipt showing that Planning accepted "
            "or returned an Engineering proposal."
        )
        assert workflow.speech_error(agent, false)
        progress_only = dict(
            agent._task_receipts["X-eng"],
            rejections=[],
            approved_by=None,
            actual_revision_work_ticks=0,
            document_available=False,
        )
        actual = agent._task_receipts["X-eng"]
        agent._task_receipts["X-eng"] = progress_only
        assert workflow.speech_error(agent, false) is None  # no decision has arrived yet
        agent._task_receipts["X-eng"] = actual
        assert workflow.speech_error(agent, "The returned package added no work for Engineering.")
        for text in (
            "I disagree with the return.",
            "The return was justified.",
            "I distrust that promise.",
            "Engineering support remains uncommitted.",
            "The Engineering package is missing a named owner.",
        ):
            assert workflow.speech_error(agent, text) is None
        thread = Thread(
            [Utterance(id="talk:1", speaker="HDS-002", text="Status?", reply_to=None, timestamp=1)]
        )
        responses = iter([false, "The package was returned; support remains uncommitted."])
        errors = []

        def generate(*args, **kwargs):
            errors.append(kwargs.get("fact_error"))
            return next(responses)

        monkeypatch.setattr(agent, "_speak_once", generate)
        assert agent.speak(thread, None, "Reply", seen=0).startswith("The package was returned")
        assert len(errors) == 2 and errors[0] is None and errors[1]
        monkeypatch.setattr(agent, "_speak_once", lambda *a, **kw: false)
        with pytest.raises(ValueError, match="Workflow fact validation failed"):
            agent.speak(thread, None, "Reply", seen=0)
    finally:
        loop.close()


def test_relationship_appraisal_receives_facts_and_can_stay_neutral(monkeypatch):
    _, loop = world()
    try:
        agent = loop.agent("HDS-005")
        agent._task_receipts["X-eng"] = dict(
            task="X-eng",
            owner=agent.name,
            tick=33,
            lifecycle="review",
            actual_revision_work_ticks=8,
            rejections=[{"by": "HDS-002", "tick": 23}],
        )
        captured = {}

        def ask(instructions, payload, *args):
            captured.update(instructions=instructions, payload=payload)
            return SimpleNamespace(
                appraisals=[
                    SimpleNamespace(
                        person="HDS-002",
                        valence=0,
                        arousal=0.2,
                        reason="The request was a legitimate correction.",
                    )
                ]
            )

        monkeypatch.setattr(agent, "_ask", ask)
        thread = Thread(
            [
                Utterance(
                    id="talk:34",
                    speaker="HDS-002",
                    text="Please check the option.",
                    reply_to=None,
                    timestamp=34,
                )
            ]
        )
        outcome = agent.appraise(thread, Outcome(session_id="talk:34", public=True), 34)
        assert (
            captured["payload"]["observed_workflow_evidence"][0]["actual_revision_work_ticks"] == 8
        )
        assert "cost alone does not establish bad intent" in captured["instructions"]
        assert outcome.received[0].valence == 0
    finally:
        loop.close()


def test_v13_preserves_workload_meetings_and_legacy_defaults():
    old = build_company_config("release_quality_v12_reciprocal_decisions_en")
    new = build_company_config("release_quality_v13_grounded_work_en")
    assert old.task_cost_evidence_enabled is False and old.workflow_speech_rules == []
    assert new.task_cost_evidence_enabled is True
    assert old.scenario.meetings == new.scenario.meetings
    assert len(old.environment.org.tasks) == len(new.environment.org.tasks)
    for a, b in zip(old.environment.org.tasks, new.environment.org.tasks):
        for key in (
            "id",
            "owner",
            "due",
            "effort_ticks",
            "revision_effort_ticks",
            "reviewers",
            "depends_on",
        ):
            assert getattr(a, key) == getattr(b, key)
