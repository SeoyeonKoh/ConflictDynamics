# ruff: noqa: E501
"""Score every completed corpus with one public-only CRAFT procedure (local weights, no API).

Results go to baseline/report/data only; nothing under runs/ is written.
Run with: uv run --no-sync python docs/research/baseline/report/scripts/rescore_craft.py
"""

import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = Path(__file__).resolve().parents[1] / "data"
SKIP = ("demo", "diagnostic-v20-offline", "recovery", "independent_review", "blind_semantic_review")


def score(chunk):
    from conflict_sim import score as s

    s.save_report = lambda run_dir, result, *a, **k: result  # keep runs/ untouched
    f = s.load_forecaster(s.DEFAULT_WEIGHTS, "cpu")
    # ConvoKit fails when the last batch holds one utterance (documented 2026-12-19), so retry
    # with another batch size. Batching does not change the model or the text.
    cfg = f.forecaster_model._config
    rows = []
    for d in chunk:
        rel = str(Path(d).relative_to(ROOT / "runs"))
        err = None
        for size in (64, 61, 59):
            cfg["batch_size"] = size
            try:
                series = s.score_public_run(Path(d), forecaster=f)["series"]
            except Exception as e:  # recorded below, never turned into a zero score
                err = e
                continue
            rows += [
                dict(
                    run=rel,
                    id=x["id"],
                    speaker=x["speaker"],
                    tick=x["timestamp"],
                    p=x["p"],
                    error="",
                )
                for x in series
            ]
            break
        else:
            rows.append(
                dict(
                    run=rel,
                    id="",
                    speaker="",
                    tick="",
                    p="",
                    error=f"{type(err).__name__}: {err}"[:200],
                )
            )
    return rows


def main():
    dirs = sorted({str(p.parent.parent) for p in (ROOT / "runs").rglob("corpus/utterances.jsonl")})
    dirs = [d for d in dirs if not any(k in str(Path(d).relative_to(ROOT / "runs")) for k in SKIP)]
    with ProcessPoolExecutor(3) as ex:
        rows = [r for part in ex.map(score, [dirs[i::3] for i in range(3)]) for r in part]
    rows.sort(key=lambda r: r["run"])
    with (OUT / "craft_scores.csv").open("w", newline="") as fh:
        w = csv.DictWriter(
            fh, fieldnames=["run", "id", "speaker", "tick", "p", "error"], lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)
    print(len(dirs), "runs", len(rows), "rows", [r for r in rows if r["error"]])


if __name__ == "__main__":
    main()
