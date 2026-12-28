"""Replay the recorded v24 T1 branch with and without `remaining_work_replan`. No API.

Every completion is the stored response to a byte-identical request, and every vector comes from
the study's embedding cache. A request the study never made is a miss: it is reported, not
invented. The one exception is `--supply-plan`, which answers the new re-plan with a plan written
here, to show the engine carries it out. That plan is checker input, not model behaviour.
"""

import argparse
import json
import random
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from conflict_sim.agent import Agent
from conflict_sim.environment import Environment
from conflict_sim.intervention_levels import level_setup
from conflict_sim.llm import EmbedCache
from conflict_sim.loop import Loop
from conflict_sim.models import Config
from conflict_sim.storage import RunWriter, read_memory
from conflict_sim.usage_audit import current_context

REPO = Path(__file__).resolve().parents[1]
STUDY = REPO / "runs/actionable-interventions-v24-final-20261227"
SOURCE = REPO / "runs/autonomous-interventions-20261227/bridge"
TASK = "L-005-defer_for_evidence-1"
OWNER = "HDS-005"


class Miss(Exception):
    pass


class Recorded:
    """Stored responses by exact request; repeated requests are answered in recorded order."""

    model_embed = "text-embedding-3-small"  # part of the cache key

    def __init__(self, path, supplied=None):
        self.rows = defaultdict(list)
        for line in path.read_text().splitlines():
            r = json.loads(line)
            if "response" in r:
                self.rows[r["system"], r["prompt"], r["schema"]].append(r["response"])
        self.supplied = supplied
        self.served, self.misses, self.supplied_used = 0, [], 0

    def complete(self, **kw):
        schema = kw["schema"].__name__ if kw.get("schema") else None
        queue = self.rows.get((kw["system"], kw["prompt"], schema))
        if queue:
            self.served += 1
            return queue.pop(0)
        context = current_context()
        miss = {k: context.get(k) for k in ("tick", "agent", "call_type")}
        if "You are re-planning the rest of the day now." in kw["prompt"]:
            text = kw["prompt"].split("You are re-planning the rest of the day now.")[1]
            miss["replan"] = text.strip().splitlines()[0]
            if self.supplied and miss["agent"] == OWNER:
                self.misses.append(miss | {"answered_by": "checker"})
                self.supplied_used += 1
                return json.dumps(self.supplied)
        self.misses.append(miss)
        raise Miss(json.dumps(miss, ensure_ascii=False))

    def embed(self, texts):
        self.misses.append({"embedding_texts": len(texts)})
        raise Miss("An embedding the study never requested")


def replay(folder, *, replan, supplied=None, last_tick=75):
    branch = STUDY / "branches/T1"
    folder.mkdir(parents=True)
    # The cache is opened read-write by EmbedCache, so it works on a copy.
    for path in STUDY.glob("shared_exact_embeddings.sqlite*"):
        shutil.copy2(path, folder / path.name)
    recorded = Recorded(branch / "requests.jsonl", supplied)
    backend = EmbedCache(recorded, folder / "shared_exact_embeddings.sqlite")
    cfg = Config.model_validate(json.loads((branch / "resolved_config.json").read_text()))
    cfg = cfg.model_copy(update={"remaining_work_replan": replan, "workers": 1})
    loop = Loop(
        cfg,
        [Agent(a, cfg, backend) for a in cfg.agents],
        Environment(cfg.environment, cfg.agents),
        backend,
        random.Random(cfg.random_seed),
        RunWriter(folder),
    )
    try:
        loop.restore(
            json.loads((SOURCE / "FINAL.json").read_text()), read_memory(SOURCE, readonly=True)
        )
        level_setup(
            "T1",
            60,
            folder,
            json.loads((STUDY / "COMMON_SOLUTION.json").read_text())["solution"],
            candidate_context=json.loads((STUDY / "candidate_context.json").read_text()),
        )(loop)
        differences, stopped = [], None
        recorded_states = {
            r["tick_exclusive"]: r
            for r in map(json.loads, (branch / "state_window.jsonl").read_text().splitlines())
        }
        try:
            while loop.tick_now <= last_tick:
                loop.run_until(loop.tick_now)
                now = {
                    "agents": {a.name: a.state.snapshot() for a in loop.agents},
                    "tasks": {t.id: t.snapshot() for t in loop.env.org.tasks.values()},
                }
                was = recorded_states[loop.tick_now]
                if json.loads(json.dumps(now)) != {k: was[k] for k in now}:
                    differences.append(loop.tick_now - 1)
        except Miss as miss:
            stopped = str(miss)
        task = loop.env.org.tasks[TASK]
        return {
            "remaining_work_replan": replan,
            "recorded_responses_served": recorded.served,
            "recorded_responses_unused": sum(map(len, recorded.rows.values())),
            "ticks_completed_through": loop.tick_now - 1,
            "ticks_with_different_state": differences,
            "requests_not_in_the_study": recorded.misses,
            "stopped_at": stopped,
            "checker_plans_used": recorded.supplied_used,
            "task": {"worked": task.worked, "done_tick": task.done_tick, "due": task.due},
        }
    finally:
        loop.close()
        loop.writer.close()
        backend.close()


def supplied_plan():
    """What is left of the task first, then the queue: written by the checker."""
    cfg = json.loads((STUDY / "branches/T1/resolved_config.json").read_text())
    from conflict_sim.agent.human import Directory

    title = Directory(Config.model_validate(cfg)).title
    empty = {"task": None, "person": None, "people": [], "about": None, "place": "the office"}
    return {
        "plan": [
            empty | dict(kind="work", task=title[TASK], until="10:15", text="Finish what is left."),
            empty | dict(kind="work", task=title["W-005"], until="13:00", text="The queue."),
            empty | dict(kind="eat", place="the cafeteria", until="14:00", text="Lunch."),
            empty
            | dict(kind="work", task=title["W-005"], until="tomorrow 09:00", text="The queue."),
        ]
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="replan-replay-") as scratch:
        scratch = Path(scratch)
        result = {
            "api_calls": 0,
            "off": replay(scratch / "off", replan=False),
            "on": replay(scratch / "on", replan=True),
            "on_with_checker_plan": replay(
                scratch / "supplied", replan=True, supplied=supplied_plan()
            ),
        }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
