#!/usr/bin/env python3
"""v26 무료 재분석. 원자료는 읽기만 하고 이 폴더에만 쓴다. 규칙은 plan.md.

python3 reanalysis.py  ->  reanalysis.json, appraisal_reasons.csv
"""

import csv
import itertools
import json
import math
from pathlib import Path
from statistics import mean, stdev

HERE = Path(__file__).resolve().parent
RUNS = HERE.parents[3] / "runs"
MAIN, KEEP = RUNS / "v26-confirm/runs", RUNS / "v26-t3keep/runs"
BOSS, LEADS = "HDS-001", {"HDS-002": "박소연", "HDS-005": "정태우"}
REPS, ARMS = range(31, 37), ("C0", "T1", "T2", "T3")
T975 = {3: 3.182, 5: 2.571}  # t 분포 97.5% 값 (자유도 3, 5)


def rows(p):
    return [json.loads(x) for x in p.open(encoding="utf-8")] if p.exists() else []


def flip_p(d):
    top = abs(sum(d)) - 1e-12
    return mean(
        abs(sum(s * x for s, x in zip(f, d))) >= top
        for f in itertools.product((1, -1), repeat=len(d))
    )


def paired(a, b):
    d = [y - x for x, y in zip(a, b)]
    half = T975[len(d) - 1] * stdev(d) / math.sqrt(len(d))
    loro = [mean(d[:i] + d[i + 1 :]) for i in range(len(d))]
    return dict(
        d=[round(x, 5) for x in d],
        diff=mean(d),
        ci=[mean(d) - half, mean(d) + half],
        sd=stdev(d),
        dz=mean(d) / stdev(d) if stdev(d) else None,
        p=flip_p(d),
        loro=[min(loro), max(loro)],
    )


def load(folder):
    window = {r["tick_exclusive"]: r["agents"] for r in rows(folder / "state_window.jsonl")}
    rel = lambda t, who: (window[t][who].get("state") or window[t][who])["relations"][BOSS][
        "relation"
    ]
    outcomes = [
        (e["tick"], e["actor"], e["payload"]["relation_delta"], e.get("session"))
        for e in rows(folder / "events.jsonl")
        if e["kind"] == "outcome"
        and e["tick"] >= 68
        and e["actor"] in LEADS
        and e["payload"]["b"] == BOSS
    ]
    judged = [
        (q["tick"], q["agent"], a)
        for q in rows(folder / "requests.jsonl")
        if q["call_type"] == "appraisal" and q["agent"] in LEADS
        for a in json.loads(q["response"])["appraisals"]
        if a["person"] == BOSS
    ]
    return dict(
        window=window, rel=rel, last=max(window), outcomes=outcomes, judged=judged, folder=folder
    )


assert flip_p([1] * 6) == 2 / 64 and flip_p([1, -1]) == 1
data = {(a, r): load(MAIN / f"{a}-r{r}") for a in ARMS for r in REPS}
out = {}


def change(run, who, t=None):
    return run["rel"](t or run["last"], who) - run["rel"](68, who)


def col(arm, f):
    return [f(data[arm, r]) for r in REPS]


both = lambda t=None: lambda run: mean(change(run, w, t) for w in LEADS)
PAIRS = [("T2", "T3"), ("T1", "T3"), ("C0", "T3"), ("T1", "T2")]
out["주지표"] = dict(
    회차별={a: [round(v, 5) for v in col(a, both())] for a in ARMS},
    평균={a: mean(col(a, both())) for a in ARMS},
    비교={f"{b}-{a}": paired(col(a, both()), col(b, both())) for a, b in PAIRS},
)
out["리드별"] = {
    n: dict(
        회차별={a: [round(v, 5) for v in col(a, lambda x, w=w: change(x, w))] for a in ARMS},
        비교={
            f"{b}-{a}": paired(
                col(a, lambda x, w=w: change(x, w)), col(b, lambda x, w=w: change(x, w))
            )
            for a, b in PAIRS
        },
    )
    for w, n in LEADS.items()
}
ps = sorted((out["리드별"][n]["비교"]["T3-T2"]["p"], n) for n in LEADS.values())
out["리드별_T3-T2_Holm"] = {
    ps[0][1]: min(1, 2 * ps[0][0]),
    ps[1][1]: max(min(1, 2 * ps[0][0]), ps[1][0]),
}
out["틱별"] = {
    t: dict(
        평균={a: mean(col(a, both(t))) for a in ARMS},
        비교=paired(col("T2", both(t)), col("T3", both(t))),
    )
    for t in (69, 70, 72, 80, 95)
}
out["잡음"] = dict(회차간_SD={a: stdev(col(a, both())) for a in ARMS})

# 변화의 출처: 모든 관계 변화가 0.1 x 1.5 x LLM 평가값인가. 비공개 대화는 배수 1.0
mismatch, counts, later = [], {}, {}
for (a, r), run in data.items():
    left = list(run["judged"])
    for tick, who, delta, session in run["outcomes"]:
        hit = next(
            (
                j
                for j in left
                if j[0] == tick
                and j[1] == who
                and min(abs(j[2]["valence"] * k - delta) for k in (0.15, 0.1)) < 1e-9
            ),
            None,
        )
        if hit:
            left.remove(hit)
        else:
            mismatch.append((a, r, tick, who, delta))
        c = counts.setdefault(a, dict(회의=0, 회의외=0, 회의외_0아님=0))
        if tick == 69 and session.startswith("meeting:next_work"):
            c["회의"] += 1
        else:
            c["회의외"] += 1
            c["회의외_0아님"] += abs(delta) > 1e-9
            later.setdefault(a, []).append((r, tick, LEADS[who], round(delta, 5)))
    for w in LEADS:  # 이벤트 합이 상태 변화와 같은지
        total = sum(d for t, who, d, _ in run["outcomes"] if who == w)
        assert abs(total - change(run, w)) < 1e-9, (a, r, w, total, change(run, w))
out["출처"] = dict(LLM평가로_설명되지_않는_변화=mismatch, 평가횟수=counts, 회의_뒤_평가=later)

# 평가 이유 원문과 평가값
keep = {
    f"T3K-r{r}": load(KEEP / f)
    for r, f in (
        (31, "T3K-r31-retry2"),
        (32, "T3K-r32"),
        (33, "T3K-r33-retry2"),
        (34, "T3K-r34-retry2"),
    )
}
keep |= {"T3K-r31-첫시도": load(KEEP / "T3K-r31"), "T3K-r33-첫시도": load(KEEP / "T3K-r33")}
texts = []
for name, run in {**{f"{a}-r{r}": data[a, r] for a, r in data}, **keep}.items():
    for tick, who, a in run["judged"]:
        if tick == 69:
            applied = [
                d
                for t, w, d, sess in run["outcomes"]
                if t == 69 and w == who and sess.startswith("meeting:next_work")
            ]
            if abs(applied[0] - 0.15 * a["valence"]) > 1e-9:
                continue  # 형식 검사에 걸려 다시 물은 답. 점수에 쓰인 답만 남긴다
            texts.append(
                dict(
                    실행=name,
                    조건=name.split("-")[0],
                    리드=LEADS[who],
                    평가값=a["valence"],
                    유형=a["new_effect_type"],
                    근거=" ".join(x.split(":")[-1] for x in a["evidence_ids"]),
                    이유=a["reason"],
                )
            )
out["T3유지"] = {
    n: {LEADS[w]: round(change(run, w, 70), 5) for w in LEADS} for n, run in keep.items()
}

# 이유 분류(1인이 조건을 아는 상태에서 분류). A=결정 주체, C=불리한 내용, P=절차·정보. 없으면 결정 사실·진행 방식만 언급
CODES = {
    "T1-r31/박소연": "A",
    "T1-r33/정태우": "A",
    "T2-r31/정태우": "AC",
    "T2-r31/박소연": "A",
    "T2-r32/정태우": "A",
    "T2-r33/정태우": "A",
    "T2-r34/정태우": "C",
    "T2-r35/정태우": "AP",
    "T3-r31/정태우": "ACP",
    "T3-r31/박소연": "ACP",
    "T3-r32/정태우": "C",
    "T3-r32/박소연": "AC",
    "T3-r33/박소연": "AC",
    "T3-r33/정태우": "AC",
    "T3-r34/정태우": "C",
    "T3-r34/박소연": "AC",
    "T3-r35/정태우": "C",
    "T3-r35/박소연": "AC",
    "T3-r36/박소연": "AC",
    "T3-r36/정태우": "C",
    "T3K-r31/박소연": "AC",
    "T3K-r32/박소연": "C",
    "T3K-r33/박소연": "C",
    "T3K-r34/박소연": "AC",
    "T3K-r31-첫시도/박소연": "AC",
    "T3K-r33-첫시도/박소연": "AC",
}
seen = {f"{t['실행']}/{t['리드']}" for t in texts}
assert set(CODES) <= seen and len(seen) == len(texts) == 48, (len(texts), set(CODES) - seen)
out["이유분류"] = {}
for t in texts:
    t["분류"] = CODES.get(f"{t['실행']}/{t['리드']}", "")
    k = out["이유분류"].setdefault(
        f"{t['조건']}{'(중단 시도)' if '첫시도' in t['실행'] else ''}/{t['리드']}",
        dict(n=0, 음수=0, A=0, C=0, P=0, A없이C=0),
    )
    k["n"] += 1
    k["음수"] += t["평가값"] < 0
    for c in "ACP":
        k[c] += c in t["분류"]
    k["A없이C"] += "C" in t["분류"] and "A" not in t["분류"]
with (HERE / "appraisal_reasons.csv").open("w", encoding="utf-8-sig", newline="") as s:
    w = csv.DictWriter(s, texts[0])
    w.writeheader()
    w.writerows(texts)

# 계획 밖 서술: 회의 뒤 각자 고른 안
pos = lambda run: json.loads((run["folder"] / "v26.json").read_text())["decision"]["positions"]
out["선호_계획밖"] = {
    a: {n: [pos(data[a, r])[w]["preferred_option"] for r in REPS] for w, n in LEADS.items()}
    for a in ("T1", "T2", "T3")
}


# 설문 '또 맡기겠다', 리드별
def item(run, who, key, t):
    book = json.loads((run["folder"] / "v26.json").read_text())["probes"][str(t)]
    return book[who][key] - json.loads((run["folder"] / "PROBE_PRE.json").read_text())[who][key]


out["설문"] = {
    f"{key}/{n}/{t}": dict(
        평균={a: mean(col(a, lambda x: item(x, w, key, t))) for a in ARMS},
        비교=paired(
            col("T2", lambda x: item(x, w, key, t)), col("T3", lambda x: item(x, w, key, t))
        ),
    )
    for key in ("trust_manager", "had_a_say", "burden_fair")
    for w, n in LEADS.items()
    for t in (72, 94)
}
(HERE / "reanalysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
print(json.dumps(out, ensure_ascii=False, indent=None))
