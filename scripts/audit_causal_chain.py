"""Read-only joins of recorded requests, accepted appraisals, work and state.

No API calls, sign correction, invented events, or causal effects inferred from correlations.
Each run remains a separate observational unit; initial cloned history is excluded.
"""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


def rows(path):
    if path.exists():
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return []


def parsed(value):
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def sign(value):
    return "positive" if value > 0 else "negative" if value < 0 else "zero"


def audit(folder):
    cfg = json.loads((folder / "resolved_config.json").read_text())
    initial = json.loads((folder / "initial_runtime.json").read_text())
    final = json.loads((folder / "FINAL.json").read_text())
    start, end = initial["tick"], final["tick"]
    events = [r for r in rows(folder / "events.jsonl") if start <= r["tick"] < end]
    requests = rows(folder / "requests.jsonl")
    calls = rows(folder / "llm_audit.jsonl")
    conversations = json.loads((folder / "corpus/conversations.json").read_text())
    conn = sqlite3.connect(
        f"file:{(folder / 'memory.sqlite').resolve()}?mode=ro&immutable=1", uri=True
    )
    conn.row_factory = sqlite3.Row
    memories = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM records")}
    conn.close()
    accepted = []
    unmatched = []
    for a in calls:
        if a["event"] != "appraisal_grounding" or not start <= a.get("tick", -1) < end:
            continue
        m = memories.get(a["memory_id"])
        if m is None or m["valence"] != a["valence"] or m["arousal"] != a["arousal"]:
            raise ValueError(
                f"Appraisal audit/committed memory mismatch: {folder}/{a['memory_id']}"
            )
        matches = []
        for i, q in enumerate(requests):
            if (
                q.get("schema") != "GroundedAppraisals"
                or q.get("context", {}).get("agent") != a["agent"]
                or q.get("context", {}).get("tick") != a["tick"]
            ):
                continue
            response = parsed(q.get("response")) or {}
            if any(
                all(
                    v.get(k) == a.get(k)
                    for k in ["person", "reason", "valence", "arousal", "evidence_ids"]
                )
                for v in response.get("appraisals", [])
            ):
                matches.append((i, q))
        if len(matches) != 1:
            unmatched.append(dict(memory_id=a["memory_id"], request_matches=len(matches)))
            continue
        index, q = matches[0]
        p = json.loads(q["prompt"])
        contract = p.get("evidence_contract", {})
        utterances = {u["id"]: u for u in p["conversation"]}
        relation = p.get("prior_directed_relationships", {}).get(a["person"], {})
        prior = [r for r in contract.get("prior_appraisals", []) if a["person"] in r["subjects"]]
        outcome = [
            e
            for e in events
            if e["kind"] == "outcome"
            and e["actor"] == a["agent"]
            and e["target"] == a["person"]
            and e.get("session") == a["session_id"]
            and e["tick"] == a["tick"]
        ]
        retrieved_later = [
            dict(tick=r.get("tick"), call_type=r.get("call_type"))
            for r in calls
            if r["event"] == "retrieval_result"
            and r.get("agent") == a["agent"]
            and r.get("tick", -1) > a["tick"]
            and a["memory_id"] in r.get("selected_ids", [])
        ]
        supplied_again = []
        for j, nextq in enumerate(requests):
            if (
                nextq.get("context", {}).get("agent") != a["agent"]
                or nextq.get("context", {}).get("tick", -1) <= a["tick"]
            ):
                continue
            if re.search(
                r"(?<![\w:-])" + re.escape(a["memory_id"]) + r"(?![\w:-])", nextq.get("prompt", "")
            ):
                supplied_again.append(
                    dict(
                        request_index=j,
                        tick=nextq["context"].get("tick"),
                        schema=nextq.get("schema"),
                        match="literal_id_not_necessarily_retrieval",
                    )
                )
        accepted.append(
            {
                **{
                    k: a[k]
                    for k in [
                        "memory_id",
                        "agent",
                        "tick",
                        "session_id",
                        "person",
                        "valence",
                        "arousal",
                        "reason",
                        "evidence_ids",
                        "task_evidence",
                        "new_effect_type",
                        "previously_credited_memory_id",
                    ]
                },
                "request_index": index,
                "cited_utterances": [utterances.get(uid) for uid in a["evidence_ids"]],
                "citations_factual": all(
                    uid in utterances and utterances[uid]["speaker"] == a["person"]
                    for uid in a["evidence_ids"]
                ),
                "relation_score_supplied": relation.get("relation"),
                "relation_field_status": "supplied"
                if "relation" in relation
                else "not_supplied_not_assumed_zero",
                "prior_appraisals_supplied": len(prior),
                "positive_prior_supplied": sum(r["valence"] > 0 for r in prior),
                "private_memory_present": bool(p.get("private_memory")),
                "own_current_state_supplied": "own_current_state" in p,
                "received_task_ids": [r["task"] for r in contract.get("received_task_records", [])],
                "committed_relation_events": outcome,
                "later_retrieval_audit_matches": retrieved_later,
                "later_prompt_id_matches": supplied_again,
                "interpretation_status": "needs_review"
                if a["new_effect_type"] == "none" and a["valence"] != 0
                else "not_automatically_semantically_validated",
            }
        )
    if unmatched:
        raise ValueError(f"Ambiguous accepted/raw request joins: {unmatched}")
    groups = {}
    for name, key in [
        ("positive_prior_present", lambda r: str(r["positive_prior_supplied"] > 0)),
        (
            "relation_score_exposure",
            lambda r: (
                "missing"
                if r["relation_score_supplied"] is None
                else sign(r["relation_score_supplied"])
            ),
        ),
        ("private_memory_present", lambda r: str(r["private_memory_present"])),
    ]:
        strata = defaultdict(list)
        for r in accepted:
            strata[key(r)].append(r)
        groups[name] = {
            k: dict(
                n=len(v),
                signs=dict(Counter(sign(r["valence"]) for r in v)),
                none_nonzero=sum(r["new_effect_type"] == "none" and r["valence"] != 0 for r in v),
            )
            for k, v in strata.items()
        }
    seen = Counter((r["agent"], r["person"], u) for r in accepted for u in r["evidence_ids"])
    work = Counter(
        (e["actor"], e["payload"].get("task"))
        for e in events
        if e["kind"] == "action"
        and e["payload"].get("kind") == "accepted_activity"
        and e["payload"].get("activity") == "work"
    )
    snapshots = rows(folder / "observations.jsonl")
    trajectories = []
    for agent, before in initial["agents"].items():
        state = before["state"]
        after = final["agents"][agent]["state"]
        trajectories.append(
            dict(
                agent=agent,
                initial=state,
                final=after,
                by_tick=[
                    dict(
                        tick=o["tick"],
                        **{k: o["agents"][agent].get(k) for k in ["stress", "mood", "workload"]},
                    )
                    for o in snapshots
                ],
            )
        )
    predicted = {
        a: {b: r["relation"] for b, r in data["state"]["relations"].items()}
        for a, data in initial["agents"].items()
    }
    for e in events:
        if e["kind"] == "outcome" and "relation_delta" in e["payload"]:
            a, b = e["actor"], e["target"]
            predicted.setdefault(a, {})[b] = max(
                -1, min(1, predicted.get(a, {}).get(b, 0) + e["payload"]["relation_delta"])
            )
    relation_errors = []
    for a, data in final["agents"].items():
        for b, r in data["state"]["relations"].items():
            if abs(r["relation"] - predicted.get(a, {}).get(b, 0)) > 1e-9:
                relation_errors.append(
                    dict(
                        agent=a,
                        person=b,
                        final=r["relation"],
                        from_logged_deltas=predicted.get(a, {}).get(b, 0),
                    )
                )
    attempted = []
    local = []
    for i, q in enumerate(requests):
        data = parsed(q.get("response"))
        if (
            q.get("schema") == "HumanAction"
            and isinstance(data, dict)
            and data.get("kind") in ["propose_allocation", "assign"]
        ):
            attempted.append(dict(request_index=i, context=q.get("context"), response=data))
        if q.get("schema") == "LocalTeamChoice":
            payload = parsed(q["prompt"]) or {}
            local.append(
                dict(
                    request_index=i,
                    context=q.get("context"),
                    response=data,
                    own_current_state_supplied="own_current_state" in payload,
                    task_facts=payload.get("own_team_queue"),
                )
            )
    public = [
        r
        for r in rows(folder / "corpus/utterances.jsonl")
        if start <= r["timestamp"] < end
        and r.get("source_kind") == "generated_speech"
        and conversations[r["conversation_id"]]["meta"].get("public")
    ]
    if not public:  # Older corpus exports omitted source_kind; omit agenda roots by metadata.
        public = [
            r
            for r in rows(folder / "corpus/utterances.jsonl")
            if start <= r["timestamp"] < end
            and conversations[r["conversation_id"]]["meta"].get("public")
            and not (
                r["id"] == r["conversation_id"]
                and conversations[r["conversation_id"]]["meta"].get("agenda")
            )
        ]
    return dict(
        run=str(folder),
        start=start,
        end_exclusive=end,
        config_flags={
            k: cfg.get(k)
            for k in [
                "source_grounding",
                "incremental_appraisal_calibration",
                "person_attribution_context",
                "integrated_operational_context",
                "received_allocation_actions",
                "causal_state_context",
            ]
        },
        summary=dict(
            appraisals=len(accepted),
            signs=dict(Counter(sign(r["valence"]) for r in accepted)),
            effect_types=dict(Counter(r["new_effect_type"] for r in accepted)),
            none_nonzero=sum(
                r["new_effect_type"] == "none" and r["valence"] != 0 for r in accepted
            ),
            positive_promises=sum(
                r["new_effect_type"] == "promise" and r["valence"] > 0 for r in accepted
            ),
            task_evidence_used=sum(bool(r["task_evidence"]) for r in accepted),
            duplicate_actor_evidence=[
                dict(observer=k[0], person=k[1], evidence_id=k[2], count=v)
                for k, v in seen.items()
                if v > 1
            ],
            factual_citation_failures=sum(not r["citations_factual"] for r in accepted),
            relation_reconstruction_errors=relation_errors,
            proposal_events=sum(e["kind"] == "allocation_proposal" for e in events),
            allocation_events=sum(e["kind"] == "allocation" for e in events),
            raw_allocation_choices=len(attempted),
            public_posts=len(public),
            appraisals_with_later_retrieval_audit_match=sum(
                bool(r["later_retrieval_audit_matches"]) for r in accepted
            ),
        ),
        descriptive_strata=groups,
        accepted_appraisals=accepted,
        accepted_work=[dict(worker=a, task=t, ticks=n) for (a, t), n in sorted(work.items())],
        raw_allocation_choices=attempted,
        local_choices=local,
        agent_state_trajectories=trajectories,
        public_posts=public,
        limits=[
            "Observational strata confound actor, timing, conversation and history; "
            "no causal coefficients.",
            "Relation deltas are bookkeeping, not human measurement accuracy.",
            "Missing prior relation score is not zero: _relations suppresses abs(value) < 0.1.",
            "No full-chain validation without accepted allocation or downstream observation.",
        ],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    folders = sorted(
        {
            p.parent
            for root in args.roots
            for p in root.rglob("requests.jsonl")
            if (p.parent / "FINAL.json").exists()
            and json.loads((p.parent / "manifest.json").read_text())["status"] == "completed"
        }
    )
    report = [audit(p) for p in folders]
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            [
                dict(run=r["run"], summary=r["summary"], strata=r["descriptive_strata"])
                for r in report
            ],
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
