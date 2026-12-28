"""구조적 개입 실험의 보강 분석 (반려율, 승인 대기, 완료율).

사용: python reanalysis.py <runs/exp_auth_delegation_main_n10> <출력 json>"""

import collections as C
import json
import sys
from pathlib import Path

import numpy as np
from scipy import stats

root = Path(sys.argv[1])
rng = np.random.default_rng(0)
CONDS = {"S": "r10_auth_single", "D": "r10_auth_scoped", "M": "r10_auth_cross"}
SELF = {"T14", "T15"}
rows, sub, checks = [], [], C.Counter()
for c, d in CONDS.items():
    for n in range(1, 11):
        p = root / d / f"replicate-{n}"
        raw = json.load(open(p / "summary.json"))
        T = raw["tasks"]
        end = raw["ticks"] - 1
        ev = [json.loads(l) for l in open(p / "events.jsonl")]
        op = {}
        rnd = C.Counter()
        out = []
        for e in ev:
            if e["kind"] != "task":
                continue
            t, ch = e["actor"], e["payload"].get("change")
            if ch == "review":
                op[t] = e["tick"]
                rnd[t] += 1
            elif ch in ("approved", "revision") and t in op:
                k = rnd[t]
                rj = T[t]["rejections"]
                by = T[t]["approved_by"] if ch == "approved" else rj[k - 1]["by"]
                out.append(dict(c=c, n=n, t=t, round=k, res=ch, wait=e["tick"] - op.pop(t), by=by))
            elif ch in ("approved", "revision"):
                checks["decision_without_review"] += 1
        for t, k in op.items():
            out.append(dict(c=c, n=n, t=t, round=rnd[t], res="open", wait=end - k, by=None))
        o = [x for x in out if x["t"] not in SELF]
        sub += o
        rej = sum(x["res"] == "revision" for x in o)
        app = sum(x["res"] == "approved" for x in o)
        checks["rej_mismatch"] += rej != sum(
            len(v["rejections"]) for k, v in T.items() if k not in SELF
        )
        f = [x for x in o if x["round"] == 1 and x["res"] != "open"]
        g = [e["payload"] for e in ev if e["kind"] == "outcome"]
        gr = [x for x in g if x.get("grievance")]
        allrej = sum(len(v["rejections"]) for v in T.values())
        checks["grievance_ne_rejection"] += len(gr) != allrej
        done = lambda ks: sum(T[k]["done_tick"] is not None for k in ks)
        core = [k for k in T if k.startswith("T")]
        proj = [k for k in T if not k.startswith("T")]
        rows.append(
            dict(
                c=c,
                n=n,
                submissions=len(o),
                decided=rej + app,
                rejections=rej,
                approvals=app,
                reject_rate=rej / (rej + app),
                reject_per_submission=rej / len(o),
                first_reject_rate=sum(x["res"] == "revision" for x in f) / len(f),
                wait_per_submission=np.mean([x["wait"] for x in o]),
                wait_decided=np.mean([x["wait"] for x in o if x["res"] != "open"]),
                wait_total=sum(x["wait"] for x in o),
                open_end=sum(x["res"] == "open" for x in o),
                core_done=done(core),
                project_done=done(proj),
                grievance_delta=sum(x["relation_delta"] for x in gr),
                other_delta=sum(x["relation_delta"] for x in g if not x.get("grievance")),
            )
        )
# 기존 지표를 합친다
import csv

old = {
    (r["cond"], int(r["run"].split("-")[-1])): r for r in csv.DictReader(open(root / "metrics.csv"))
}
for r in rows:
    for k in (
        "waiting_approval_ticks",
        "no_workable_ticks",
        "idle_pct",
        "review_wait_mean",
        "completion_pct",
        "on_time",
        "conflict_pairs",
        "relation_mean",
    ):
        r[k] = float(old[r["c"], r["n"]][k])
    checks["reject_vs_metrics"] += r["rejections"] != float(old[r["c"], r["n"]]["rejections"])
    r["total_idle_ticks"] = r["idle_pct"] / 100 * 280  # 10명 × 근무 28틱
keys = [k for k in rows[0] if k not in "cn"]
A = {c: {k: np.array([r[k] for r in rows if r["c"] == c], float) for k in keys} for c in CONDS}


def perm(x, y):
    z = np.concatenate([x, y])
    d = abs(x.mean() - y.mean())
    idx = rng.permuted(np.tile(np.arange(20), (100000, 1)), axis=1)[:, :10]
    s = z[idx].sum(1)
    return ((abs(s / 10 - (z.sum() - s) / 10) >= d - 1e-12).sum() + 1) / 100001


res = {"checks": dict(checks), "desc": {}, "tests": {}}
for k in keys:
    res["desc"][k] = {
        c: [round(float(A[c][k].mean()), 4), round(float(A[c][k].std(ddof=1)), 4)] for c in CONDS
    }
    for a, b in ("SD", "SM", "DM"):
        x, y = A[a][k], A[b][k]
        bs = rng.choice(y, (20000, 10)).mean(1) - rng.choice(x, (20000, 10)).mean(1)
        loo = [np.delete(y, i).mean() - x.mean() for i in range(10)] + [
            y.mean() - np.delete(x, i).mean() for i in range(10)
        ]
        res["tests"][f"{k} {b}-{a}"] = dict(
            diff=round(y.mean() - x.mean(), 4),
            ci=[round(v, 4) for v in np.percentile(bs, [2.5, 97.5])],
            perm_p=round(perm(x, y), 5),
            welch_p=round(float(stats.ttest_ind(x, y, equal_var=False).pvalue), 5),
            loo=[round(min(loo), 4), round(max(loo), 4)],
        )
prim = ["waiting_approval_ticks", "wait_per_submission", "completion_pct", "on_time"]
for pr in ("D-S", "M-S"):
    ps = sorted((res["tests"][f"{k} {pr}"]["perm_p"], k) for k in prim)
    run = 0
    h = {}
    for i, (p, k) in enumerate(ps):
        run = max(run, min(1, (4 - i) * p))
        h[k] = round(run, 5)
    res[f"holm4 {pr}"] = h
# 같은 업무끼리
dec = [x for x in sub if x["res"] != "open"]


def tab(key, xs):
    t = C.defaultdict(lambda: [0, 0])
    for x in xs:
        t[key(x)][x["res"] == "revision"] += 1
    return {
        str(k): dict(rej=v[1], decided=sum(v), rate=round(v[1] / sum(v), 3))
        for k, v in sorted(t.items(), key=str)
    }


res["pooled"] = tab(lambda x: x["c"], dec)
res["pooled_round"] = tab(lambda x: (x["c"], x["round"]), dec)
res["by_reviewer"] = tab(lambda x: (x["c"], x["by"]), dec)
res["core_vs_project"] = tab(lambda x: (x["c"], x["t"][0]), dec)
mgr = [x for x in dec if x["by"] == "HDS-001"]
res["same_reviewer_same_task_first S,D"] = {
    t: [
        [
            sum(
                x["res"] == "revision"
                for x in mgr
                if x["c"] == c and x["t"] == t and x["round"] == 1
            ),
            sum(x["c"] == c and x["t"] == t and x["round"] == 1 for x in mgr),
        ]
        for c in "SD"
    ]
    for t in sorted({x["t"] for x in mgr})
}
res["by_task"] = tab(lambda x: (x["t"], x["c"]), dec)
for b in "DM":  # 업무별 층화: S와 b 모두에서 첫 검토가 3번 이상 처리된 업무
    ds, used = [], []
    for t in sorted({x["t"] for x in dec}):
        r = {
            c: [
                x["res"] == "revision"
                for x in dec
                if x["t"] == t and x["c"] == c and x["round"] == 1
            ]
            for c in "S" + b
        }
        if min(map(len, r.values())) >= 3:
            ds.append((np.mean(r[b]) - np.mean(r["S"]), min(map(len, r.values()))))
            used.append(t)

    def stat(lab):  # 실행 단위로 조건표를 섞는 층화 순열검정, 같은 업무와 같은 가중치
        v = 0
        for t, w in zip(used, [w for _, w in ds]):
            g = {c: [q for (cc, n), q in cell[t] if lab[cc, n] == c] for c in "S" + b}
            if not g["S"] or not g[b]:
                return None
            v += w * (np.mean(g[b]) - np.mean(g["S"]))
        return v / sum(w for _, w in ds)

    cell = {
        t: [
            ((x["c"], x["n"]), x["res"] == "revision")
            for x in dec
            if x["t"] == t and x["round"] == 1 and x["c"] in "S" + b
        ]
        for t in used
    }
    ids = [(c, n) for c in "S" + b for n in range(1, 11)]
    obs = stat({i: i[0] for i in ids})
    ps = []
    for _ in range(10000):
        o = rng.permutation(20)
        v = stat({ids[j]: ("S" if i < 10 else b) for i, j in enumerate(o)})
        if v is not None:
            ps.append(abs(v) >= abs(obs) - 1e-12)
    res[f"matched_perm_p {b}-S"] = [round((sum(ps) + 1) / (len(ps) + 1), 4), len(ps)]
    res[f"matched_first_round {b}-S"] = dict(
        tasks=used,
        mean_diff=round(float(np.average([d for d, _ in ds], weights=[w for _, w in ds])), 4),
        up=sum(d > 0 for d, _ in ds),
        down=sum(d < 0 for d, _ in ds),
    )
Path(sys.argv[2]).write_text(
    json.dumps(dict(result=res, runs=rows), ensure_ascii=False, indent=1, default=float)
)
for k, v in res.items():
    if k in ("desc", "tests"):
        [print(a, b) for a, b in v.items()]
    else:
        print(k, json.dumps(v, ensure_ascii=False, default=float))
