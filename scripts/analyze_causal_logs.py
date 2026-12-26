"""Read-only multi-run causal trace audit; no LLM calls or historical writes."""

import argparse
import collections
import hashlib
import json
import re
import sqlite3
from pathlib import Path

FAMILIES = [
    "release-quality-v16-flex-20261225",
    "adaptive-v17-flex-20261225",
    "adaptive-v18-flex-20261226-r1",
    "adaptive-v19-flex-20261226",
]


def rows(p):
    if p.exists():
        with p.open() as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def load(p, default=None):
    return json.loads(p.read_text()) if p.exists() else default


def dump(p, v):
    p.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n")


def analyze(run, out):
    out.mkdir(parents=True, exist_ok=True)
    events = list(rows(run / "events.jsonl"))
    posts = list(rows(run / "corpus/utterances.jsonl"))
    conversations = load(run / "corpus/conversations.json", {})
    config = load(run / "resolved_config.json", {})
    manifest = load(run / "manifest.json", {})
    by_session = collections.defaultdict(list)
    for u in posts:
        by_session[u["conversation_id"]].append(u)
    for us in by_session.values():
        us.sort(key=lambda u: (u["timestamp"], posts.index(u)))
    conn = sqlite3.connect(
        f"file:{(run / 'memory.sqlite').absolute()}?mode=ro&immutable=1", uri=True
    )
    conn.row_factory = sqlite3.Row
    records = [
        {k: v for k, v in dict(x).items() if k != "embedding"}
        for x in conn.execute("select * from records order by created_tick,id")
    ]
    retrievals = [
        dict(x) for x in conn.execute("select rowid,* from retrievals order by tick,rowid")
    ]
    conn.close()
    rid = {x["id"]: x for x in records}
    apps = [r for r in records if r["description"].startswith("After ") and r["session_id"]]
    unsupported = []
    for a in apps:
        m = re.match(r"After .*?, about ([^:]+):", a["description"])
        if not m:
            continue
        person = m[1]
        us = [u for u in by_session[a["session_id"]] if u["timestamp"] <= a["created_tick"]][-30:]
        meta = conversations.get(a["session_id"], {}).get("meta", {})
        generated = [u for u in us if not ("agenda" in meta and u["id"] == a["session_id"])]
        evidence = [u for u in generated if u["speaker"] == person]
        if not evidence:
            unsupported.append(
                dict(
                    memory_id=a["id"],
                    observer=a["agent_id"],
                    assessed_actor=person,
                    tick=a["created_tick"],
                    session=a["session_id"],
                    valence=a["valence"],
                    arousal=a["arousal"],
                    reason=a["description"],
                    agenda=meta.get("agenda"),
                    generated_ids=[u["id"] for u in generated],
                    same_tick_outcomes=[
                        e
                        for e in events
                        if e["kind"] == "outcome"
                        and e["tick"] == a["created_tick"]
                        and e.get("session") == a["session_id"]
                        and e["actor"] == a["agent_id"]
                        and e.get("target") == person
                    ],
                )
            )
    public = [
        u
        for u in posts
        if conversations.get(u["conversation_id"], {}).get("meta", {}).get("public")
        and not (
            "agenda" in conversations.get(u["conversation_id"], {}).get("meta", {})
            and u["id"] == u["conversation_id"]
        )
    ]
    stress = collections.defaultdict(list)
    obs = list(rows(run / "observations.jsonl"))
    for o in obs:
        for name, s in o.get("agents", {}).items():
            stress[name].append((o["tick"], s.get("stress", 0)))
    timeline = collections.defaultdict(
        lambda: dict(
            events=[], utterances=[], memory_written=[], retrievals=[], state=None, calls=[]
        )
    )
    for e in events:
        timeline[e["tick"]]["events"].append(e)
    for u in posts:
        timeline[u["timestamp"]]["utterances"].append(u)
    for r in records:
        timeline[r["created_tick"]]["memory_written"].append(r)
    for r in retrievals:
        r["retrieved_records"] = [
            rid.get(i, {"id": i, "missing": True}) for i in json.loads(r["ids"])
        ]
        timeline[r["tick"]]["retrievals"].append(r)
    for o in obs:
        timeline[o["tick"]]["state"] = o
    audit = list(rows(run / "llm_audit.jsonl"))
    for a in audit:
        if a.get("tick") is not None and a.get("event") in [
            "completion",
            "transport_error",
            "validation_error",
        ]:
            timeline[a["tick"]]["calls"].append(a)
    with (out / "timeline.jsonl").open("w") as f:
        for t, v in sorted(timeline.items()):
            f.write(json.dumps(dict(tick=t, **v), ensure_ascii=False) + "\n")
    tasks = collections.defaultdict(list)
    for e in events:
        if e["kind"] == "task":
            tasks[e["actor"]].append(dict(e["payload"], event_tick=e["tick"]))
    choices = [
        e
        for e in events
        if e["kind"] == "decision" and e["payload"].get("kind") == "local_team_choice"
    ]
    signs = collections.Counter(
        "positive" if a["valence"] > 0 else "negative" if a["valence"] < 0 else "neutral"
        for a in apps
    )
    summary = dict(
        run=str(run),
        status=manifest.get("status"),
        seed=config.get("random_seed"),
        git_commit=manifest.get("git_commit"),
        event_counts=dict(collections.Counter(e["kind"] for e in events)),
        public_generated=len(public),
        appraisals=len(apps),
        appraisal_signs=dict(signs),
        appraisal_mean=sum(a["valence"] for a in apps) / len(apps) if apps else None,
        unsupported_speaker_appraisals=len(unsupported),
        unsupported_nonzero=sum(a["valence"] != 0 for a in unsupported),
        first_unsupported=unsupported[0] if unsupported else None,
        local_choices=choices,
        retrievals=len(retrievals),
        retrieved_missing_ids=sum(i not in rid for r in retrievals for i in json.loads(r["ids"])),
        stress={n: dict(max=max(v for t, v in vs), end=vs[-1][1]) for n, vs in stress.items()},
        completed_ticks=max(timeline) + 1,
        transport_errors=[a for a in audit if a.get("event") == "transport_error"],
        source_sha256={
            str(p.relative_to(run)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [
                run / "events.jsonl",
                run / "memory.sqlite",
                run / "corpus/utterances.jsonl",
                run / "resolved_config.json",
                run / "llm_audit.jsonl",
            ]
            if p.exists()
        },
    )
    dump(out / "summary.json", summary)
    dump(out / "unsupported_appraisals.json", unsupported)
    dump(out / "tasks.json", dict(tasks))
    dump(out / "appraisals.json", apps)
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    summaries = []
    for family in FAMILIES:
        root = a.repo / "runs" / family
        for manifest in sorted(root.rglob("manifest.json")):
            run = manifest.parent
            if (run / "memory.sqlite").exists() and (run / "events.jsonl").exists():
                name = family + "__" + str(run.relative_to(root)).replace("/", "__")
                summaries.append(analyze(run, a.out / name))
    dump(a.out / "comparison.json", summaries)
    print(
        json.dumps(
            [
                dict(
                    run=s["run"],
                    ticks=s["completed_ticks"],
                    public=s["public_generated"],
                    appraisals=s["appraisals"],
                    signs=s["appraisal_signs"],
                    unsupported=s["unsupported_speaker_appraisals"],
                    nonzero=s["unsupported_nonzero"],
                    first=s["first_unsupported"],
                    choices=[
                        (e["tick"], e["actor"], e["payload"]["choice"]) for e in s["local_choices"]
                    ],
                )
                for s in summaries
            ],
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
