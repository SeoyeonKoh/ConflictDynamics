# ruff: noqa: E501
"""Free gate for T3K: python check_t3k_free.py <demo batch with T3,T3K> <v26-confirm>."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from conflict_sim import intervention_v26 as v26  # noqa: E402

demo, real = Path(sys.argv[1]), Path(sys.argv[2])
plan = json.loads((demo / "plan.json").read_text())
bad = []


def check(name, ok):
    print("PASS" if ok else "FAIL", name)
    bad.extend([] if ok else [name])


def jl(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def outside_memories(prompt):
    head, rest = prompt.split("to mind:\n", 1)
    lines = rest.splitlines()
    while lines and lines[0].startswith("- "):
        lines.pop(0)
    return head + "\n".join(lines)


old, new = v26.stimuli("T3"), v26.stimuli("T3K")
choice = "the first one, validation first. " + v26.REASON
check(
    "T3K differs from T3 only in the choice and its reason",
    old[1].count(choice) == 1
    and new
    == [
        old[0],
        old[1].replace(choice, "the third one, keep the current queue. " + v26.REASON_KEEP),
        old[2],
    ],
)
check("both reasons have the same length", len(v26.REASON.split()) == len(v26.REASON_KEEP.split()))
frozen = json.loads((real / "plan.json").read_text())["stimuli"]
check(
    "T1, T2, T3 wording is what the main run used",
    all(v26.stimuli(a) == frozen[a] for a in ("T1", "T2", "T3")),
)
for rep in range(plan["first_rep"], plan["first_rep"] + plan["reps"]):
    mark = {
        a: json.loads((r / "runs" / f"{a}-r{rep}" / "manifest.json").read_text())[
            "initial_branch_state_sha256"
        ]
        for r, a in ((real, "T1"), (real, "T3"), (demo, "T3"), (demo, "T3K"))
    }
    f = demo / "runs" / f"T3K-r{rep}"
    state, req, book = (
        jl(f / "state_window.jsonl"),
        jl(f / "requests.jsonl"),
        json.loads((f / "v26.json").read_text()),
    )
    check(f"r{rep}: starts from the main run's own state", len(set(mark.values())) == 1)
    check(
        f"r{rep}: first tick state equals the main run's",
        state[0] == jl(real / "runs" / f"T3-r{rep}" / "state_window.jsonl")[0],
    )
    # Recalled memories depend on embeddings, which the demo fakes; everything around them must match.
    first = outside_memories(jl(real / "runs" / f"T3-r{rep}" / "requests.jsonl")[0]["prompt"])
    check(
        f"r{rep}: shorter window leaves the opening prompt unchanged outside recalled memories",
        outside_memories(req[0]["prompt"]) == first,
    )
    d = book["decision"]
    check(
        f"r{rep}: manager keeps the queue, whatever the leads prefer",
        (d["option"], d["basis"], d["activated"]) == ("keep_current", "managerial_decision", False),
    )
    check(
        f"r{rep}: validation never starts",
        state[-1]["tasks"][v26.TASK]["worked"] == 0
        and "his own choice: current queue kept" in d["text"],
    )
    heard = "\n".join(r["prompt"] for r in req)
    check(
        f"r{rep}: own reason is heard, T3's is not",
        v26.REASON_KEEP in heard and v26.REASON not in heard,
    )
    check(
        f"r{rep}: ends after the tick-72 probe",
        state[-1]["tick_exclusive"] == 73 and list(book["probes"]) == ["72"],
    )
sys.exit(bool(bad))
