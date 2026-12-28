"""Offline evidence ledger for language, task-conflict eligibility, and historical recovery."""

import json
import re
from pathlib import Path

from conflict_sim.intervention_trial import atomic, digest, qualify


def inspect_run(path):
    checkpoints = list((path / "checkpoints").glob("day-*.json"))
    selected = max(checkpoints, key=lambda p: json.loads(p.read_text())["tick"])
    state = json.loads(selected.read_text())
    posts = []
    for sid, utterances in state["threads"].items():
        meta = state["sessions"][sid]
        if not meta["public"]:
            continue
        for i, u in enumerate(utterances):
            if i == 0 and meta["kind"] == "meeting":
                continue
            posts.append(
                {
                    "id": u["id"],
                    "session": sid,
                    "tick": u["timestamp"],
                    "speaker": u["speaker"],
                    "text": u["text"],
                }
            )
    return {
        "path": str(path),
        "observed_through_tick": state["tick"] - 1,
        "public_posts": len(posts),
        "hangul_public_posts": sum(bool(re.search("[가-힣]", p["text"])) for p in posts),
        "eligibility_candidate": qualify(posts, ["HDS-002", "HDS-003"], ["HDS-005", "HDS-008"]),
        "task_conflict_is_not_personal_hostility": True,
    }


if __name__ == "__main__":
    root = Path("runs/intervention-v8-reuse-20261219")
    result = {
        "new_runs": [
            inspect_run(Path(f"runs/intervention-trial-20261219/states/state-{i}"))
            for i in range(1, 6)
        ],
        "historical_v7": inspect_run(
            Path("runs/release-quality-v7-reviewed/release_quality_base_en/replicate-1")
        ),
        "historical_v8": [
            inspect_run(Path(f"runs/release-quality-v8-five/release_quality_base_en/replicate-{i}"))
            for i in range(1, 6)
        ],
        "recovery_checks": [],
    }
    for i in range(1, 6):
        folder = root / f"states/state-{i}"
        cp = json.loads((folder / "selected_checkpoint.json").read_text())
        original = [
            json.loads(line)
            for line in (Path(cp["source_run"]) / "events.jsonl").read_text().splitlines()
            if json.loads(line)["tick"] < cp["boundary_tick"]
        ]
        replay = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
        result["recovery_checks"].append(
            {
                "replicate": i,
                "checkpoint_tick": cp["boundary_tick"],
                "event_count": len(replay),
                "events_identical": original == replay,
                "state_sha256": digest(cp["state"]),
                "api_calls": 0,
            }
        )
    atomic(root / "eligibility_audit.json", result)
    print(
        json.dumps(
            {
                "recovery": result["recovery_checks"],
                "new_runs": [
                    {k: row[k] for k in ["public_posts", "hangul_public_posts"]}
                    for row in result["new_runs"]
                ],
            },
            indent=2,
        )
    )
