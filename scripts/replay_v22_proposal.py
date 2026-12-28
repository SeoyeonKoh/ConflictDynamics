"""Replay one recorded failed proposal into an isolated boundary snapshot, with no API.

The downstream assignment/work are explicit functional-test inputs, never model behavior.
"""

import argparse
import json
import random
import tempfile
from pathlib import Path

from conflict_sim.agent import Agent
from conflict_sim.agent.human import Directory, to_action
from conflict_sim.environment import Environment
from conflict_sim.loop import Loop
from conflict_sim.models import Action, Config
from conflict_sim.storage import RunWriter, read_memory


class NoAPI:
    def complete(self, **kwargs):
        raise AssertionError("No API allowed in functional replay")

    def embed(self, *args, **kwargs):
        raise AssertionError("No API allowed in functional replay")


def replay(source):
    cfg = Config.model_validate(json.loads((source / "resolved_config.json").read_text()))
    cp = json.loads((source / "FINAL.json").read_text())
    requests = [json.loads(line) for line in (source / "requests.jsonl").read_text().splitlines()]
    q = next(
        q
        for q in requests
        if q.get("schema") == "HumanAction"
        and json.loads(q["response"]).get("kind") == "propose_allocation"
    )
    reply = json.loads(q["response"])
    with tempfile.TemporaryDirectory(prefix="v22-noapi-replay-") as scratch:
        backend = NoAPI()
        w = Loop(
            cfg,
            [Agent(a, cfg, backend) for a in cfg.agents],
            Environment(cfg.environment, cfg.agents),
            backend,
            random.Random(1401),
            RunWriter(Path(scratch)),
        )
        try:
            w.restore(cp, read_memory(source, readonly=True))
            tick = cp["tick"]
            w.env.org.now = tick
            proposer = w.agent(q["context"]["agent"])
            a = to_action(Directory(cfg), reply, w._view(proposer, tick, 1, "afternoon"))
            task = w.env.org.tasks[a.task]
            before = task.snapshot()
            states = {a.name: a.state.snapshot() for a in w.agents}
            assert w._apply(proposer, a, tick, 1) is None
            assert task.snapshot() == before
            pid = next(e.payload["id"] for e in w._events if e.kind == "allocation_proposal")
            manager = w.agent(cfg.allocation_authority)
            option = next(
                o
                for o in w._view(manager, tick + 1, 1, "afternoon").allocation_options
                if o.proposal_id == pid
            )
            assert option.proposed_owner == a.target
            # Explicit test controls below; do not label these as actual LLM choices.
            assign = Action(
                kind="assign",
                task=a.task,
                target=a.target,
                expression="neutral",
                reflection="Functional test decision only",
                importance=1,
                valence=0,
                arousal=0,
            )
            assert w._apply(manager, assign, tick + 1, 1) is None
            assert task.owner == a.target and task.worked == before["worked"]
            record = w.agent(a.target)._task_receipts[a.task]
            assert record["allocation_history"][-1]["by"] == manager.name
            assert record["activation"]["by"] == proposer.name
            w.env.office.location[a.target] = "office"
            work = Action(
                kind="work",
                task=a.task,
                expression="neutral",
                reflection="Functional test work only",
                importance=1,
                valence=0,
                arousal=0,
            )
            assert w._apply(w.agent(a.target), work, tick + 2, 1) is None
            assert task.worked_by.get(a.target, 0) == before["worked_by"].get(a.target, 0) + 1
            assert {a.name: a.state.snapshot() for a in w.agents} == states
            return dict(
                method=(
                    "NoAPI functional replay from observed FINAL48 boundary, "
                    "not exact pre47 state or post-fix LLM experiment"
                ),
                original_failure_tick=q["context"]["tick"],
                replay_tick=tick,
                recorded_proposal=a.model_dump(),
                actual_task_scope=task.spec.description,
                proposal_owner_unchanged=True,
                manager_received_option=option.model_dump(),
                controlled_assignment_receipt=record,
                controlled_work_delta=1,
                states_unchanged_without_appraisal=True,
                limitations=[
                    "Later assignment and work are test inputs, not generated decisions.",
                    "Clarification scope is not measured validation, support coverage or consent.",
                    "No downstream psychological interpretation is fabricated.",
                ],
            )
        finally:
            w.close()
            w.writer.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.source)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: v
                for k, v in result.items()
                if k not in ["recorded_proposal", "controlled_assignment_receipt"]
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
