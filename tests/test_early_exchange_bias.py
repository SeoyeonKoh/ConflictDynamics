import json
import random

import pytest

from conflict_sim.agent import Agent, workflow
from conflict_sim.company_runtime import apply_initial_relationships, build_company_config
from conflict_sim.environment import Environment
from conflict_sim.llm import DemoBackend
from conflict_sim.loop import Loop
from conflict_sim.models import TaskReviewDecision
from conflict_sim.storage import RunWriter


class FixtureBackend(DemoBackend):
    """Demo-only plumbing, not a model of real review decisions or conflict."""

    def complete(self, **request):
        schema = request.get("schema")
        if schema and schema.__name__ == "TaskDeliverable":
            task = json.loads(request["prompt"])["finished_task"]
            return json.dumps(
                {
                    "document": "\n".join(task.get("required_document_facts", []))
                    + "\nInternal proposal, not measured performance or staffing approval.",
                    "summary": "Proposal supplied; capacity and evidence remain unresolved.",
                }
            )
        if schema and schema.__name__ == "TaskReviewDecision":
            return json.dumps(
                {"decision": "defer", "reason": "Demo fixture: request a clearer option."}
            )
        return super().complete(**request)


def world(path):
    cfg = build_company_config("release_quality_v14_early_exchange_bias_en", backend="demo")
    backend = FixtureBackend()
    agents = [Agent(s, cfg, backend) for s in cfg.agents]
    apply_initial_relationships(agents)
    return Loop(
        cfg,
        agents,
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(cfg.random_seed),
        RunWriter(path),
    )


def test_day_one_both_packages_reach_review_with_free_generated_outcomes(tmp_path):
    loop = world(tmp_path / "demo")
    try:
        loop.run_until(21)
        for task_id in ("X-plan", "X-eng"):
            task = loop.env.org.tasks[task_id]
            assert task.review_tick is not None and task.review_tick < 20
            assert not task.rejections  # the fixture does not return either proposal
            assert sum(task.worked_by.values()) >= task.spec.effort_ticks
        decisions = [
            json.loads(line)
            for line in (tmp_path / "demo/events.jsonl").read_text().splitlines()
            if json.loads(line)["payload"].get("change") == "scheduled_review_decision"
        ]
        assert all(e["tick"] <= 21 and e["payload"]["decision"] == "defer" for e in decisions)
        for task_id in ("X-plan", "X-eng"):
            task = loop.env.org.tasks[task_id]
            assert task.done or any(e["actor"] == task_id for e in decisions)
    finally:
        loop.close()
        loop.writer.close()


@pytest.mark.parametrize("choice", ["approve", "reject", "defer"])
def test_peer_calendar_respects_all_three_generated_choices(tmp_path, monkeypatch, choice):
    loop = world(tmp_path / choice)
    try:
        loop.env.advance(20)
        # Make only this review ready; the other slot must release, not fabricate a document.
        task = loop.env.org.tasks["X-plan"]
        task.lifecycle = "review"
        task.review_round = 1
        task.worked = 6
        task.document = "Available proposal"
        loop.env.office.location["HDS-005"] = "office"
        monkeypatch.setattr(
            loop.agent("HDS-005"),
            "review_task",
            lambda *a: TaskReviewDecision(
                decision=choice, reason="Specific review judgment within role."
            ),
        )
        reserved, worked = loop._calendar(20, 0)
        assert "HDS-005" in reserved and "HDS-002" not in reserved
        assert task.done == (choice == "approve")
        assert bool(task.rejections) == (choice == "reject")
        if choice == "reject":
            assert task.remaining == 4
        assert not worked  # review time is not fabrication of author work
        loop._calendar(21, 0)
        assert len(task.rejections) <= 1
        loop.tick_now = 20
        saved = loop.checkpoint(include_live=True)
        assert saved["calendar_reviewed"] == loop.calendar_reviewed
    finally:
        loop.close()
        loop.writer.close()


def test_bounded_bias_uses_personal_cost_and_real_fulfillment_without_changing_facts(tmp_path):
    loop = world(tmp_path / "bias")
    try:
        agent = loop.agent("HDS-002")
        initial_state = agent.state.snapshot()
        start = workflow.bias_context(agent)
        assert start["activation"] == 0.25 and start["personally_received_returns"] == 0
        row = {
            "task": "X-plan",
            "owner": agent.name,
            "tick": 23,
            "lifecycle": "in_progress",
            "actual_revision_work_ticks": 2,
            "rejections": [{"by": "HDS-005", "tick": 21}],
        }
        agent.receive_task_receipt(row)
        partial = workflow.bias_context(agent)
        assert 0.25 < partial["activation"] < 1
        agent.receive_task_receipt(dict(row, tick=25, actual_revision_work_ticks=4))
        high = workflow.bias_context(agent)
        assert high["hostile_attribution_weight"] == 0.65
        agent.receive_task_receipt(
            dict(
                row, tick=26, lifecycle="done", approved_by="HDS-005", actual_revision_work_ticks=4
            )
        )
        repaired = workflow.bias_context(agent)
        assert repaired["hostile_attribution_weight"] == 0.325
        assert agent.state.snapshot() == initial_state  # no direct relationship/feeling injection
        other = loop.agent("HDS-006")
        assert workflow.bias_context(other) is None
        restored = Agent(agent.spec, agent.config, loop.llm)
        restored.restore(agent.snapshot(), agent.memory.records, agent.memory.vectors)
        assert workflow.bias_context(restored) == repaired
    finally:
        loop.close()
        loop.writer.close()


def test_early_finished_parent_is_received_when_downstream_work_arrives(tmp_path):
    loop = world(tmp_path / "receipt")
    try:
        parent = loop.env.org.tasks["X-eng"]
        parent.lifecycle = "done"
        parent.document = "Actual earlier proposal"
        parent.summary = "Approved option"
        parent.approved_by = "HDS-002"
        loop.env.advance(21)
        loop._task_receipt(parent.id, 21)
        assert "X-eng" not in loop.agent("HDS-003")._task_receipts
        loop.env.advance(34)
        loop._notice("X-plan-rework", "arrived", 34)
        assert loop.agent("HDS-003")._task_receipts["X-eng"]["lifecycle"] == "done"
        assert "X-eng" not in loop.agent("HDS-013")._task_receipts
    finally:
        loop.close()
        loop.writer.close()
