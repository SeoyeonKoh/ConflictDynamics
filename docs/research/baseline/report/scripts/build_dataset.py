# ruff: noqa: E501
"""Read-only extraction of every local run into flat tables (no API calls, no writes under runs/).

Usage: python docs/research/baseline/report/scripts/build_dataset.py
Every number is recomputed from raw logs; nothing is copied from earlier reports.
Missing measurements are empty, never zero.
"""

import collections
import csv
import gzip
import hashlib
import json
import re
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = Path(__file__).resolve().parents[1] / "data"
THRESHOLD = 0.570617
PLAN, ENG = "HDS-002", "HDS-005"

# (path prefix, version, order, phase). First match wins.
VERSIONS = [
    ("handoff-baseline-20261124", "handoff", 0, "A 시나리오 탐색"),
    ("handoff-demo-validation", "handoff-demo", 0, "A 시나리오 탐색"),
    ("release-quality-demo-validation", "v1-demo", 1, "A 시나리오 탐색"),
    ("release-quality-baseline-20261124", "v1", 1, "A 시나리오 탐색"),
    ("release-quality-v2-", "v2", 2, "A 시나리오 탐색"),
    ("release-quality-v3-", "v3", 3, "A 시나리오 탐색"),
    ("release-quality-v5-", "v5", 5, "A 시나리오 탐색"),
    ("release-quality-v7-preflight", "v7-demo", 7, "A 시나리오 탐색"),
    ("release-quality-v7-reviewed", "v7", 7, "A 시나리오 탐색"),
    ("release-quality-v8-five", "v8", 8, "A 시나리오 탐색"),
    ("intervention-", "v8-intervention", 8, "B 1차 개입 시도"),
    ("release-quality-v9-", "v9", 9, "C 관계 갈등 형성"),
    ("release-quality-v10-", "v10", 10, "C 관계 갈등 형성"),
    ("release-quality-v11-", "v11", 11, "C 관계 갈등 형성"),
    ("release-quality-v12-", "v12", 12, "C 관계 갈등 형성"),
    ("release-quality-v13-", "v13", 13, "C 관계 갈등 형성"),
    ("release-quality-v14-", "v14", 14, "C 관계 갈등 형성"),
    ("factorial-night-", "v15", 15, "C 관계 갈등 형성"),
    ("release-quality-v16-", "v16", 16, "C 관계 갈등 형성"),
    ("adaptive-v17-", "v17", 17, "C 관계 갈등 형성"),
    ("adaptive-v18-", "v18", 18, "C 관계 갈등 형성"),
    ("adaptive-v19-", "v19", 19, "C 관계 갈등 형성"),
    ("diagnostic-v20-", "v20-offline", 20, "D 구조 진단"),
    ("real-paired-v20-", "v20", 20, "D 구조 진단"),
    ("real-integrated-v21-", "v21", 21, "D 구조 진단"),
    ("executable-v22-", "v22", 22, "D 구조 진단"),
    ("autonomous-interventions-", "v23", 23, "E 2차 개입 비교"),
    ("actionable-interventions-v24-20261227", "v24-prep", 24, "E 2차 개입 비교"),
    ("actionable-interventions-v24-final-", "v24", 24, "E 2차 개입 비교"),
]


# Fixed engine rules (Config.w_structural) versus the evaluation that follows a meeting.
RULES = {"action": "rule_refusal_or_return", "ignored": "rule_no_reply"}


def load_craft():
    d = collections.defaultdict(list)
    p = OUT / "craft_scores.csv"
    for r in csv.DictReader(p.open()) if p.exists() else []:
        if r["p"]:
            d[r["run"]].append((int(r["tick"]), float(r["p"])))
    return d


CRAFT = load_craft()


def jl(p):
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass  # a killed run can leave one truncated last line
    return rows


def js(p, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def version_of(rel):
    for prefix, *v in VERSIONS:
        if rel.startswith(prefix):
            return v
    return ["?", 99, "?"]


def classify(rel, config, manifest):
    parts = Path(rel).parts
    if "reservation_recovery_archive" in rel:
        return "recovery_copy"
    if (
        "recovery-draft" in rel
        or ("/states/" in rel and "intervention-v8" in rel)
        or rel.endswith("source_state")
        or "offline-context-check" in rel
        or rel == "intervention-reuse-probe-20261219"
    ):
        return "restored_state"
    if "independent_review" in rel or "blind_semantic_review" in rel:
        return "review_packet"
    if rel.startswith("diagnostic-v20-offline"):
        return "fixture"
    if (config or {}).get("backend") == "demo" or (manifest or {}).get("backend") == "demo":
        return "demo"
    if rel.startswith("actionable-interventions-v24-20261227"):
        return "prepared_not_executed"
    if "bridge" in parts:
        return "bridge"
    if "branches" in parts:
        return "intervention_branch"
    if rel.startswith(("real-paired", "real-integrated", "executable-v22")):
        return "code_comparison_branch"
    return "baseline"


def hangul_share(utts):
    return (
        sum(bool(re.search("[가-힣]{2,}", u["text"])) for u in utts) / len(utts) if utts else None
    )


def extract(path):
    d = Path(path)
    rel = str(d.relative_to(ROOT / "runs"))
    man = js(d / "manifest.json", {}) or {}
    cfg = js(d / "resolved_config.json", {}) or {}
    ver, order, phase = version_of(rel)
    kind = classify(rel, cfg, man)
    ev = jl(d / "events.jsonl")
    row = collections.OrderedDict(run=rel, version=ver, order=order, phase=phase, run_type=kind)
    row["scenario"] = (cfg.get("scenario") or {}).get("id") or man.get("scenario")
    row["seed"] = cfg.get("random_seed", man.get("seed"))
    parts = d.parts
    arm = next(
        (p for p in reversed(parts) if p in ("C0", "T1", "T2", "T3", "control", "modified")), ""
    )
    m = re.search(r"seed-\d+-([ABCD])", rel)
    row["condition"] = arm or (m.group(1) if m else "")
    row["backend"] = cfg.get("backend") or man.get("backend")
    row["status"] = man.get("status")
    paused = js(d / "paused.json")
    row["pause_reason"] = str((paused or {}).get("reason", ""))[:160]
    row["git_commit"] = (man.get("git_commit") or "")[:9]

    # Branch runs carry copied history. The audit log starts at the branch, so its first
    # tick is where new model calls begin.
    audit = jl(d / "llm_audit.jsonl")
    comp = [a for a in audit if a.get("event") == "completion"]
    emb = [a for a in audit if a.get("event") == "embedding"]
    ticks = [e["tick"] for e in ev if e.get("tick", -1) >= 0]
    last = max(ticks) if ticks else None
    branch = kind in ("intervention_branch", "code_comparison_branch", "bridge")
    at = [a["tick"] for a in comp if isinstance(a.get("tick"), int)]
    start = min(at) if branch and at else 0
    row["first_new_tick"] = start if last is not None else None
    row["last_tick"] = last
    row["new_ticks"] = last - start + 1 if last is not None else None
    row["is_branch_with_copied_history"] = branch

    tok = lambda xs, k: sum(a.get(k) or 0 for a in xs)  # noqa: E731
    row["completion_calls"] = len(comp) if audit else None
    row["embedding_calls"] = len(emb) if audit else None
    row["input_tokens"] = tok(comp, "input_tokens") if audit else None
    row["output_tokens"] = tok(comp, "output_tokens") if audit else None
    row["cached_tokens"] = tok(comp, "cached_tokens") if audit else None
    row["embedding_tokens"] = (
        tok(emb, "total_tokens") or tok(emb, "input_tokens") if audit else None
    )
    row["total_tokens"] = (
        row["input_tokens"] + row["output_tokens"] + row["embedding_tokens"] if audit else None
    )

    new = [e for e in ev if e["tick"] >= start]
    acts = [e for e in new if e["kind"] == "action"]
    ac = collections.Counter(e["payload"].get("kind") for e in acts)
    acc = collections.Counter(
        e["payload"].get("activity")
        for e in acts
        if e["payload"].get("kind") == "accepted_activity"
    )
    row["events_new"] = len(new)
    row["accepted_work_ticks"] = acc.get("work", 0)
    row["break_ticks"] = acc.get("break", 0)
    row["accepted_activity_ticks"] = sum(acc.values())
    row["work_share"] = round(acc.get("work", 0) / sum(acc.values()), 4) if acc else None
    row["assign_actions"] = ac.get("assign", 0)
    row["approve_actions"] = ac.get("approve", 0)
    row["reject_actions"] = ac.get("reject", 0)
    row["talk_actions"] = ac.get("talk", 0)
    row["message_actions"] = ac.get("message", 0)
    rej = [e for e in new if e["kind"] == "rejected"]
    row["engine_refused_actions"] = len(rej)
    row["document_returns"] = sum(
        e["kind"] == "task" and e["payload"].get("change") == "revision" for e in new
    )
    row["document_approvals"] = sum(
        e["kind"] == "task" and e["payload"].get("change") == "approved" for e in new
    )
    local = [
        e
        for e in new
        if e["kind"] == "decision" and e["payload"].get("kind") == "local_team_choice"
    ]
    row["local_choices"] = len(local)
    row["local_choices_defer"] = sum(
        e["payload"].get("choice") == "defer_for_evidence" for e in local
    )
    row["intervention_effect_events"] = sum(
        e["kind"] in ("intervention", "allocation") for e in new
    )

    # Work done after a return, by task, using accepted work only.
    first_return = {}
    for e in new:
        if e["kind"] == "task" and e["payload"].get("change") == "revision":
            first_return.setdefault(e["actor"], e["tick"])
    x_tasks = [e for e in new if e["kind"] == "task" and e["actor"] in ("X-plan", "X-eng")]
    for t_ in ("X-plan", "X-eng"):
        first = [
            e["tick"]
            for e in x_tasks
            if e["actor"] == t_ and e["payload"].get("change") == "review"
        ]
        row["first_review_" + t_[2:]] = min(first) if first else None
    row["revision_work_ticks"] = sum(
        e["payload"].get("kind") == "accepted_activity"
        and e["payload"].get("activity") == "work"
        and e["payload"].get("task") in first_return
        and e["tick"] > first_return[e["payload"].get("task")]
        for e in acts
    )

    summ = js(d / "summary.json", {}) or {}
    tasks = summ.get("tasks") or {}
    # The snapshot also lists conditional options nobody chose and work that never arrived.
    # Count only tasks that reached the board, as conflict_sim.run_summary does.
    board = {e["actor"] for e in ev if e["kind"] == "task"}
    for f in jl(d / "frames.jsonl"):
        board |= {x["id"] for x in f.get("tasks") or [] if isinstance(x, dict) and x.get("id")}
    seen = [t for k, t in tasks.items() if k in board or t.get("lifecycle") == "done"]
    pre = [t for t in seen if (t.get("done_tick") if t.get("done_tick") is not None else 0) < 0]
    done = [t for t in seen if t.get("status") == "done"]
    row["tasks_total"] = len(seen) or None
    row["tasks_done"] = len(done) if seen else None
    row["tasks_done_before_start"] = len(pre) if seen else None
    live = len(seen) - len(pre)
    row["completion_pct_excl_prior"] = (
        round(100 * (len(done) - len(pre)) / live, 1) if live > 0 else None
    )

    # Relations
    out = [e for e in new if e["kind"] == "outcome" and "relation_delta" in e["payload"]]
    delt = [e["payload"]["relation_delta"] for e in out]
    row["relation_updates"] = len(delt)
    row["relation_updates_nonzero"] = sum(abs(x) > 1e-12 for x in delt)
    row["relation_delta_pos_sum"] = round(sum(x for x in delt if x > 0), 4)
    row["relation_delta_neg_sum"] = round(sum(x for x in delt if x < 0), 4)

    def end_rel(a, b):
        v = None
        for r in insp:
            if r.get("agent") == a:
                for q in r.get("relationships") or []:
                    if q.get("to") == b:
                        v = q.get("relation")
        return round(v, 4) if v is not None else None

    insp = [r for r in jl(d / "inspect.jsonl") if r.get("type") == "inspect"]
    row["rel_planning_to_eng_end"] = end_rel(PLAN, ENG)
    row["rel_eng_to_planning_end"] = end_rel(ENG, PLAN)
    stress = {}
    by_tick = collections.defaultdict(dict)
    for r in insp:
        s = (r.get("state") or {}).get("stress")
        if s is not None:
            stress[r["agent"]] = s
            by_tick[r["tick"]][r["agent"]] = s
    row["stress_mean_end"] = round(sum(stress.values()) / len(stress), 4) if stress else None
    row["stress_max_end"] = round(max(stress.values()), 4) if stress else None
    row["stress_planning_lead_end"] = round(stress[PLAN], 4) if PLAN in stress else None
    row["stress_eng_lead_end"] = round(stress[ENG], 4) if ENG in stress else None

    # Dialogue
    conv = js(d / "corpus/conversations.json", {}) or {}
    utts = jl(d / "corpus/utterances.jsonl")
    has_corpus = (d / "corpus/utterances.jsonl").exists()

    def meta(u):
        return conv.get(u.get("conversation_id"), {}).get("meta", {})

    gen = [u for u in utts if not ("agenda" in meta(u) and u["id"] == u["conversation_id"])]
    pub = [u for u in gen if meta(u).get("public") and u["timestamp"] >= start]
    row["public_utterances"] = len(pub) if has_corpus else None
    row["private_utterances"] = (
        sum(not meta(u).get("public") and u["timestamp"] >= start for u in gen)
        if has_corpus
        else None
    )
    row["public_hangul_share"] = round(hangul_share(pub), 3) if pub else None
    pe = [u for u in pub if u["speaker"] in (PLAN, ENG)]
    row["public_utterances_two_leads"] = len(pe) if has_corpus else None

    # Appraisals written to memory after each conversation
    apps = []
    if (d / "memory.sqlite").exists():
        try:
            db = sqlite3.connect(f"file:{d / 'memory.sqlite'}?mode=ro&immutable=1", uri=True)
            apps = db.execute(
                "select id,agent_id,created_tick,valence,description,session_id from records "
                "where type='observation' and description like 'After %, about HDS-%' and created_tick>=?",
                (start,),
            ).fetchall()
            db.close()
        except sqlite3.Error:
            apps = None
    sign = collections.Counter((a[3] > 0) - (a[3] < 0) for a in apps or [])
    has_apps = bool(apps)
    row["appraisals_pos"] = sign[1] if has_apps else None
    row["appraisals_zero"] = sign[0] if has_apps else None
    row["appraisals_neg"] = sign[-1] if has_apps else None
    row["appraisal_neg_share"] = round(sign[-1] / len(apps), 4) if has_apps else None

    # CRAFT: one uniform public-only rescoring (rescore_craft.py), so versions share a method.
    ps = [x for x in CRAFT.get(rel, []) if x[0] >= start]
    row["craft_max"] = round(max(p for _, p in ps), 4) if ps else None
    row["craft_over_threshold_n"] = sum(p > THRESHOLD for _, p in ps) if ps else None
    row["craft_scored_n"] = len(ps) or None
    row["craft_mean"] = round(sum(p for _, p in ps) / len(ps), 4) if ps else None

    gate = None
    for g in (d / "baseline_gate_review.json", d.parent / "baseline_gate_review.json"):
        gate = gate or js(g)
    row["public_conflict_gate"] = (gate or {}).get("status") or (gate or {}).get("decision", "")
    row["public_conflict_eligible"] = (gate or {}).get("eligible_for_intervention", "")

    # Two-way key so identical copies are never counted as independent samples.
    row["public_digest"] = (
        hashlib.sha256(
            json.dumps([(u["speaker"], u["timestamp"], u["text"]) for u in pub]).encode()
        ).hexdigest()[:12]
        if pub
        else ""
    )

    long_stress = [
        dict(
            run=rel,
            version=ver,
            condition=row["condition"],
            seed=row["seed"],
            tick=t,
            mean_stress=round(sum(v.values()) / len(v), 4),
            planning_lead=v.get(PLAN),
            eng_lead=v.get(ENG),
            n=len(v),
        )
        for t, v in sorted(by_tick.items())
        if len(v) >= 8 and t >= start
    ]
    long_apps = [
        dict(
            run=rel,
            version=ver,
            condition=row["condition"],
            seed=row["seed"],
            id=a[0],
            observer=a[1],
            tick=a[2],
            valence=a[3],
            session=a[5],
            about=(re.search(r"about (HDS-\d+)", a[4]) or [None, ""])[1],
            reason=a[4].split(": ", 1)[-1],
        )
        for a in apps or []
    ]
    long_rel = [
        dict(
            run=rel,
            version=ver,
            condition=row["condition"],
            seed=row["seed"],
            tick=e["tick"],
            source=e["actor"],
            target=e["target"],
            delta=round(e["payload"]["relation_delta"], 5),
            session=e.get("session"),
            cause=RULES.get(str(e.get("session")).split(":")[0], "appraisal"),
        )
        for e in out
        if abs(e["payload"]["relation_delta"]) > 1e-12
    ]
    long_tasks = [
        dict(
            run=rel,
            version=ver,
            condition=row["condition"],
            seed=row["seed"],
            tick=e["tick"],
            task=e["actor"],
            change=e["payload"].get("change"),
        )
        for e in new
        if e["kind"] == "task"
        and e["payload"].get("change")
        in ("review", "approved", "revision", "done", "assigned", "arrived")
    ]
    reasons = collections.Counter(
        re.sub(r"[A-Z]+-[\w-]+", "<task>", str(e["payload"].get("reason"))) for e in rej
    )
    long_rej = [dict(run=rel, version=ver, reason=k, n=n) for k, n in reasons.items()]
    long_agents = []
    work = collections.Counter(
        e["actor"]
        for e in acts
        if e["payload"].get("kind") == "accepted_activity"
        and e["payload"].get("activity") == "work"
    )
    rest = collections.Counter(
        e["actor"]
        for e in acts
        if e["payload"].get("kind") == "accepted_activity"
        and e["payload"].get("activity") == "break"
    )
    speak = collections.Counter(u["speaker"] for u in pub)
    for a in sorted(set(work) | set(stress) | set(speak)):
        long_agents.append(
            dict(
                run=rel,
                version=ver,
                condition=row["condition"],
                seed=row["seed"],
                agent=a,
                work_ticks=work[a],
                break_ticks=rest[a],
                public_utterances=speak[a] if has_corpus else None,
                stress_end=round(stress[a], 4) if a in stress else None,
            )
        )
    return row, long_stress, long_apps, long_rel, long_tasks, long_rej, long_agents


def write(name, rows, gz=False):
    p = OUT / name
    if not rows:
        return
    op = gzip.open(p, "wt", newline="") if gz else p.open("w", newline="")
    with op as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    dirs = {p.parent for p in (ROOT / "runs").rglob("manifest.json")}
    dirs |= {p.parent for p in (ROOT / "runs").rglob("events.jsonl")}
    dirs = sorted(
        str(d)
        for d in dirs
        if "recovery_archive" not in d.parts and "review_history" not in d.parts
    )
    with ProcessPoolExecutor(4) as ex:
        res = list(ex.map(extract, dirs))
    rows = [r[0] for r in res]
    real = {"baseline", "intervention_branch", "code_comparison_branch", "bridge"}
    first = {}
    for r in rows:
        r["real_llm"] = r["run_type"] in real and (r["completion_calls"] or 0) > 0
        dup = first.get(r["public_digest"]) if r["public_digest"] else None
        r["duplicate_of"] = dup or ""
        if r["public_digest"] and not dup:
            first[r["public_digest"]] = r["run"]
    rows.sort(key=lambda r: (r["order"], r["run"]))
    write("runs.csv", rows)
    for i, name in enumerate(
        [
            "stress_timeline",
            "appraisals",
            "relation_changes",
            "task_events",
            "refused_actions",
            "agents",
        ],
        1,
    ):
        write(
            name + ".csv" + (".gz" if name == "appraisals" else ""),
            [x for r in res for x in r[i]],
            name == "appraisals",
        )
    print(len(rows), collections.Counter(r["run_type"] for r in rows))


if __name__ == "__main__":
    main()
