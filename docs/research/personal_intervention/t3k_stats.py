#!/usr/bin/env python3
"""원인 분리 실험(T3-유지) 분석. 같은 회차끼리 짝지은 정확 부호 순열검정(양측).

python3 t3k_stats.py <T3K 묶음 폴더>  ->  t3k_statistics.json   (계획: analysis_plan_t3k.json)
"""

import itertools
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2] / "runs/v26-confirm"
SOYEON, TAEWOO, JIHO, BOSS = "HDS-002", "HDS-005", "HDS-006", "HDS-001"


def paired(d):
    """부호를 모두 뒤집어 본 정확 검정. 최소 p는 2 / 2^n."""
    top = abs(sum(d)) - 1e-12
    flips = list(itertools.product((1, -1), repeat=len(d)))
    return sum(abs(sum(s * x for s, x in zip(f, d))) >= top for f in flips) / len(flips)


def relation(folder, lead):
    rows = {r["tick_exclusive"]: r for r in map(json.loads, (folder / "state_window.jsonl").open())}
    at = lambda t: rows[t]["agents"][lead]["relations"][BOSS]["relation"]
    return at(70) - at(68)


def item(folder, key):
    after = json.loads((folder / "v26.json").read_text())["probes"]["72"]
    before = json.loads((folder / "PROBE_PRE.json").read_text())
    return sum(after[p][key] - before[p][key] for p in (SOYEON, TAEWOO, JIHO)) / 3


def main(batch):
    done = {
        k: v
        for k, v in json.loads((batch / "STATUS.json").read_text())["runs"].items()
        if v["state"] == "completed"
    }
    reps = sorted(int(k.split("-r")[1]) for k in done if k.startswith("T3K-"))

    def values(arm, f):
        root = batch if arm == "T3K" else BASE
        folder = lambda r: (
            root / "runs" / (done[f"T3K-r{r}"]["folder"] if arm == "T3K" else f"{arm}-r{r}")
        )
        return [f(folder(r)) for r in reps]

    tests = [
        ("주 분석", "정태우의 관리자 관계", "T1", lambda f: relation(f, TAEWOO)),
        ("보조", "정태우의 관리자 관계", "T3", lambda f: relation(f, TAEWOO)),
        ("보조", "박소연의 관리자 관계", "T1", lambda f: relation(f, SOYEON)),
        ("보조", "박소연의 관리자 관계", "T3", lambda f: relation(f, SOYEON)),
        ("보조", "'내 부담이 공정하다' 72틱", "T1", lambda f: item(f, "burden_fair")),
        ("보조", "'또 맡기겠다' 72틱", "T1", lambda f: item(f, "trust_manager")),
    ]
    out = []
    for role, label, arm, f in tests:
        a, b = values(arm, f), values("T3K", f)
        d = [y - x for x, y in zip(a, b)]
        out.append(
            dict(
                role=role,
                label=label,
                contrast=f"T3K-{arm}",
                other=a,
                T3K=b,
                mean_other=sum(a) / len(a),
                mean_T3K=sum(b) / len(b),
                diff=sum(d) / len(d),
                p=paired(d),
            )
        )
    second = sorted((x for x in out if x["role"] == "보조"), key=lambda x: x["p"])
    top = 0
    for i, x in enumerate(second):
        top = max(top, min(1, x["p"] * (len(second) - i)))
        x["p_holm"] = top
    (HERE / "t3k_statistics.json").write_text(
        json.dumps(dict(reps=reps, tests=out), ensure_ascii=False, indent=1)
    )
    for x in out:
        print(
            x["role"],
            x["label"],
            x["contrast"],
            [round(v, 4) for v in x["other"]],
            [round(v, 4) for v in x["T3K"]],
            f"차이 {x['diff']:+.4f} p={x['p']:.3f}",
            f"Holm={x['p_holm']:.3f}" if "p_holm" in x else "",
        )


if __name__ == "__main__":
    assert paired([1] * 6) == 2 / 64 and paired([1, -1]) == 1
    main(Path(sys.argv[1]))
