"""Two-sided tests for the approval-delegation experiment (S/D/M, n=10 each).

Usage: .venv/bin/python runs/exp_auth_delegation_main_n10/analyze_two_sided.py
Writes metrics.csv, tests.csv and results.md next to this file.
"""
import json
import subprocess
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parent
CONDS = {"S": "r10_auth_single", "D": "r10_auth_scoped", "M": "r10_auth_cross"}
CORE = {f"T{i:02d}" for i in range(1, 16)}
CONST = {"T14", "T15"}  # always HDS-001 self-approval in every condition


def summary(run: Path) -> dict:
    out = subprocess.run([sys.executable, "-m", "conflict_sim.run_summary", str(run), "--format", "json"],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def metrics(run: Path) -> dict:
    s = summary(run)
    raw = json.load(open(run / "summary.json"))
    end = raw["ticks"] - 1
    tasks = [{"id": tid, "record": rec} for tid, rec in raw["tasks"].items()]
    t, i, st, r = s["tasks"], s["idle"], s["stress"], s["relations"]
    stress = {a["agent"]: a["stress"] for a in st["agents"]}

    waits, approvers, rejections, open_reviews = [], [], 0, 0
    core_done = 0
    t15_done = 0
    for task in tasks:
        rec = task.get("record") or {}
        rejections += len(rec.get("rejections") or [])
        if task["id"] in CORE and rec.get("done_tick") is not None:
            core_done += 1
        if task["id"] == "T15" and rec.get("done_tick") is not None:
            t15_done = 1
        rt = rec.get("review_tick")
        if rt is not None:
            if rec.get("done_tick") is not None:
                waits.append(rec["done_tick"] - rt)
            else:
                waits.append(end - rt)
                open_reviews += 1
        if rec.get("approved_by") and task["id"] not in CONST:
            approvers.append(rec["approved_by"])
    share = (approvers.count("HDS-001") / len(approvers)) if approvers else np.nan
    hhi = sum((approvers.count(a) / len(approvers)) ** 2 for a in set(approvers)) if approvers else np.nan

    may_not = 0
    for line in open(run / "events.jsonl"):
        e = json.loads(line)
        if e.get("kind") == "rejected" and "may not" in str((e.get("payload") or {}).get("reason", "")):
            may_not += 1

    usage = raw.get("token_usage", {})
    return {
        # H1
        "waiting_approval_ticks": i["counts"].get("waiting_approval", 0),
        "waiting_approval_share_of_idle": i["share_of_idle"].get("waiting_approval", 0),
        "no_workable_ticks": i["counts"].get("no_workable", 0),
        "idle_pct": i["idle_pct"],
        "review_wait_mean": float(np.mean(waits)) if waits else 0.0,
        "review_wait_total": float(np.sum(waits)),
        "open_reviews_at_end": open_reviews,
        "completion_pct": t["completion_pct"],
        "tasks_done": t["done"],
        "on_time": t["on_time"],
        "late": t["late"],
        "overdue_open": t["overdue_open"],
        "mean_progress_pct": t["mean_progress_pct"],
        "core_done_of_15": core_done,
        "t15_done": t15_done,
        # manipulation check
        "hds001_approval_share": share,
        "approver_hhi": hhi,
        "approvals_excl_T14_T15": len(approvers),
        "rejections": rejections,
        "may_not_approve_refusals": may_not,
        # H2
        "stress_mean": st["mean"],
        "stress_std": st["std"],
        "stress_range": st["max"] - st["min"],
        "stress_hds001": stress.get("HDS-001", np.nan),
        # H3
        "relation_mean": r["mean"],
        "negative_pairs": r["negative_pairs"],
        "conflict_pairs": r["conflict_pairs"],
        "mutual_negative_pairs": r["mutual_negative_pairs"],
        "grievances": r["grievances"],
        # cost
        "decide_calls": usage.get("decide", {}).get("calls", 0),
        "prompt_tokens": usage.get("decide", {}).get("prompt_tokens", 0) + usage.get("speak", {}).get("prompt_tokens", 0),
        "completion_tokens": usage.get("decide", {}).get("completion_tokens", 0) + usage.get("speak", {}).get("completion_tokens", 0),
    }


def hedges_g(a, b):
    na, nb = len(a), len(b)
    sp = np.sqrt(((na - 1) * np.var(a, ddof=1) + (nb - 1) * np.var(b, ddof=1)) / (na + nb - 2))
    if sp == 0:
        return np.nan
    return (np.mean(a) - np.mean(b)) / sp * (1 - 3 / (4 * (na + nb) - 9))


def cliffs_delta(a, b):
    gt = sum(x > y for x in a for y in b)
    lt = sum(x < y for x in a for y in b)
    return (gt - lt) / (len(a) * len(b))


def holm(ps):
    order = np.argsort(ps)
    m = len(ps)
    adj = np.empty(m)
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, min(1.0, (m - rank) * ps[idx]))
        adj[idx] = running
    return adj


def main():
    rows = []
    for cond, scen in CONDS.items():
        for run in sorted((ROOT / scen).glob("replicate-*"), key=lambda p: int(p.name.split("-")[1])):
            status = json.load(open(run / "manifest.json")).get("status")
            if status != "completed":
                print(f"skip {run} ({status})", file=sys.stderr)
                continue
            m = metrics(run)
            rows.append({"cond": cond, "run": f"{scen}/{run.name}", **m})
    keys = [k for k in rows[0] if k not in ("cond", "run")]

    with open(ROOT / "metrics.csv", "w") as f:
        f.write(",".join(["cond", "run", *keys]) + "\n")
        for row in rows:
            f.write(",".join(str(row[k]) for k in ["cond", "run", *keys]) + "\n")

    data = {c: {k: np.array([r[k] for r in rows if r["cond"] == c], dtype=float) for k in keys} for c in CONDS}
    tests = []
    for k in keys:
        groups = [data[c][k][~np.isnan(data[c][k])] for c in CONDS]
        const = all(np.ptp(g) == 0 for g in groups) and len({g[0] for g in groups}) == 1
        kw_p = np.nan if const else stats.kruskal(*groups).pvalue
        an_p = np.nan if const else stats.f_oneway(*groups).pvalue
        pair_rows = []
        for a, b in combinations(CONDS, 2):
            x, y = data[a][k], data[b][k]
            x, y = x[~np.isnan(x)], y[~np.isnan(y)]
            if np.ptp(np.concatenate([x, y])) == 0:
                welch_p = mw_p = 1.0
            else:
                welch_p = stats.ttest_ind(x, y, equal_var=False, alternative="two-sided").pvalue
                mw_p = stats.mannwhitneyu(x, y, alternative="two-sided").pvalue
            pair_rows.append({"metric": k, "pair": f"{a}-{b}", "mean_a": x.mean(), "mean_b": y.mean(),
                              "diff": x.mean() - y.mean(), "welch_p": welch_p, "mw_p": mw_p,
                              "hedges_g": hedges_g(x, y), "cliffs_delta": cliffs_delta(x, y),
                              "kruskal_p": kw_p, "anova_p": an_p})
        for col in ("welch_p", "mw_p"):
            adj = holm(np.array([p[col] for p in pair_rows]))
            for p, v in zip(pair_rows, adj):
                p[col + "_holm"] = v
        tests += pair_rows

    cols = ["metric", "pair", "mean_a", "mean_b", "diff", "welch_p", "welch_p_holm", "mw_p", "mw_p_holm",
            "hedges_g", "cliffs_delta", "kruskal_p", "anova_p"]
    with open(ROOT / "tests.csv", "w") as f:
        f.write(",".join(cols) + "\n")
        for t in tests:
            f.write(",".join(f"{t[c]:.6g}" if isinstance(t[c], float) else str(t[c]) for c in cols) + "\n")

    # markdown report
    def fmt(v, d=2):
        return "nan" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{d}f}"

    lines = ["# 결재 위임 실험 — 양측 검정 결과", "",
             f"n per condition: " + ", ".join(f"{c}={len(data[c][keys[0]])}" for c in CONDS), "",
             "## 조건별 기술통계 (mean ± sd [min, max])", "",
             "| metric | S (single) | D (scoped) | M (cross) | Kruskal p | ANOVA p |", "|---|---|---|---|---|---|"]
    for k in keys:
        cells = []
        for c in CONDS:
            v = data[c][k][~np.isnan(data[c][k])]
            cells.append(f"{fmt(v.mean())} ± {fmt(v.std(ddof=1))} [{fmt(v.min())}, {fmt(v.max())}]")
        t0 = next(t for t in tests if t["metric"] == k)
        lines.append(f"| {k} | " + " | ".join(cells) + f" | {fmt(t0['kruskal_p'], 4)} | {fmt(t0['anova_p'], 4)} |")
    lines += ["", "## 쌍별 양측 검정 (Welch t, Mann-Whitney U; Holm 보정은 지표별 3쌍)", "",
              "| metric | pair | diff (a−b) | Welch p | Welch p (Holm) | MWU p | MWU p (Holm) | Hedges g | Cliff δ |",
              "|---|---|---|---|---|---|---|---|---|"]
    for t in tests:
        mark = " **" if t["welch_p_holm"] < 0.05 or t["mw_p_holm"] < 0.05 else ""
        lines.append(f"| {t['metric']} | {t['pair']} | {fmt(t['diff'])} | {fmt(t['welch_p'], 4)} | "
                     f"{fmt(t['welch_p_holm'], 4)} | {fmt(t['mw_p'], 4)} | {fmt(t['mw_p_holm'], 4)} | "
                     f"{fmt(t['hedges_g'])} | {fmt(t['cliffs_delta'])}{mark} |")
    (ROOT / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
