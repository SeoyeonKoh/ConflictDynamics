# ruff: noqa: E501
"""Flatten resolved_config.json of each version's first real run; keep the scalar settings that changed."""

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
D = Path(__file__).resolve().parents[1] / "data"
DROP = ("seed", "replicates", "description", "purpose", "path", "dir", "sha", "output", "root")


def flat(x, p=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from flat(v, f"{p}.{k}" if p else str(k))
    elif isinstance(x, list):
        yield p + "[n]", len(x)
    else:
        yield p, x


def main():
    runs = list(csv.DictReader((D / "runs.csv").open()))
    cols, seen = {}, set()
    for r in runs:
        if r["real_llm"] != "True" or r["run_type"] not in ("baseline", "code_comparison_branch"):
            continue
        f = ROOT / "runs" / r["run"] / "resolved_config.json"
        name = "refund-trial" if r["version"] == "v8-intervention" else r["version"]
        name += (
            ("-" + r["condition"])
            if r["condition"] in ("A", "B", "C", "D", "control", "modified")
            else ""
        )
        if name in seen or not f.exists():
            continue
        seen.add(name)
        cols[name] = {
            k: v
            for k, v in flat(json.loads(f.read_text()))
            if not any(d in k.rsplit(".", 1)[-1].lower() for d in DROP)
            and not (isinstance(v, str) and len(v) > 80)
        }
        cols[name] = {k: float(v) if type(v) in (int, float) else v for k, v in cols[name].items()}
    names = list(cols)
    keys = sorted({k for c in cols.values() for k in c})
    changed = [k for k in keys if len({json.dumps(cols[n].get(k)) for n in names}) > 1]
    for fn, ks in (("parameters_changed.csv", changed), ("parameters_all.csv", keys)):
        with (D / fn).open("w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["parameter", *names])
            w.writerows(
                [k, *("" if cols[n].get(k) is None else cols[n][k] for n in names)] for k in ks
            )
    print(len(names), "configs", len(keys), "parameters", len(changed), "changed")


if __name__ == "__main__":
    main()
