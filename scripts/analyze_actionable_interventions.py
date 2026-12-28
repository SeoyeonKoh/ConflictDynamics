"""Free event/state comparison; no model calls and no inferred psychological labels."""

import argparse
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from conflict_sim.intervention_trial import atomic, load


def rows(path):
    if not path.exists():
        return []
    return [json.loads(s) for s in path.read_text().splitlines() if s.strip()]


def analyze(root):
    protocol = load(root / "protocol.json")
    context = load(root / "candidate_context.json")
    target = context["common_facts"]["task"]
    old = Path(protocol["control_reuse"])
    initial = load(Path(protocol["source"]) / "FINAL.json")
    focus = {"HDS-001", "HDS-002", "HDS-005", "HDS-014"}
    result = {}
    for arm in protocol["arms"]:
        folder = old if arm == "C0" else root / "branches" / arm
        events = [e for e in rows(folder / "events.jsonl") if 60 <= e.get("tick", -1) < 76]
        states = [s for s in rows(folder / "state_window.jsonl") if 60 < s["tick_exclusive"] <= 76]
        previous = initial["env"]["org"]["tasks"][target]
        history = []
        for state in states:
            task = state["tasks"][target]
            changes = {
                k: {"before": previous.get(k), "after": task.get(k)}
                for k in ("owner", "due", "worked", "worked_by", "done_tick")
                if task.get(k) != previous.get(k)
            }
            if changes:
                tick = state["tick_exclusive"] - 1
                history.append(
                    dict(
                        tick=tick,
                        changes=changes,
                        same_tick_actions=[
                            e
                            for e in events
                            if e["tick"] == tick
                            and e["kind"] == "action"
                            and e["payload"].get("task") == target
                        ],
                    )
                )
            previous = task
        requests = rows(folder / "requests.jsonl")
        summaries = [
            dict(context=r.get("context"), response=r.get("response"))
            for r in requests
            if r.get("context", {}).get("call_type") == "task_summary"
            and r.get("context", {}).get("tick", -1) >= 60
        ]
        appraisals = [
            dict(context=r.get("context"), response=r.get("response"))
            for r in requests
            if r.get("context", {}).get("call_type") in ("appraise", "appraisal")
            and r.get("context", {}).get("tick", -1) >= 60
        ]
        conversations = []
        for file in folder.rglob("utterances.jsonl"):
            conversations.extend(
                u
                for u in rows(file)
                if 60 <= u.get("timestamp", -1) < 76
                and (u.get("speaker") in focus or target in u.get("text", ""))
            )
        snapshots = {s["tick_exclusive"]: s["agents"] for s in states}
        snapshots[60] = {p: a["state"] for p, a in initial["agents"].items()}
        stages = {}
        pairs = [(a, b) for a in focus for b in focus if a != b]
        for name, first, last in [
            ("meeting_before_work_change", 60, 62),
            ("after_work_change_primary", 62, 72),
            ("after_work_change_secondary", 62, 76),
        ]:
            if first not in snapshots or last not in snapshots:
                stages[name] = None
                continue
            before, after = snapshots[first], snapshots[last]

            def relation(s, a, b):
                return s[a].get("relations", {}).get(b, {}).get("relation", 0)

            stages[name] = dict(
                ticks=[first, last],
                stress_change={p: after[p]["stress"] - before[p]["stress"] for p in sorted(focus)},
                directed_relation_change={
                    a + "->" + b: relation(after, a, b) - relation(before, a, b) for a, b in pairs
                },
            )
        result[arm] = dict(
            temporal_stages=stages,
            target_state_transitions=history,
            first_target_change_tick=history[0]["tick"] if history else None,
            relevant_actions=[
                e
                for e in events
                if e["kind"]
                in ("action", "rejected", "organizational_experience", "outcome", "intervention")
                and (e.get("actor") in focus or target in json.dumps(e))
            ],
            actual_dialogue=conversations,
            appraisal_responses=appraisals,
            task_completion_accounts=summaries,
            treatment=load(root / "branches" / arm / "treatment.json", {}),
            observed_end_tick_exclusive=max((s["tick_exclusive"] for s in states), default=60),
        )
    atomic(root / "CAUSAL_TRACES.json", result)
    report = load(root / "RESULTS.json")
    control = next(r for r in report["runs"] if r["arm"] == "C0")
    contrasts = {}
    for run in report["runs"]:
        if run["arm"] == "C0":
            continue
        contrasts[run["arm"]] = {}
        for horizon in ("primary", "secondary"):
            a, b = run.get(horizon), control.get(horizon)
            if not a or not b:
                contrasts[run["arm"]][horizon] = None
                continue
            contrasts[run["arm"]][horizon] = dict(
                descriptive_only=True,
                target=a["target_task"],
                relation_mean_delta_vs_historical_control=a["relation_mean_change"]
                - b["relation_mean_change"],
                stress_change_vs_historical_control={
                    p: a["stress_change_by_person"][p] - b["stress_change_by_person"][p]
                    for p in a["stress_change_by_person"]
                },
                work_tick_shift_vs_historical_control={
                    p: a["actual_worker_ticks"][p] - b["actual_worker_ticks"][p]
                    for p in a["actual_worker_ticks"]
                },
                other_task_work_ticks={
                    p: sum(n for t, n in a["queue_work_by_actor"][p].items() if t != target)
                    for p in a["queue_work_by_actor"]
                },
            )
    atomic(root / "DESCRIPTIVE_CONTRASTS.json", contrasts)
    lines = [
        "# 실제 업무 변화와 반응의 추적",
        "",
        "단일 체크포인트의 기술적·기술통계 비교다. "
        "C0는 기존 궤적이며 인과효과나 인간 심리 타당성을 확정하지 않는다.",
        "",
    ]
    for arm in protocol["arms"]:
        row = next(r for r in report["runs"] if r["arm"] == arm)
        record = result[arm]
        lines += [
            f"## {arm}",
            "",
            f"관찰 종료: {record['observed_end_tick_exclusive']} / "
            f"첫 대상 업무 변화: {record['first_target_change_tick']}",
            "주요 시점: " + json.dumps(row.get("primary"), ensure_ascii=False),
            "처치 반영: "
            + json.dumps(record["treatment"].get("implementation", {}), ensure_ascii=False),
            "평가 기회: "
            + json.dumps([r["context"] for r in record["appraisal_responses"]], ensure_ascii=False),
            "",
        ]
    (root / "CAUSAL_READOUT.md").write_text("\n".join(lines) + "\n")
    print(
        json.dumps(
            {
                a: dict(
                    first_change=r["first_target_change_tick"],
                    end=r["observed_end_tick_exclusive"],
                    target_changes=len(r["target_state_transitions"]),
                )
                for a, r in result.items()
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    if args.watch:
        deadline = datetime.fromisoformat(
            load(args.root / "protocol.json")["deadline_kst"]
        ) + timedelta(minutes=20)
        while not (args.root / "STATUS.json").exists() and datetime.now(deadline.tzinfo) < deadline:
            time.sleep(15)
    analyze(args.root)
