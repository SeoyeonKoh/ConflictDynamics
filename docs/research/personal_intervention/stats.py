#!/usr/bin/env python3
"""확증 실행의 통계 분석. 계획은 analysis_plan.json에 먼저 고정하고, 결과를 본 뒤 바꾸지 않는다.

python3 stats.py <analysis_plan.json>  ->  statistics.json
단위는 실행 1회다. 한 실행 안의 여러 틱이나 발언을 따로 세지 않는다.
"""

import csv
import json
import sys
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent


def holm(ps):
    order, out, top = np.argsort(ps), np.empty(len(ps)), 0
    for rank, i in enumerate(order):
        top = max(top, min(1, (len(ps) - rank) * ps[i]))
        out[i] = top
    return out.tolist()


def compare(a, b, seed=20261228):
    """b - a. 순열검정(양측), Welch t, Hedges g, 평균 차이의 95% 신뢰구간."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    diff = b.mean() - a.mean()
    if np.ptp(np.r_[a, b]) == 0:
        return dict(diff=0.0, ci=[0.0, 0.0], g=0.0, p_perm=1.0, p_welch=1.0, n=[len(a), len(b)])
    perm = stats.permutation_test(
        (b, a),
        lambda x, y, axis: x.mean(axis) - y.mean(axis),
        n_resamples=20000,
        vectorized=True,
        rng=np.random.default_rng(seed),
    )
    va, vb = a.var(ddof=1), b.var(ddof=1)
    sd = np.sqrt(((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2))
    if va + vb == 0:
        return dict(
            diff=diff,
            ci=[diff, diff],
            g=None,
            p_perm=float(perm.pvalue),
            p_welch=None,
            n=[len(a), len(b)],
        )
    t = stats.ttest_ind(b, a, equal_var=False)
    ci = t.confidence_interval()
    g = diff / sd * (1 - 3 / (4 * (len(a) + len(b)) - 9))
    return dict(
        diff=diff,
        ci=[ci.low, ci.high],
        g=g,
        p_perm=float(perm.pvalue),
        p_welch=float(t.pvalue),
        n=[len(a), len(b)],
    )


def value(row, spec):
    xs = [float(row[k]) for k in spec["columns"] if row.get(k) not in (None, "")]
    return sum(xs) / len(xs) if xs else None


def main(plan_path):
    plan = json.loads(Path(plan_path).read_text())
    rows = [
        r
        for r in csv.DictReader((HERE / "metrics.csv").open(encoding="utf-8-sig"))
        if r["version"] == plan["version"] and r["state"] == "완료"
    ]
    out = dict(
        plan=plan,
        n={a: sum(r["arm"] == a for r in rows) for a in ("C0", "T1", "T2", "T3")},
        outcomes={},
    )
    for name, spec in plan["outcomes"].items():
        data = {
            a: [v for r in rows if r["arm"] == a and (v := value(r, spec)) is not None]
            for a in ("C0", "T1", "T2", "T3")
        }
        res = dict(
            role=spec["role"],
            label=spec["label"],
            n={a: len(v) for a, v in data.items()},
            mean={a: float(np.mean(v)) if v else None for a, v in data.items()},
            sd={a: float(np.std(v, ddof=1)) if len(v) > 1 else None for a, v in data.items()},
            values=data,
            contrasts={},
        )
        for a, b in spec["contrasts"]:
            if min(len(data[a]), len(data[b])) >= 2:
                res["contrasts"][f"{b}-{a}"] = compare(data[a], data[b])
        out["outcomes"][name] = res
    for role in ("primary", "secondary"):  # 주 분석과 보조 분석을 각각 한 묶음으로 보정
        cells = [
            c
            for r in out["outcomes"].values()
            if r["role"] == role
            for c in r["contrasts"].values()
        ]
        for c, p in zip(cells, holm([c["p_perm"] for c in cells]) if cells else []):
            c["p_holm"] = p
    (HERE / "statistics.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    for name, r in out["outcomes"].items():
        print(
            f"[{r['role']}] {r['label']}: "
            + ", ".join(f"{a} {m:.3f}" for a, m in r["mean"].items() if m is not None)
        )
        for k, c in r["contrasts"].items():
            print(
                f"   {k}: {c['diff']:+.3f} [{c['ci'][0]:+.3f}, {c['ci'][1]:+.3f}] p={c['p_perm']:.4f} Holm={c['p_holm']:.4f}"
            )


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        rng = np.random.default_rng(1)
        assert np.allclose(holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
        null = [
            compare(rng.normal(size=10), rng.normal(size=10))["p_perm"] < 0.05 for _ in range(150)
        ]
        hit = [
            compare(rng.normal(size=10), rng.normal(1.5, size=10))["p_perm"] < 0.05
            for _ in range(60)
        ]
        print("오탐률", np.mean(null), "검출률(d=1.5, n=10)", np.mean(hit))
        assert np.mean(null) < 0.11 and np.mean(hit) > 0.75
    else:
        main(sys.argv[1])
