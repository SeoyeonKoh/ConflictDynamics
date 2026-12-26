import json
import sqlite3
from collections import Counter
from pathlib import Path

from conflict_sim.intervention_trial import usage_in


def analyze(root):
    output = []
    for folder in sorted(root.glob("seed-*/*")):
        if not folder.is_dir():
            continue
        cfg = json.loads((folder / "resolved_config.json").read_text())
        manifest = json.loads((folder / "manifest.json").read_text())
        events = [
            json.loads(x)
            for x in (folder / "events.jsonl").read_text().splitlines()
            if json.loads(x)["tick"] >= 32
        ]
        audit = (
            [json.loads(x) for x in (folder / "llm_audit.jsonl").read_text().splitlines()]
            if (folder / "llm_audit.jsonl").exists()
            else []
        )
        requests = (
            [json.loads(x) for x in (folder / "requests.jsonl").read_text().splitlines()]
            if (folder / "requests.jsonl").exists()
            else []
        )
        conversations = (
            json.loads((folder / "corpus/conversations.json").read_text())
            if (folder / "corpus/conversations.json").exists()
            else {}
        )
        posts = (
            [
                json.loads(x)
                for x in (folder / "corpus/utterances.jsonl").read_text().splitlines()
                if json.loads(x)["timestamp"] >= 32
            ]
            if (folder / "corpus/utterances.jsonl").exists()
            else []
        )
        public = [
            u
            for u in posts
            if conversations[u["conversation_id"]]["meta"].get("public")
            and not (
                "agenda" in conversations[u["conversation_id"]]["meta"]
                and u["id"] == u["conversation_id"]
            )
        ]
        generated = [
            u
            for u in posts
            if not (
                "agenda" in conversations[u["conversation_id"]]["meta"]
                and u["id"] == u["conversation_id"]
            )
        ]
        conn = sqlite3.connect(
            f"file:{(folder / 'memory.sqlite').absolute()}?mode=ro&immutable=1", uri=True
        )
        conn.row_factory = sqlite3.Row
        apps = [
            dict(r)
            for r in conn.execute(
                "select id,agent_id,description,created_tick,valence,arousal,session_id,evidence "
                "from records where created_tick>=32 and description like 'After %' "
                "order by created_tick,id"
            )
        ]
        conn.close()
        work = Counter(
            (e["actor"], e["payload"].get("task"))
            for e in events
            if e["kind"] == "action"
            and e["payload"].get("kind") == "accepted_activity"
            and e["payload"].get("activity") == "work"
        )
        parsed = []
        for r in requests:
            if r.get("schema") in ["Appraisals", "GroundedAppraisals"]:
                try:
                    parsed.extend(
                        [
                            {
                                "observer": r["context"].get("agent"),
                                "tick": r["context"].get("tick"),
                                **v,
                            }
                            for v in json.loads(r.get("response", "{}")).get("appraisals", [])
                        ]
                    )
                except ValueError:
                    pass
        d = {
            "folder": str(folder),
            "status": manifest["status"],
            "seed": cfg["random_seed"],
            "arm": folder.name,
            "public": public,
            "generated": generated,
            "appraisals": apps,
            "appraisal_replies": parsed,
            "accepted_work": [
                dict(worker=k[0], task=k[1], ticks=v) for k, v in sorted(work.items())
            ],
            "decisions": [e for e in events if e["kind"] == "decision"],
            "action_events": [
                e
                for e in events
                if e["kind"] == "action"
                and e["payload"].get("kind")
                not in ["accepted_activity", "work", "rest", "eat", "move", "leave"]
            ],
            "rejected": [e for e in events if e["kind"] == "rejected"],
            "validation_errors": [a for a in audit if "validation" in a.get("event", "")],
            "completion_tiers": dict(
                Counter(a.get("service_tier") for a in audit if a["event"] == "completion")
            ),
            "models": dict(Counter(a.get("model") for a in audit if a["event"] == "completion")),
            "usage": usage_in(folder),
            "initial": json.loads((folder / "INITIAL.json").read_text()),
        }
        output.append(d)
    (root / "ANALYSIS.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    lines = []
    for d in output:
        lines += [
            "\n## " + d["folder"],
            str({k: d[k] for k in ["status", "usage", "completion_tiers", "models"]}),
        ]
        lines += [
            "PUBLIC " + str(u["timestamp"]) + " " + u["id"] + " " + u["speaker"] + ": " + u["text"]
            for u in d["public"]
        ]
        lines += [
            "APPRAISAL "
            + str(x["created_tick"])
            + " "
            + x["id"]
            + " "
            + str(x["valence"])
            + " "
            + x["description"]
            for x in d["appraisals"]
        ]
    (root / "review_packet.md").write_text("\n\n".join(lines) + "\n")
    print(
        json.dumps(
            [
                {
                    k: x[k]
                    for k in ["folder", "status", "usage", "accepted_work", "completion_tiers"]
                }
                for x in output
            ],
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    import sys

    analyze(Path(sys.argv[1]))
