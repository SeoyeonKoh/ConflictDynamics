# ruff: noqa: E501
"""Free gate for v26: run on a --demo batch before any paid batch. Exit 1 on the first failure."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_v26 as runner  # noqa: E402

from conflict_sim import intervention_v26 as v26  # noqa: E402

ROOT = Path(sys.argv[1])
DONE = []


def check(name, ok, detail=""):
    DONE.append((name, bool(ok)))
    print("PASS" if ok else "FAIL", name, detail)


def jl(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


plan = json.loads((ROOT / "plan.json").read_text())
reps = range(plan["first_rep"], plan["first_rep"] + plan["reps"])
data = {}
for rep in reps:
    for arm in v26.ARMS:
        f = ROOT / "runs" / f"{arm}-r{rep:02d}"
        data[arm, rep] = dict(
            state=jl(f / "state_window.jsonl"),
            req=jl(f / "requests.jsonl"),
            book=json.loads((f / "v26.json").read_text()),
            events=jl(f / "events.jsonl"),
        )

check(
    "every run reaches the same end",
    all(d["state"][-1]["tick_exclusive"] == runner.END for d in data.values()),
)
for rep in reps:
    pre = {
        a: [
            json.dumps(s, sort_keys=True)
            for s in data[a, rep]["state"]
            if s["tick_exclusive"] <= v26.MEET
        ]
        for a in v26.ARMS
    }
    check(
        f"r{rep}: identical state in all arms at the start of the meeting",
        len({tuple(p) for p in pre.values()}) == 1 and len(pre["C0"]) == 1,
        f"{len(pre['C0'])} ticks",
    )

for rep in reps:
    c0 = data["C0", rep]
    text = json.dumps(c0["req"], ensure_ascii=False)
    check(
        f"r{rep}: C0 never sees the intervention",
        "next_work" not in text and v26.OPENING[:40] not in text and c0["book"]["decision"] is None,
    )
    check(
        f"r{rep}: C0 leaves the dormant task dormant",
        c0["state"][-1]["tasks"][v26.TASK]["worked"] == 0,
    )

mark = {
    "T1": "I won't recommend one",
    "T2": "That is a recommendation; you can",
    "T3": "What I record is my own choice",
}
for (arm, rep), d in data.items():
    if arm == "C0":
        continue
    said = [
        r
        for r in d["req"]
        if r["call_type"]
        in ("conversation_decision", "speech", "appraisal", "intervention_position")
        and r["agent"] in v26.HEARD
        and r["tick"] in (68, 69, 70)
    ]
    joined = "\n".join(r["prompt"] for r in said)
    check(
        f"{arm} r{rep}: own decision level is heard, no other arm's",
        mark[arm] in joined and not any(m in joined for a, m in mark.items() if a != arm),
    )
    lines = [
        line
        for r in said
        for line in r["prompt"].splitlines()
        if mark[arm] in line and line.startswith("#")
    ]
    check(
        f"{arm} r{rep}: shown as the manager's own words",
        lines and all("Administrative agenda" not in x for x in lines),
        lines[0][:60] if lines else "no line",
    )
    later = [
        r
        for r in d["req"]
        if r["agent"] in v26.LEADS
        and r["tick"] > v26.DECIDE
        and r["call_type"] in ("act", "plan_day", "conversation_decision", "speech", "appraisal")
    ]
    kept = sum("Outcome of the meeting on" in r["prompt"] for r in later)
    check(
        f"{arm} r{rep}: the outcome stays in the leads' later prompts",
        later and kept == len(later),
        f"{kept}/{len(later)}",
    )
    b = d["book"]["decision"]
    choice = {p: b["positions"][p]["preferred_option"] for p in v26.LEADS}
    expected = (
        v26.COMMON
        if arm == "T3"
        else choice[v26.PLANNING]
        if len(set(choice.values())) == 1
        else None
    )
    check(
        f"{arm} r{rep}: outcome follows the arm's rule", b["option"] == expected, str(b["option"])
    )
    worked = d["state"][-1]["tasks"][v26.TASK]["worked"]
    check(
        f"{arm} r{rep}: work possible only when started",
        (worked > 0) <= b["activated"],
        str(worked),
    )
    after = [
        e
        for e in d["events"]
        if e.get("kind", e.get("type")) == "outcome" and e["tick"] > v26.DECIDE
    ]
    pairs = {
        (
            e["actor"],
            e.get("target")
            or e.get("payload", {}).get("other")
            or e.get("payload", {}).get("target"),
        )
        for e in after
    }
    check(
        f"{arm} r{rep}: leads and manager judge each other after the decision",
        {
            (v26.PLANNING, v26.ENGINEERING),
            (v26.ENGINEERING, v26.PLANNING),
            (v26.PLANNING, v26.MANAGER),
            (v26.ENGINEERING, v26.MANAGER),
        }
        <= pairs,
        f"{len(pairs)} pairs",
    )

for arm, d in {a: data[a, reps[0]] for a in v26.ARMS}.items():
    probes = [r for r in d["req"] if r["call_type"] == "private_probe"]
    check(
        f"{arm}: six private probes, never quoted later",
        len(probes) == 6
        and not any(
            "counterpart_disregards_my_constraints" in r["prompt"]
            or "private, confidential" in r["prompt"]
            for r in d["req"]
            if r["call_type"] != "private_probe"
        ),
    )
check(
    "largest prompt fits the baseline limit",
    max(len(r["prompt"]) for d in data.values() for r in d["req"]) + 20000 < 96000,
    str(max(len(r["prompt"]) for d in data.values() for r in d["req"])),
)
a, b = v26.stimuli("T2"), v26.stimuli("T3")
check(
    "T2 and T3 say the same except the level statement",
    a[0] == b[0]
    and a[2] == b[2]
    and a[1].replace(v26.LEVEL["T2"], "") == b[1].replace(v26.LEVEL["T3"], "")
    and v26.REASON in a[1]
    and v26.REASON in b[1],
)
check(
    "no arm is told what to feel or that it is an experiment",
    not any(
        w in " ".join(sum((v26.stimuli(x) for x in v26.ARMS), [])).lower()
        for w in ("experiment", "treatment", "angry", "forgive", "trust me", "calm down")
    ),
)

clock = [1000.0]
runner.time = type("T", (), dict(time=staticmethod(lambda: clock[0])))
gate = runner.TierGate(ROOT / "tier_test.json")
seq = [gate.choose()]
gate.refused()
gate.answered("flex")
clock[0] += 3500
gate.refused()
seq.append(gate.choose())
clock[0] += 200
gate.refused()
seq += [gate.choose(), gate.choose()]
clock[0] += 601
seq.append(gate.choose())
gate.answered("flex")
seq.append(gate.choose())
gate.refused()
seq.append(gate.choose())
clock[0] += 601
[gate.answered("flex") for _ in range(20)]
gate.refused()
seq.append(gate.choose())
check(
    "Flex waits an hour, then standard, back to Flex when it answers",
    seq == ["flex", "flex", "default", "default", "flex", "flex", "default", "flex"],
    str(seq),
)

for rep in reps:
    marks = {
        json.loads((ROOT / "runs" / f"{a}-r{rep:02d}" / "manifest.json").read_text())[
            "initial_branch_state_sha256"
        ]
        for a in v26.ARMS
    }
    check(
        f"r{rep}: one shared stretch, one fingerprint for all arms",
        len(list((ROOT / "prefix").glob(f"pre-r{rep:02d}*"))) == 1 and len(marks) == 1,
    )
if (
    len(sys.argv) > 2
):  # the same free runs without the private probe must be identical in every state
    other = Path(sys.argv[2])
    same = [
        (ROOT / "runs" / f"{a}-r{r:02d}" / "state_window.jsonl").read_text()
        == (other / "runs" / f"{a}-r{r:02d}" / "state_window.jsonl").read_text()
        for a in v26.ARMS
        for r in reps
        if (other / "runs" / f"{a}-r{r:02d}").exists()
    ]
    check(
        "the private probe leaves the simulation untouched",
        same and all(same),
        f"{sum(same)}/{len(same)}",
    )
bad = [n for n, ok in DONE if not ok]
(ROOT / "FREE_GATE.json").write_text(
    json.dumps(dict(passed=not bad, checks=len(DONE), failed=bad), indent=1)
)
print(f"\n{len(DONE) - len(bad)}/{len(DONE)} passed")
sys.exit(bool(bad))
