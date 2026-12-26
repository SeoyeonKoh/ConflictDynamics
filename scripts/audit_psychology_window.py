import collections
import json
import sqlite3
from pathlib import Path

root = Path("runs/real-integrated-v21-20261226")
report = []
for p in sorted(root.glob("seed-*/*")):
    if (
        not (p / "manifest.json").exists()
        or json.loads((p / "manifest.json").read_text())["status"] != "completed"
    ):
        continue
    requests = [json.loads(x) for x in (p / "requests.jsonl").read_text().splitlines()]
    conn = sqlite3.connect(f"file:{(p / 'memory.sqlite').absolute()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    committed = [
        dict(x)
        for x in conn.execute(
            "select id,agent_id,created_tick,description,valence,evidence "
            "from records where created_tick>=32 and description like 'After %'"
        )
    ]
    conn.close()
    accepted = []
    flag = []
    invalid = []
    # Match accepted memory rows, so unsuccessful/retry outputs are never counted as state changes.
    for q in requests:
        if q.get("schema") != "GroundedAppraisals" or not q.get("response"):
            continue
        payload = json.loads(q["prompt"])
        lines = {u["id"]: u for u in payload["conversation"]}
        for a in json.loads(q["response"])["appraisals"]:
            match = next(
                (
                    m
                    for m in committed
                    if m["agent_id"] == q["context"].get("agent")
                    and m["created_tick"] == q["context"].get("tick")
                    and m["description"].endswith(f"about {a['person']}: {a['reason']}")
                    and m["valence"] == a["valence"]
                ),
                None,
            )
            if match is None:
                continue
            rec = {
                "memory_id": match["id"],
                "observer": match["agent_id"],
                "tick": match["created_tick"],
                **a,
            }
            accepted.append(rec)
            if any(
                uid not in lines or lines[uid]["speaker"] != a["person"]
                for uid in a["evidence_ids"]
            ):
                invalid.append(rec)
            if a["new_effect_type"] in ["none", "promise"] and a["valence"] > 0:
                flag.append(rec | {"status": "needs_semantic_review_not_automatic_score_error"})
            elif (
                any(
                    s in a["reason"].lower()
                    for s in [
                        "not new help",
                        "not additional help",
                        "without adding new",
                        "routine",
                    ]
                )
                and a["valence"] > 0
            ):
                flag.append(rec | {"status": "needs_semantic_review_not_automatic_score_error"})
    seen = {x["memory_id"]: x for x in accepted}
    flags = {x["memory_id"]: x for x in flag}
    report.append(
        {
            "run": str(p),
            "accepted_grounded_appraisals": len(seen),
            "invalid_citations_committed": len(invalid),
            "signs": dict(
                collections.Counter(
                    "+" if x["valence"] > 0 else "-" if x["valence"] < 0 else "0"
                    for x in seen.values()
                )
            ),
            "incremental_effect_review_candidates": list(flags.values()),
            "accepted": list(seen.values()),
        }
    )
Path("/tmp/v21-psychology-audit.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n"
)
print(
    json.dumps(
        [{k: v for k, v in x.items() if k != "accepted"} for x in report],
        ensure_ascii=False,
        indent=2,
    )
)
