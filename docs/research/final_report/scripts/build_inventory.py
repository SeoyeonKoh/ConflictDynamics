# ruff: noqa: E501
"""List every top-level item under runs/ and which logs each run folder holds. Sizes only; no content."""

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
D = Path(__file__).resolve().parents[1] / "data"
LOGS = [
    "manifest.json",
    "resolved_config.json",
    "events.jsonl",
    "frames.jsonl",
    "inspect.jsonl",
    "llm_audit.jsonl",
    "requests.jsonl",
    "corpus/utterances.jsonl",
    "memory.sqlite",
    "tape.sqlite",
    "summary.json",
    "public-scores.json",
    "scores.json",
    "automatic_metrics.json",
    "treatment.json",
    "state_window.jsonl",
    "baseline_gate_review.json",
]


def main():
    rows = []
    for p in sorted((ROOT / "runs").iterdir()):
        fs = [f for f in p.rglob("*") if f.is_file()] if p.is_dir() else [p]
        rows.append(
            [
                p.name,
                "folder" if p.is_dir() else "file",
                len(fs),
                round(sum(f.stat().st_size for f in fs) / 1e6, 1),
            ]
        )
    with (D / "inventory_folders.csv").open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["name", "kind", "files", "megabytes"])
        w.writerows(rows)
    with (D / "runs.csv").open() as fh, (D / "inventory_logs.csv").open("w", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["run", "version", "run_type", *LOGS])
        for r in csv.DictReader(fh):
            d = ROOT / "runs" / r["run"]
            w.writerow(
                [r["run"], r["version"], r["run_type"], *(int((d / x).exists()) for x in LOGS)]
            )
    print(
        len(rows), "items", sum(r[2] for r in rows), "files", round(sum(r[3] for r in rows)), "MB"
    )


if __name__ == "__main__":
    main()
