"""Paired deterministic source ablation on saved model answers, never a behavioral rerun."""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from conflict_sim.agent import Agent
from conflict_sim.models import Appraisals, Config, Outcome, Thread, Utterance


class NoAPI:
    def complete(self, **kw):
        raise AssertionError("No API calls allowed")

    def embed(self, *a, **kw):
        raise AssertionError("No API calls allowed")


def run(repo, audit, out):
    result = []
    for s in json.loads((audit / "comparison.json").read_text()):
        path = Path(s["run"])
        path = path if path.is_absolute() else repo / path
        cfg = Config.model_validate(json.loads((path / "resolved_config.json").read_text()))
        sessions = json.loads((path / "corpus/conversations.json").read_text())
        posts = [json.loads(x) for x in (path / "corpus/utterances.jsonl").read_text().splitlines()]
        by = defaultdict(list)
        for u in posts:
            by[u["conversation_id"]].append(u)
        apps = json.loads(
            (
                audit
                / (
                    path.relative_to(repo).parts[1]
                    + "__"
                    + "__".join(path.relative_to(repo).parts[2:])
                )
                / "appraisals.json"
            ).read_text()
        )
        grouped = defaultdict(list)
        for a in apps:
            grouped[(a["agent_id"], a["session_id"], a["created_tick"])].append(a)
        counts = {}
        cases = []
        unreplayable = []
        for (observer, sid, tick), answers in grouped.items():
            chosen = {
                re.match(r"After .*?, about ([^:]+):", a["description"])[1]: a for a in answers
            }
            us = sorted(
                [u for u in by[sid] if u["timestamp"] <= tick], key=lambda u: u["timestamp"]
            )
            for treatment in [False, True]:
                agent = Agent(
                    next(a for a in cfg.agents if a.name == observer),
                    cfg.model_copy(
                        update={
                            "source_grounding": treatment,
                            "appraisal_evidence_grounding": False,
                        }
                    ),
                    NoAPI(),
                )
                thread = Thread(
                    [
                        Utterance(
                            id=u["id"],
                            speaker=u["speaker"],
                            text=u["text"],
                            reply_to=u["reply-to"],
                            timestamp=u["timestamp"],
                            source_kind="agenda"
                            if treatment and "agenda" in sessions[sid]["meta"] and u["id"] == sid
                            else "generated_speech",
                        )
                        for u in us
                    ]
                )
                captured = []

                def ask(instructions, payload, schema, what, check):
                    missing = set(payload["appraise"]) - chosen.keys()
                    if missing:
                        raise ValueError(f"Cannot replay actors {missing}")
                    captured.extend(payload["appraise"])
                    reply = Appraisals(
                        appraisals=[
                            dict(
                                person=p,
                                valence=chosen[p]["valence"],
                                arousal=chosen[p]["arousal"],
                                reason=chosen[p]["description"].split(": ", 1)[1],
                            )
                            for p in payload["appraise"]
                        ]
                    )
                    check(reply)
                    return reply

                agent._ask = ask
                try:
                    o = agent.appraise(
                        thread,
                        Outcome(session_id=sid, public=sessions[sid]["meta"].get("public", False)),
                        tick,
                    )
                except ValueError as e:
                    unreplayable.append(
                        dict(observer=observer, session=sid, tick=tick, error=str(e))
                    )
                    continue
                expected = set(chosen)
                counts[treatment] = counts.get(treatment, 0) + len(captured)
                if not treatment and set(captured) != expected:
                    raise AssertionError(
                        (sid, observer, "historical eligibility mismatch", captured, list(chosen))
                    )
                actual_speakers = {
                    u["speaker"]
                    for u in us[-30:]
                    if not ("agenda" in sessions[sid]["meta"] and u["id"] == sid)
                } - {observer}
                if treatment:
                    assert set(captured) == actual_speakers
                    assert all(r.valence == chosen[r.speaker]["valence"] for r in o.received)
                    removed = expected - set(captured)
                    if removed:
                        cases.append(
                            dict(
                                observer=observer,
                                session=sid,
                                tick=tick,
                                removed=sorted(removed),
                                retained=sorted(captured),
                            )
                        )
        result.append(
            dict(
                run=str(path.relative_to(repo)),
                old_assessments=counts.get(False, 0),
                new_assessments=counts.get(True, 0),
                removed_count=sum(len(c["removed"]) for c in cases),
                cases=cases,
                unreplayable=unreplayable,
            )
        )
    out.write_text(
        json.dumps(
            dict(
                method=(
                    "Original answers held fixed; only source eligibility changed. "
                    "No downstream behavioral or LLM semantic effect measured."
                ),
                runs=result,
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--audit", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    run(a.repo.absolute(), a.audit, a.out)
