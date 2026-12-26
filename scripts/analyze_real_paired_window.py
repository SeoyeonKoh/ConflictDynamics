import json
import sqlite3
from collections import Counter
from pathlib import Path

from conflict_sim.intervention_trial import uncertainty_tokens, usage_in

r = Path(".")
root = r / "runs/real-paired-v20-20261226"
result = []
for arm in ["control", "modified"]:
    p = root / "seed-1401" / arm
    ev = [
        json.loads(x)
        for x in (p / "events.jsonl").read_text().splitlines()
        if 32 <= json.loads(x)["tick"] <= 42
    ]
    req = [json.loads(x) for x in (p / "requests.jsonl").read_text().splitlines()]
    au = [json.loads(x) for x in (p / "llm_audit.jsonl").read_text().splitlines()]
    posts = {}
    for x in (p / "frames.jsonl").read_text().splitlines():
        f = json.loads(x)
        if f.get("type") == "frame" and 32 <= f.get("tick", -1) <= 42:
            for u in f.get("lines", []):
                if u["id"] != u["session"]:
                    posts[u["id"]] = {"tick": f["tick"], **u}
    work = Counter(
        (e["actor"], e["payload"].get("task"))
        for e in ev
        if e["kind"] == "action"
        and e["payload"].get("kind") == "accepted_activity"
        and e["payload"].get("activity") == "work"
    )
    conn = sqlite3.connect(f"file:{(p / 'memory.sqlite').absolute()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    apps = [
        dict(x)
        for x in conn.execute(
            "select id,agent_id,created_tick,description,valence,arousal,evidence "
            "from records where created_tick>=32 and description like 'After %' "
            "order by created_tick,id"
        )
    ]
    conn.close()
    invalid = [x for x in au if x["event"] == "validation_failure"]
    alias = []
    for q in req:
        if q.get("schema") == "GroundedAppraisals":
            payload = json.loads(q["prompt"])
            names = [a["person"] for a in json.loads(q.get("response", "{}")).get("appraisals", [])]
            if sorted(names) != sorted(payload["appraise"]):
                alias.append(
                    {
                        "observer": q["context"].get("agent"),
                        "tick": q["context"].get("tick"),
                        "validation_retry": q["context"].get("validation_retry"),
                        "expected": payload["appraise"],
                        "actual": names,
                        "same_person_alias": all(
                            n in payload["evidence_contract"]["actor_names"].values() for n in names
                        ),
                    }
                )
    d = {
        "arm": arm,
        "status": json.loads((p / "manifest.json").read_text())["status"],
        "last_committed_tick": max(e["tick"] for e in ev),
        "public_generated_common_window": list(posts.values()),
        "work_common_window": [
            dict(worker=k[0], task=k[1], ticks=n) for k, n in sorted(work.items())
        ],
        "appraisals_committed": apps,
        "validation_failures": invalid,
        "alias_replies": alias,
        "usage": usage_in(p),
        "completed_appraisal_model_calls": sum(
            q.get("schema") in ["Appraisals", "GroundedAppraisals"] for q in req
        ),
        "model_completion_counts": dict(
            Counter(x.get("model") for x in au if x["event"] == "completion")
        ),
        "tier_counts": dict(
            Counter(x.get("service_tier") for x in au if x["event"] == "completion")
        ),
    }
    result.append(d)
initial = [
    json.loads((root / "seed-1401" / a / "INITIAL.json").read_text())
    for a in ["control", "modified"]
]
invariants = {
    "checkpoint_equal": initial[0]["checkpoint"] == initial[1]["checkpoint"],
    "memory_bytes_equal": initial[0]["memory_file_sha256"] == initial[1]["memory_file_sha256"],
}
a, b = [
    json.loads((root / "seed-1401" / arm / "initial_runtime.json").read_text())
    for arm in ["control", "modified"]
]
invariants.update(
    rng_equal=a["rng"] == b["rng"],
    env_equal=a["env"] == b["env"],
    agent_states_equal=all(a["agents"][n]["state"] == b["agents"][n]["state"] for n in a["agents"]),
    memory_counters_equal=all(
        a["agents"][n]["memory"] == b["agents"][n]["memory"] for n in a["agents"]
    ),
)
assert all(invariants.values())
familyroots = [
    "factorial-night-20261224",
    "release-quality-v16-flex-20261225",
    "adaptive-v17-flex-20261225",
    "adaptive-v18-flex-20261226",
    "adaptive-v18-flex-20261226-r1",
    "adaptive-v19-flex-20261226",
    "real-paired-v20-20261226",
]
used = sum(usage_in(r / "runs" / f)["total"] for f in familyroots)
reserve = 26958 + sum(uncertainty_tokens(r / "runs" / f) for f in familyroots)
output = {
    "conclusion": "improvement_not_demonstrated_runtime_regression",
    "planned_arms": 4,
    "started_arms": 2,
    "completed_arms": 1,
    "paused_arms": 1,
    "unstarted_arms": 2,
    "failure_tick": 43,
    "matched_observation_window": [32, 42],
    "common_window_caveat": (
        "Only committed ticks through42 are compared. Modified tick43 appraisal"
        " responses are preserved separately as failure evidence. No completed "
        "matched12-tick pair."
    ),
    "invariants": invariants,
    "arms": result,
    "budget": {
        "confirmed_family_tokens": used,
        "uncertain_reserve": reserve,
        "remaining": 50000000 - used - reserve,
        "new_confirmed_tokens": usage_in(root)["total"],
        "new_uncertain_tokens": uncertainty_tokens(root),
    },
    "hypothesis_revision": [
        (
            "Evidence identity validation alone is insufficient: canonical ID "
            "output must be guaranteed at the model interface."
        ),
        (
            "New actor_names payload contains Korean display aliases; unconstrained"
            " person strings pass schema but fail exact-ID post-validation. This is"
            " a serialization contract failure, not proof the model inferred the "
            "wrong person."
        ),
        (
            "More structured context did not remove the owner/allocation "
            "prerequisite wording. A bounded validation promise did not produce "
            "validation work within the observed window."
        ),
        (
            "Free-response generated tests are needed; fixtures returning "
            "prescribed IDs masked this integration risk."
        ),
    ],
    "not_claimed": [
        "Statistically significant behavioral effects",
        "Improvement across seeds",
        "Long-run conflict formation or resolution",
        "Successful12-tick modified completion",
    ],
    "semantic_review_status": (
        "Unblinded assistant interpretation with exact-source evidence; not human calibration"
    ),
}
(root / "COMPARISON.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
(r / "docs/research/v20_real_llm_comparison.json").write_text(
    json.dumps(output, ensure_ascii=False, indent=2) + "\n"
)
lines = []
for d in result:
    lines.append("\n## " + d["arm"])
    for u in d["public_generated_common_window"]:
        lines.append(f"{u['tick']} {u['id']} {u['speaker']}: {u['text']}")
    for x in d["appraisals_committed"]:
        lines.append(f"APPRAISAL {x['created_tick']} {x['id']} {x['valence']}: {x['description']}")
(root / "review_packet.md").write_text("\n\n".join(lines) + "\n")
print(
    json.dumps(
        {
            "invariants": invariants,
            "budget": output["budget"],
            "arms": [
                dict(
                    arm=d["arm"],
                    status=d["status"],
                    posts=len(d["public_generated_common_window"]),
                    validation_failures=len(d["validation_failures"]),
                    alias_responses=len(d["alias_replies"]),
                    usage=d["usage"]["total"],
                )
                for d in result
            ],
        },
        indent=2,
    )
)
