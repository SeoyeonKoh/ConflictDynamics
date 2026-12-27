# ruff: noqa: E501
"""Every returned document in completed baselines v11-v19: author, reviewer, rework, author's later view.

Also writes the author/reviewer pairs whose document was never returned, as the comparison rows.
"""

import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
D = Path(__file__).resolve().parents[1] / "data"


def main():
    rel = defaultdict(list)
    for x in csv.DictReader((D / "relation_changes.csv").open()):
        rel[x["run"]].append(
            (int(x["tick"]), x["source"], x["target"], float(x["delta"]), x["cause"])
        )
    out = []
    for r in csv.DictReader((D / "runs.csv").open()):
        if not (
            r["real_llm"] == "True"
            and r["run_type"] == "baseline"
            and r["status"] == "completed"
            and int(r["order"]) >= 11
            and r["version"] != "v8-intervention"
        ):
            continue
        p = ROOT / "runs" / r["run"]
        specs = {
            t["id"]: t
            for t in json.loads((p / "resolved_config.json").read_text())["environment"]["org"][
                "tasks"
            ]
        }
        ev = [json.loads(x) for x in (p / "events.jsonl").open()]
        end = json.loads((p / "summary.json").read_text())["tasks"]
        for t, spec in specs.items():
            if not t.startswith("X-"):
                continue
            author = end[t]["owner"]
            rets = [
                e
                for e in ev
                if e["kind"] == "task"
                and e["actor"] == t
                and e["payload"].get("change") == "revision"
            ]
            appr = [
                e["tick"]
                for e in ev
                if e["kind"] == "task"
                and e["actor"] == t
                and e["payload"].get("change") == "approved"
            ]
            rej = end[t].get("rejections") or []
            reviewer = (
                (rej[0].get("by") if rej and isinstance(rej[0], dict) else None)
                or end[t].get("approved_by")
                or spec.get("approver")
            )
            first = rets[0]["tick"] if rets else None
            work = [
                e
                for e in ev
                if first is not None
                and e["kind"] == "action"
                and e["tick"] > first
                and e["payload"].get("kind") == "accepted_activity"
                and e["payload"].get("activity") == "work"
                and e["payload"].get("task") == t
            ]
            ds = [(k, d, c) for k, a, b, d, c in rel[r["run"]] if a == author and b == reviewer]
            out.append(
                dict(
                    version=r["version"],
                    condition=r["condition"],
                    seed=r["seed"],
                    task=t,
                    author=author,
                    reviewer=reviewer,
                    returns=len(rets),
                    return_ticks=" ".join(str(e["tick"]) for e in rets),
                    approved_tick=min(appr, default=""),
                    rework_ticks=len(work),
                    author_rework_ticks=sum(e["actor"] == author for e in work),
                    author_to_reviewer_total=round(sum(d for _, d, _ in ds), 4),
                    after_by_rule=round(
                        sum(d for k, d, c in ds if k >= first and c != "appraisal"), 4
                    )
                    if rets
                    else "",
                    after_by_appraisal=round(
                        sum(d for k, d, c in ds if k >= first and c == "appraisal"), 4
                    )
                    if rets
                    else "",
                )
            )
    with (D / "document_returns.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    for x in out:
        if x["returns"]:
            print(*x.values())
    import statistics as st

    for lab, f in (
        ("no return", lambda x: not x["returns"]),
        ("returned, rework<4", lambda x: x["returns"] and x["rework_ticks"] < 4),
        ("returned, rework>=4", lambda x: x["returns"] and x["rework_ticks"] >= 4),
    ):
        v = [x["author_to_reviewer_total"] for x in out if f(x)]
        print(lab, len(v), round(st.median(v), 4), min(v), max(v))


if __name__ == "__main__":
    main()
