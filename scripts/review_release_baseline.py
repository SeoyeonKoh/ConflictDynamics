"""Export actual workload and public evidence for a human baseline-trigger review.

No API calls. This script does not infer hostility from keywords or numeric scores.
"""

import argparse
import json
from pathlib import Path


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def review(run):
    manifest = json.loads((run / "manifest.json").read_text())
    report = {
        "run": str(run),
        "status": manifest["status"],
        "trigger_review": "pending_public_semantic_review",
        "interventions_started": False,
    }
    if manifest["status"] != "completed":
        report["comparison_eligible"] = False
        report["reason"] = "Incomplete run; do not report missing future outcomes as zeros."
        return report, []
    summary = json.loads((run / "summary.json").read_text())
    events = rows(run / "events.jsonl")
    utterances = rows(run / "corpus/utterances.jsonl")
    conversations = json.loads((run / "corpus/conversations.json").read_text())
    public = sorted(
        [
            u
            for u in utterances
            if conversations[u["conversation_id"]]["meta"].get("public")
            and (":sim:" in u["id"] or u["conversation_id"].startswith("talk:"))
        ],
        key=lambda u: (u["timestamp"], u["id"]),
    )
    peer = {
        name: {
            key: task.get(key)
            for key in (
                "owner",
                "worked_by",
                "lifecycle",
                "rejections",
                "approved_by",
                "done_tick",
                "review_tick",
            )
        }
        for name, task in summary["tasks"].items()
        if name.startswith("X-")
    }
    returns = [
        e for e in events if e["kind"] == "task" and e["payload"].get("change") == "revision"
    ]
    report.update(
        comparison_eligible=True,
        ticks=summary["ticks"],
        peer_tasks=peer,
        actual_peer_work_ticks=sum(sum(t["worked_by"].values()) for t in peer.values()),
        peer_returns=sum(len(t["rejections"]) for t in peer.values()),
        all_task_revision_events=len(returns),
        workflow_receipts=sum(
            e["kind"] == "task" and e["payload"].get("change") == "workflow_receipt" for e in events
        ),
        public_generated_utterances=len(public),
    )
    report["workload_interpretation"] = (
        "Assigned preparation/adaptation and return-induced work are different; "
        "task IDs containing rework are not proof of a return."
    )
    return report, public


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report, public = review(args.run)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "review_metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (args.out / "public_evidence.json").write_text(json.dumps(public, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {k: report[k] for k in ("status", "comparison_eligible", "trigger_review")},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
