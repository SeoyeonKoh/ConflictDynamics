# ruff: noqa: E501
"""Descriptive tables used by the report. Reads only data/*.csv; prints Markdown-friendly text."""

import collections
import csv
import gzip
import itertools
import statistics as st
from pathlib import Path

D = Path(__file__).resolve().parents[1] / "data"


def load(n):
    p = D / n
    f = gzip.open(p, "rt") if n.endswith(".gz") else p.open()
    with f:
        return list(csv.DictReader(f))


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def rank(v):
    o = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def rho(a, b):
    p = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(p) < 5 or len({x for x, _ in p}) < 2 or len({y for _, y in p}) < 2:
        return None, len(p)
    x, y = rank([q[0] for q in p]), rank([q[1] for q in p])
    return st.correlation(x, y), len(p)


runs = load("runs.csv")
base = [
    r
    for r in runs
    if r["real_llm"] == "True"
    and r["run_type"] == "baseline"
    and r["status"] == "completed"
    and r["last_tick"] == "95"
]
main = [r for r in base if int(r["order"]) >= 7 and r["version"] != "v8-intervention"]


def show(title, rows, keys, metrics):
    print("\n##", title)
    g = collections.OrderedDict()
    for r in rows:
        g.setdefault(tuple(r[k] for k in keys), []).append(r)
    for k, rs in g.items():
        out = []
        for m in metrics:
            v = [num(r[m]) for r in rs if num(r[m]) is not None]
            out.append(f"{m}={st.mean(v):.3f}[{min(v):.3g},{max(v):.3g}]" if v else f"{m}=NA")
        print(*k, f"n={len(rs)}", "; ".join(out))


M = [
    "public_utterances",
    "stress_mean_end",
    "craft_max",
    "craft_mean",
    "document_returns",
    "revision_work_ticks",
    "engine_refused_actions",
    "work_share",
    "relation_delta_pos_sum",
    "relation_delta_neg_sum",
    "rel_planning_to_eng_end",
    "rel_eng_to_planning_end",
    "completion_pct_excl_prior",
    "total_tokens",
]


def shares(r):
    a = [num(r[k]) for k in ("appraisals_pos", "appraisals_zero", "appraisals_neg")]
    if None in a:
        return None, None
    return a[0] / sum(a), a[2] / sum(a)


if __name__ == "__main__":
    for r in runs:
        r["pos_share"], r["neg_share"] = shares(r)
    show("version means", base, ["version"], M + ["pos_share", "neg_share"])
    f = [r for r in base if r["version"] == "v15"]
    show("v15 by condition", f, ["condition"], M + ["pos_share", "neg_share"])
    print("\n## v15 factorial contrasts (seed-paired, descriptive)")
    for m in [
        "stress_mean_end",
        "craft_max",
        "public_utterances",
        "document_returns",
        "rel_eng_to_planning_end",
        "pos_share",
    ]:
        c = {(r["seed"], r["condition"]): num(r[m]) for r in f}
        S = ("1400", "1401", "1402")
        struct = [(c[s, "B"] + c[s, "D"] - c[s, "A"] - c[s, "C"]) / 2 for s in S]
        bias = [(c[s, "C"] + c[s, "D"] - c[s, "A"] - c[s, "B"]) / 2 for s in S]
        print(m, "structure", [round(x, 3) for x in struct], "bias", [round(x, 3) for x in bias])
    print("\n## Spearman, completed 96-tick v7-v19 baselines", len(main))
    vs = [
        "stress_mean_end",
        "craft_max",
        "public_utterances",
        "tasks_total",
        "document_returns",
        "pos_share",
        "neg_share",
        "rel_planning_to_eng_end",
        "rel_eng_to_planning_end",
        "engine_refused_actions",
    ]
    for a, b in itertools.combinations(vs, 2):
        r_, n = rho([num(r[a]) for r in main], [num(r[b]) for r in main])
        f_, k = rho([num(r[a]) for r in f], [num(r[b]) for r in f])
        if r_ is not None and (abs(r_) > 0.4 or (f_ is not None and abs(f_) > 0.6)):
            print(
                f"{a} ~ {b}: all {r_:.2f} (n={n}); within v15 {f_ if f_ is None else round(f_, 2)} (n={k})"
            )
    print("\n## CRAFT vs reviewed public conflict")
    g = [r for r in base if r["craft_max"]]
    print("runs scored", len(g), "over threshold", sum(num(r["craft_max"]) > 0.570617 for r in g))
    print(
        "main",
        len(main),
        sum(num(r["craft_max"]) > 0.570617 for r in main),
        collections.Counter(r["public_conflict_gate"] for r in main),
    )
    print(
        "utterances main",
        sum(num(r["public_utterances"]) for r in main),
        "over",
        sum(num(r["craft_over_threshold_n"]) for r in main),
    )
    a = load("appraisals.csv.gz")
    mi = {r["run"] for r in main}
    am = [x for x in a if x["run"] in mi]
    print(
        "\n## appraisals main",
        len(am),
        collections.Counter((num(x["valence"]) > 0) - (num(x["valence"]) < 0) for x in am),
    )
    prs = {("HDS-002", "HDS-005"), ("HDS-005", "HDS-002")}
    ld = [x for x in am if (x["observer"], x["about"]) in prs]
    print(
        "two leads",
        len(ld),
        collections.Counter((num(x["valence"]) > 0) - (num(x["valence"]) < 0) for x in ld),
    )
    print("strongest negatives")
    for x in sorted(am, key=lambda x: num(x["valence"]))[:14]:
        print(
            x["version"],
            x["condition"],
            x["seed"],
            x["tick"],
            x["observer"],
            "->",
            x["about"],
            x["valence"],
            x["reason"][:260],
        )
    ag = load("agents.csv")
    print("\n## agents (v7-v19 completed)")
    for p in sorted({x["agent"] for x in ag}):
        v = [x for x in ag if x["agent"] == p and x["run"] in mi]
        if v:
            print(
                p,
                "stress",
                round(st.mean(num(x["stress_end"]) for x in v), 3),
                "work",
                round(st.mean(num(x["work_ticks"]) for x in v), 1),
                "break",
                round(st.mean(num(x["break_ticks"]) for x in v), 1),
                "public",
                round(st.mean(num(x["public_utterances"]) for x in v), 1),
            )
    rf = load("refused_actions.csv")
    c = collections.Counter()
    for x in rf:
        if x["run"] in mi:
            c[x["reason"]] += int(x["n"])
    print("\n## refused", sum(c.values()), c.most_common(12))
    rc = [x for x in load("relation_changes.csv") if x["run"] in mi]
    print("nonzero relation changes", len(rc), "neg", sum(num(x["delta"]) < 0 for x in rc))
