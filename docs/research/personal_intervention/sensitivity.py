#!/usr/bin/env python3
"""민감도 분석: 같은 회차끼리 짝지은 정확 부호 뒤집기 순열검정(양측). 결과를 본 뒤 추가한 검정이다.

python3 sensitivity.py  ->  화면에 p와 Holm 보정 p를 출력하고, sensitivity.json의 값과 같은지 확인한다.
회차마다 네 조건이 같은 상태에서 갈라지므로 회차 안에서만 조건을 바꾼다. 6회차에서 가능한 최소 p는 2/64 = .031이다.
sensitivity.json을 처음 만든 스크립트가 아니라, 저장된 값을 다시 계산하려고 나중에 새로 쓴 코드다.
"""

import csv
import itertools
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def flip_p(d):
    top = abs(sum(d)) - 1e-9
    flips = list(itertools.product((1, -1), repeat=len(d)))
    return sum(abs(sum(s * x for s, x in zip(f, d))) >= top for f in flips) / len(flips)


def holm(ps):
    out, top = [0.0] * len(ps), 0.0
    for rank, i in enumerate(sorted(range(len(ps)), key=ps.__getitem__)):
        top = max(top, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = top
    return out


def main():
    plan = json.loads((HERE / "analysis_plan.json").read_text(encoding="utf-8"))
    saved = json.loads((HERE / "sensitivity.json").read_text(encoding="utf-8"))["tests"]
    with (HERE / "metrics.csv").open(encoding="utf-8-sig") as f:
        rows = {
            (r["arm"], r["unit"]): r
            for r in csv.DictReader(f)
            if r["version"] == plan["version"] and r["state"] == "완료"
        }
    units = sorted({unit for _, unit in rows})
    for role in ("primary", "secondary"):  # 주 분석과 보조 분석을 각각 한 묶음으로 보정
        names, ps = [], []
        for key, spec in plan["outcomes"].items():
            if spec["role"] != role:
                continue
            value = lambda arm, unit: (
                sum(float(rows[arm, unit][c]) for c in spec["columns"]) / len(spec["columns"])
            )
            for a, b in spec["contrasts"]:
                d = [value(b, u) - value(a, u) for u in units]
                names.append(f"{key}:{b}-{a}")
                ps.append(flip_p(d))
                print(
                    f"[{role}] {names[-1]}: 차이 {sum(d) / len(d):+.4f}, n={len(d)}, p={ps[-1]:.5f}"
                )
        for name, p, adjusted in zip(names, ps, holm(ps)):
            same = abs(p - saved[name]["p"]) < 1e-9 and abs(adjusted - saved[name]["holm"]) < 1e-9
            print(f"    {name}: Holm={adjusted:.5f}  저장된 값과 {'같음' if same else '다름'}")


if __name__ == "__main__":
    main()
