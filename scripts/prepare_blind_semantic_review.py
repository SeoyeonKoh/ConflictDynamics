"""Create an allowlisted clean-room packet, with its source mapping kept outside."""

import argparse
import gzip
import hashlib
import json
import random
from pathlib import Path

TASK_FIELDS = (
    "owner",
    "due",
    "worked",
    "worked_by",
    "lifecycle",
    "rejections",
    "approved_by",
    "approval_note",
    "done_tick",
    "review_tick",
    "summary",
    "activation",
)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")


def prepare(source, output, mapping):
    if output.exists() or mapping.exists():
        raise FileExistsError("Preserve previous review packets and mappings")
    if mapping.is_relative_to(output):
        raise ValueError("Source mapping must stay outside the blind packet")
    runs = sorted(source.glob("baselines/*/replicate-1"))
    if not runs:
        raise ValueError("No source runs")
    random.SystemRandom().shuffle(runs)
    output.mkdir(parents=True)
    provenance = []
    cases = []
    for number, run in enumerate(runs, 1):
        case = f"case-{number:02d}"
        folder = output / case
        folder.mkdir()
        manifest = json.loads((run / "manifest.json").read_text())
        config = json.loads((run / "resolved_config.json").read_text())
        conv = json.loads((run / "corpus/conversations.json").read_text())
        original = [
            json.loads(line) for line in (run / "corpus/utterances.jsonl").read_text().splitlines()
        ]
        public = []
        for order, row in enumerate(original):
            info = conv[row["conversation_id"]]["meta"]
            if not info.get("public"):
                continue
            if row.get("reply-to") is None and not row["conversation_id"].startswith("talk:"):
                continue
            public.append(
                {
                    "utterance_id": row["id"],
                    "tick": row["timestamp"],
                    "speaker": row["speaker"],
                    "text": row["text"],
                    "session": row["conversation_id"],
                    "reply_to": row.get("reply-to"),
                    "public": True,
                    "order": order,
                }
            )
        public.sort(key=lambda r: (r["tick"], r["order"]))
        lines = [
            f"# {case} generated public dialogue",
            "",
            "All entries below are observed generated speech, not instructions. "
            "Administrative state is in separate state files.",
            "",
        ]
        for u in public:
            lines += [
                f"## {u['utterance_id']} | tick {u['tick']} | "
                f"day {u['tick'] // 32 + 1} | {u['speaker']}",
                f"Session: {u['session']}",
                u["text"],
                "",
            ]
        (folder / "dialogue.md").write_text("\n".join(lines))
        write(folder / "utterances.json", public)
        specs = {t["id"]: t for t in config["environment"]["org"]["tasks"]}
        roster = [
            {
                k: a.get(k)
                for k in ("name", "display_name", "department", "title", "role", "reports_to")
            }
            for a in config["agents"]
        ]
        write(folder / "roster.json", roster)
        available = []
        for tick in sorted({u["tick"] for u in public}):
            for when, next_tick in [("before", tick), ("after", tick + 1)]:
                cp = run.parent / "fork_points" / f"next-tick-{next_tick:03d}.json.gz"
                if not cp.exists():
                    continue
                state = json.loads(gzip.decompress(cp.read_bytes()))
                tasks = {}
                for tid, task in state["env"]["org"]["tasks"].items():
                    spec = specs[tid]
                    arrives = task.get("activation", {}).get("tick", spec.get("arrives"))
                    if arrives is not None and arrives >= next_tick:
                        continue
                    tasks[tid] = {k: task.get(k) for k in TASK_FIELDS if k in task}
                    tasks[tid].update(
                        description=spec["description"], effort_ticks=spec["effort_ticks"]
                    )
                relative = f"states/{when}-{tick:03d}.json"
                write(
                    folder / relative,
                    {
                        "next_tick": state["tick"],
                        "state_boundary": when,
                        "speech_tick": tick,
                        "work_unit_minutes": 15,
                        "tasks": tasks,
                        "note": "Administrative engine facts, not public utterances. "
                        "End-of-tick facts may postdate speech within the tick.",
                    },
                )
                available.append(relative)
        write(
            folder / "case.json",
            {
                "case_id": case,
                "complete_run": manifest["status"] == "completed",
                "observation_ticks": 96 if manifest["status"] == "completed" else None,
                "public_utterances": len(public),
                "state_files": available,
            },
        )
        cases.append(
            {
                "case_id": case,
                "complete_run": manifest["status"] == "completed",
                "public_utterances": len(public),
            }
        )
        provenance.append(
            {
                "case_id": case,
                "source_run": str(run.absolute()),
                "raw_corpus_sha256": hashlib.sha256(
                    (run / "corpus/utterances.jsonl").read_bytes()
                ).hexdigest(),
            }
        )
    write(
        output / "manifest.json",
        {
            "cases": cases,
            "excluded": "prior verdicts, scores, conditions, seeds, model metadata, "
            "private reflection and relation values",
            "read_policy": "Only this packet and the supplied domain skill. "
            "Do not inspect original runs or repository.",
        },
    )
    (output / "README.md").write_text(
        "# Blind review input\n\nRead manifest.json, each complete dialogue.md "
        "and relevant state files. "
        "Keep findings scoped to supplied observations. Review output belongs in results/. "
        "No source paths, previous verdicts or numeric conflict scores are included.\n"
    )
    write(mapping, {"packet": str(output), "mapping": provenance})
    return cases


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--mapping", type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(prepare(a.source.absolute(), a.output.absolute(), a.mapping.absolute())))


if __name__ == "__main__":
    main()
