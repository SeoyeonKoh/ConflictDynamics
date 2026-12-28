#!/usr/bin/env python3
"""One uniform metric row per run, computed only from logs (no LLM, no writes to the research dir).

Usage: python3 uniform_table.py            -> writes uniform_runs.csv / .json / .md next to this file
Importable: measure(run_dir, start, length, ...) is reused by noise_power.py.
Definitions
  relation d(a->b)   sum of events.jsonl outcome.relation_delta (actor=a, payload.b=b), tick in window
  source             'rule' if session starts with 'action:' or 'ignored:' else 'appraisal'
  stress d(i)        inspect.jsonl state.stress at last tick in window minus last value before window
  work ticks         events.jsonl action rows with payload.kind == 'work'
  utterances         events.jsonl decision rows with posted == true (public = meeting/talk)
  tokens             llm_audit.jsonl event == 'completion' rows with tick in window
  flex refusals      llm_audit.jsonl event == 'transport_backoff', reason == 'flex_capacity'
"""

import collections
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.abspath(os.path.join(HERE, "../../.."))  # repository root
RUNS = R + "/runs/"
P, E, M, Q = "HDS-002", "HDS-005", "HDS-001", "HDS-014"
PAIRS = [(P, E), (E, P), (P, M), (E, M), (M, P), (M, E), (P, Q), (Q, P), (E, Q), (Q, E)]
SHORT = lambda a: a[-3:]


def jl(path):
    """Read a jsonl file, tolerating a half-written last line (v25 is still running)."""
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path) as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


_cache = {}


def load(d):
    if d not in _cache:
        audit = []
        for r in jl(d + "/llm_audit.jsonl"):
            r.pop("vector", None)
            audit.append(r)
        _cache[d] = (jl(d + "/events.jsonl"), jl(d + "/inspect.jsonl"), audit)
    return _cache[d]


def stress_at(inspect, agent, before_tick, checkpoint=None):
    value = None
    for r in inspect:
        if r.get("agent") == agent and r["tick"] < before_tick:
            value = r["state"]["stress"]
    if value is None and checkpoint:
        s = json.load(open(checkpoint))["state"]["agents"][agent]
        value = (s.get("state") or s).get("stress")
    return value


def measure(d, start, length, targets=("L-005-defer_for_evidence-1",), checkpoint=None):
    events, inspect, audit = load(d)
    end = start + length
    last = max(e["tick"] for e in events)
    in_win = lambda r: isinstance(r.get("tick"), int) and start <= r["tick"] < end
    win = [e for e in events if in_win(e)]
    m = {"start": start, "len": length, "observed_ticks": max(0, min(end, last + 1) - start)}

    outcomes = [e for e in win if e["kind"] == "outcome"]
    rule = lambda e: str(e.get("session")).startswith(("action:", "ignored:"))
    for a, b in PAIRS:
        rows = [e for e in outcomes if e["actor"] == a and e["payload"]["b"] == b]
        key = f"{SHORT(a)}>{SHORT(b)}"
        for src, keep in (("app", lambda e: not rule(e)), ("rule", rule)):
            m[f"rel_{key}_{src}"] = round(
                sum(e["payload"]["relation_delta"] for e in rows if keep(e)), 4
            )
        m[f"rel_{key}"] = round(m[f"rel_{key}_app"] + m[f"rel_{key}_rule"], 4)
    for src, keep in (("app", lambda e: not rule(e)), ("rule", rule)):
        rows = [e for e in outcomes if keep(e)]
        m[f"n_{src}_rows"] = len(rows)
        m[f"n_{src}_nonzero"] = sum(abs(e["payload"]["relation_delta"]) > 1e-9 for e in rows)
        m[f"sum_{src}_delta_all"] = round(sum(e["payload"]["relation_delta"] for e in rows), 4)
        m[f"sum_{src}_absdelta_all"] = round(
            sum(abs(e["payload"]["relation_delta"]) for e in rows), 4
        )

    people = sorted({r["agent"] for r in inspect if r.get("agent")})
    deltas = {}
    for p in people:
        pre = stress_at(inspect, p, start, checkpoint)
        post = stress_at(inspect, p, end)
        if pre is not None and post is not None:
            deltas[p] = post - pre
    for p in (M, P, E, Q):
        m[f"stress_{SHORT(p)}"] = round(deltas[p], 4) if p in deltas else None
    m["stress_all_mean"] = round(sum(deltas.values()) / len(deltas), 4) if deltas else None

    comp = [r for r in audit if r.get("event") == "completion" and in_win(r)]
    m["appraise_calls"] = sum(r.get("call_type") == "appraisal" for r in comp)
    m["completion_calls"] = len(comp)
    for k in ("input", "output", "cached"):
        m[f"tok_{k}"] = sum(r.get(f"{k}_tokens") or 0 for r in comp)
    m["tok_embed"] = sum(r.get("input_tokens") or 0 for r in audit
                         if r.get("event") == "embedding" and in_win(r))  # fmt: skip
    ref = collections.Counter(r["tick"] for r in audit if r.get("event") == "transport_backoff"
                              and r.get("reason") == "flex_capacity" and in_win(r))  # fmt: skip
    m["flex_refusals"] = sum(ref.values())
    m["flex_refusals_max_tick"] = max(ref.values()) if ref else 0
    m["flex_refusals_by_tick"] = json.dumps(dict(sorted(ref.items())))

    work = {(e["tick"], e["actor"], e["payload"].get("task")) for e in win
            if e["kind"] == "action" and e["payload"].get("kind") == "work"}  # fmt: skip
    m["work_ticks_all"] = len(work)
    for p in (M, P, E, Q):
        m[f"work_{SHORT(p)}"] = sum(w[1] == p for w in work)
    for i, task in enumerate(targets):
        tag = "" if i == 0 else f"{i + 1}"
        done = [e["tick"] for e in events if e["kind"] == "task" and e["actor"] == task
                and e["payload"].get("change") == "done"]  # fmt: skip
        m[f"target{tag}_task"] = task
        m[f"target{tag}_work"] = sum(w[2] == task for w in work)
        m[f"target{tag}_done_tick"] = done[0] if done else None
    m["work_non_target"] = m["work_ticks_all"] - sum(w[2] in targets for w in work)

    allocs = [e for e in win if e["kind"] == "allocation"]
    m["alloc_changes"] = len(allocs)
    owners, rev = collections.defaultdict(list), 0
    for e in allocs:
        pl = e["payload"]
        hist = owners[pl["task"]]
        if not hist:
            hist.append(pl["previous_owner"])
        rev += pl["accepted_owner"] in hist[:-1]
        hist.append(pl["accepted_owner"])
    m["alloc_reversals"] = rev

    posted = [e for e in win if e["kind"] == "decision" and e["payload"].get("posted")]
    m["utt_public"] = sum(str(e["session"]).startswith(("meeting", "talk")) for e in posted)
    m["utt_private"] = len(posted) - m["utt_public"]
    return m


def runs():
    """(study, arm, unit, dir, start, targets, checkpoint, wall_seconds_full_run)"""
    out = []
    trial = RUNS + "intervention-v8-observer-gaps-20261219/"
    wall = {}
    with open(trial + "run_results.csv") as fh:
        for r in csv.DictReader(fh):
            wall[(r["state"], r["arm"])] = float(r["seconds_this_attempt"])
    for state in ("1", "2"):
        for arm in ("C0", "T1", "T2", "T3"):
            out.append(("v8_1219", arm, f"state{state}", f"{trial}branches/state-{state}/repeat-1/{arm}",
                        9, ("Q-reconcile", "Q-existing"),
                        f"{trial}states/state-{state}/selected_checkpoint.json", wall.get((state, arm))))  # fmt: skip
    v23 = RUNS + "autonomous-interventions-20261227/"
    st = json.load(open(v23 + "STATUS.json"))["runs"]
    for arm in ("C0", "T1", "T2", "T3"):
        out.append(("v23", arm, "r1", f"{v23}branches/{arm}", 60, ("L-005-defer_for_evidence-1",), None,
                    st[arm]["seconds"]))  # fmt: skip
    v24 = RUNS + "actionable-interventions-v24-final-20261227/"
    res = {x["arm"]: x for x in json.load(open(v24 + "RESULTS.json"))["runs"]}
    out.append(("v24", "C0(=v23)", "r1", f"{v23}branches/C0", 60, ("L-005-defer_for_evidence-1",), None,
                st["C0"]["seconds"]))  # fmt: skip
    for arm in ("T1", "T2", "T3"):
        out.append(("v24", arm, "r1", f"{v24}branches/{arm}", 60, ("L-005-defer_for_evidence-1",), None,
                    res[arm]["status"].get("seconds")))  # fmt: skip
    for arm in ("T1", "T2", "T3"):
        out.append(("v25", arm, "r1", RUNS + f"interventions-v25-approved/branches/{arm}", 60,
                    ("L-005-defer_for_evidence-1",), None, None))  # fmt: skip
    return out


COLS = [
    ("win", lambda m: f"{m['start']}+{m['observed_ticks']}"),
    ("002>005", "rel_002>005"),
    ("005>002", "rel_005>002"),
    ("002>001", "rel_002>001"),
    ("005>001", "rel_005>001"),
    ("001>002", "rel_001>002"),
    ("001>005", "rel_001>005"),
    ("002>014", "rel_002>014"),
    ("014>002", "rel_014>002"),
    ("005>014", "rel_005>014"),
    ("014>005", "rel_014>005"),
]
COLS2 = [
    ("appr calls", "appraise_calls"), ("appr rows", "n_app_rows"), ("appr nonzero", "n_app_nonzero"),
    ("rule nonzero", "n_rule_nonzero"), ("sum appr d", "sum_app_delta_all"), ("sum rule d", "sum_rule_delta_all"),
    ("dS001", "stress_001"), ("dS002", "stress_002"), ("dS005", "stress_005"), ("dS014", "stress_014"),
    ("dS all10", "stress_all_mean"),
]  # fmt: skip
COLS3 = [
    ("tgt done", "target_done_tick"), ("tgt work", "target_work"), ("tgt2 done", "target2_done_tick"),
    ("tgt2 work", "target2_work"), ("work all", "work_ticks_all"), ("work non-tgt", "work_non_target"),
    ("w002", "work_002"), ("w005", "work_005"), ("w014", "work_014"),
    ("alloc", "alloc_changes"), ("revers", "alloc_reversals"), ("utt pub", "utt_public"), ("utt priv", "utt_private"),
]  # fmt: skip
COLS4 = [
    ("calls", "completion_calls"), ("in", "tok_input"), ("out", "tok_output"), ("cached", "tok_cached"),
    ("embed", "tok_embed"), ("flex refus", "flex_refusals"), ("max/tick", "flex_refusals_max_tick"),
    ("full in", "full_tok_input"), ("full out", "full_tok_output"), ("full cached", "full_tok_cached"),
    ("wall s (full run)", "wall_seconds"), ("call-s", "call_seconds"),
]  # fmt: skip


def table(rows, cols):
    head = ["study", "arm", "unit"] + [c[0] for c in cols]
    lines = ["|" + "|".join(head) + "|", "|" + "---|" * len(head)]
    for r in rows:
        vals = [r["study"], r["arm"], r["unit"]]
        for _, k in cols:
            v = k(r) if callable(k) else r.get(k)
            vals.append("-" if v is None else str(v))
        lines.append("|" + "|".join(vals) + "|")
    return "\n".join(lines)


def main(length):
    rows = []
    for study, arm, unit, d, start, targets, ck, wall in runs():
        m = measure(d, start, length, targets, ck)
        _, _, audit = load(d)
        comp = [r for r in audit if r.get("event") == "completion"]
        for k in ("input", "output", "cached"):
            m[f"full_tok_{k}"] = sum(r.get(f"{k}_tokens") or 0 for r in comp)
        m["full_completion_calls"] = len(comp)
        m["wall_seconds"] = None if wall is None else round(wall)
        m["call_seconds"] = round(
            sum(r.get("seconds_including_wait_retry", 0) for r in jl(d + "/request_times.jsonl"))
        )
        rows.append({"study": study, "arm": arm, "unit": unit, "dir": d.replace(R + "/", ""), **m})
    tag = f"w{length}"
    with open(f"{HERE}/uniform_runs_{tag}.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=sorted({k for r in rows for k in r}, key=str))
        w.writeheader()
        w.writerows(rows)
    json.dump(rows, open(f"{HERE}/uniform_runs_{tag}.json", "w"), indent=1, ensure_ascii=False)
    md = "\n\n".join(table(rows, c) for c in (COLS, COLS2, COLS3, COLS4))
    open(f"{HERE}/uniform_runs_{tag}.md", "w").write(md + "\n")
    print(md)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 16)
