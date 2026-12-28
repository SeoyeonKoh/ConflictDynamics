"""All related run census; recovered states and intervention branches remain separate strata."""

import collections
import hashlib
import json
import re
import sqlite3
from pathlib import Path

R = Path.cwd()
out = Path("/tmp/conflict-system-census")
out.mkdir(exist_ok=True)
results = []
for p in sorted((R / "runs").rglob("manifest.json")):
    d = p.parent
    cpath = d / "resolved_config.json"
    if not cpath.exists():
        continue
    c = json.loads(cpath.read_text())
    m = json.loads(p.read_text())
    scenario = c.get("scenario", {}).get("id", "")
    if not scenario.startswith(("release_quality", "handoff")):
        continue
    stratum = (
        "recovered"
        if m.get("status") == "checkpoint_recovered"
        else "intervention"
        if "branches" in d.parts
        else "diagnostic"
        if any(x.startswith(("diagnostic", "real-paired")) for x in d.parts)
        else "selected_state"
        if "states" in d.parts
        else "baseline"
    )
    if c.get("backend") == "demo":
        stratum = "demo"
    events = (
        [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]
        if (d / "events.jsonl").exists()
        else []
    )
    cal = {
        (e["tick"], e["actor"])
        for e in events
        if e["kind"] == "action" and e["payload"].get("kind") == "calendar"
    }
    work = [
        e
        for e in events
        if e["kind"] == "action"
        and e["payload"].get("kind") == "accepted_activity"
        and e["payload"].get("activity") == "work"
    ]
    choices = [
        e
        for e in events
        if e["kind"] == "decision" and e["payload"].get("kind") == "local_team_choice"
    ]
    conv = (
        json.loads((d / "corpus/conversations.json").read_text())
        if (d / "corpus/conversations.json").exists()
        else {}
    )
    us = (
        [json.loads(x) for x in (d / "corpus/utterances.jsonl").read_text().splitlines()]
        if (d / "corpus/utterances.jsonl").exists()
        else []
    )
    public = [
        u
        for u in us
        if conv.get(u["conversation_id"], {}).get("meta", {}).get("public")
        and not (
            "agenda" in conv.get(u["conversation_id"], {}).get("meta", {})
            and u["id"] == u["conversation_id"]
        )
    ]
    candidates = []
    for u in public:
        text = u["text"]
        patterns = {
            "allocation_wait": (
                r"(?i)(until|before|once).{0,140}"
                r"(allocation|what moves|who.*own|name.*owner)"
            ),
            "promise_validation": (
                r"(?i)(I.ll|I will|I can commit|I.ll commit).{0,90}"
                r"(validat|support|coverage)"
            ),
            "propose_before_approval": r"(?i)proposed? owners?|candidate owners?",
            "scope_not_execution": (
                r"(?i)proposal.{0,45}not|not.{0,45}"
                r"(evidence|readiness|commitment)"
            ),
        }
        labels = [k for k, v in patterns.items() if re.search(v, text)]
        if labels:
            candidates.append(
                dict(
                    id=u["id"], tick=u["timestamp"], speaker=u["speaker"], text=text, labels=labels
                )
            )
    docs = {}
    for e in events:
        if (
            e["kind"] == "task"
            and e["actor"].startswith("X-")
            and e["payload"].get("change") in ["review", "approved", "revision"]
        ):
            docs.setdefault(e["actor"], []).append([e["tick"], e["payload"]["change"]])
    row = dict(
        run=str(d.relative_to(R)),
        scenario=scenario,
        backend=c.get("backend"),
        status=m.get("status"),
        stratum=stratum,
        seed=c.get("random_seed"),
        ticks=max((e["tick"] for e in events), default=-1) + 1,
        public=len(public),
        accepted_work_ticks=len(work),
        calendar_work_ticks=sum((e["tick"], e["actor"]) in cal for e in work),
        assignments=[
            e for e in events if e["kind"] == "action" and e["payload"].get("kind") == "assign"
        ],
        local_decisions=[
            dict(
                tick=e["tick"],
                actor=e["actor"],
                **{k: v for k, v in e["payload"].items() if k not in ["tick", "actor"]},
            )
            for e in choices
        ],
        X_document_events=docs,
        lexical_candidates=candidates,
        public_digest=hashlib.sha256(json.dumps(public, sort_keys=True).encode()).hexdigest(),
    )
    if (d / "memory.sqlite").exists():
        db = sqlite3.connect(
            f"file:{(d / 'memory.sqlite').absolute()}?mode=ro&immutable=1", uri=True
        )
        db.row_factory = sqlite3.Row
        apps = [
            dict(x)
            for x in db.execute(
                "select id,agent_id,created_tick,description,valence "
                "from records where description like 'After %'"
            )
        ]
        db.close()
        row["appraisal_signs"] = dict(
            collections.Counter(
                "+" if a["valence"] > 0 else "-" if a["valence"] < 0 else "0" for a in apps
            )
        )
    results.append(row)
(out / "census.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
print("STRATA", collections.Counter(x["stratum"] for x in results))
for x in results:
    if x["stratum"] == "baseline":
        print(
            x["run"],
            x["status"],
            "public",
            x["public"],
            "work",
            x["accepted_work_ticks"],
            "calendar",
            x["calendar_work_ticks"],
            "assign",
            len(x["assignments"]),
            "local",
            [(y["tick"], y["actor"], y.get("choice")) for y in x["local_decisions"]],
            "wait_candidates",
            sum("allocation_wait" in y["labels"] for y in x["lexical_candidates"]),
        )
