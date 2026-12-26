"""Small recorded-context measurement probe, not a behavioral simulation or blind judge.

Same four actual v22 appraisal requests; independently vary a declared incremental
category contract and a social interpretation history bundle. Never update run states.
"""

import argparse
import copy
import hashlib
import json
import os
import random
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from run_executable_allocation_window import RecordingGuard

from conflict_sim.agent.grounding import reply_schema
from conflict_sim.intervention_trial import (
    SharedBudget,
    atomic,
    digest,
    uncertainty_tokens,
    usage_in,
)
from conflict_sim.llm import attach_stop, make_backend
from conflict_sim.models import Config
from conflict_sim.nightly import family_budget
from conflict_sim.usage_audit import audit_context

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "runs/executable-v22-20261227/seed-1401/modified"
CAP = 250000
CONTRACT = """
Measurement contract for the SAME incremental valence already requested:
new_effect_type identifies the NEW interpersonal effect asserted in your reason.
none means no new interpersonal benefit, harm or trust update, so its incremental
valence is 0; arousal remains independent. If you judge an actual new effect, choose
its matching category and explain what newly changed, including a genuinely helpful
new acknowledgment or information. A promise is not performed_help: reserve the latter
for an already performed helpful act evidenced by the supplied records or speech.
Positive, neutral and negative judgments remain possible; there is no desired frequency
or desired conflict. A legitimate constraint or cost need not imply ill intent.
Do not change a score merely to change its sign or invent events to justify it.
"""


def cases():
    qs = [json.loads(s) for s in (SOURCE / "requests.jsonl").read_text().splitlines()]
    indices = [24, 38, 47, 82]
    result = []
    for i in indices:
        q = qs[i]
        if q.get("schema") != "GroundedAppraisals":
            raise ValueError("Frozen source changed")
        result.append(
            dict(
                source_index=i,
                context=q["context"],
                system=q["system"],
                payload=json.loads(q["prompt"]),
                original_response=json.loads(q["response"]),
            )
        )
    return result


def variant(case, clarified, history):
    payload = copy.deepcopy(case["payload"])
    if not history:
        # Only this declared bundle is ablated. Received work/cost/operational facts stay fixed.
        payload["private_memory"] = []
        payload["prior_directed_relationships"] = {}
        payload["evidence_contract"]["prior_appraisals"] = []
    return case["system"] + (CONTRACT if clarified else ""), payload


def fixed_facts(payload):
    data = copy.deepcopy(payload)
    for k in ["private_memory", "prior_directed_relationships"]:
        data.pop(k, None)
    data["evidence_contract"].pop("prior_appraisals", None)
    return data


def design():
    tasks = [
        dict(case=i, clarified=c, history=h, repeat=r)
        for i in range(4)
        for c in [False, True]
        for h in [False, True]
        for r in range(2)
    ]
    random.Random(220127).shuffle(tasks)
    return tasks


def check_response(response, payload):
    issues = []
    if sorted(a.person for a in response.appraisals) != sorted(payload["appraise"]):
        issues.append("not_every_supplied_person_exactly_once")
    utterances = {u["id"]: u for u in payload["conversation"]}
    prior = {r["id"]: r for r in payload["evidence_contract"]["prior_appraisals"]}
    receipts = {r["task"]: r for r in payload["evidence_contract"]["received_task_records"]}
    for a in response.appraisals:
        if any(
            uid not in utterances or utterances[uid]["speaker"] != a.person
            for uid in a.evidence_ids
        ):
            issues.append("unsupplied_or_wrong_actor_speech")
        if a.previously_credited_memory_id is not None:
            p = prior.get(a.previously_credited_memory_id)
            if p is None or a.person not in p["subjects"]:
                issues.append("unsupplied_prior_credit")
        for ref in a.task_evidence:
            r = receipts.get(ref.task_id)
            if (
                r is None
                or r.get("status_as_of_tick", r.get("tick")) != ref.as_of_tick
                or r.get("actual_work_by", {}).get(ref.affected_worker, 0) <= 0
            ):
                issues.append("unsupported_worker_cost_reference")
    return sorted(set(issues))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    root = args.output.absolute()
    if root.exists():
        raise ValueError("Fresh output root required; no paid auto-resume")
    source_cfg = Config.model_validate(json.loads((SOURCE / "resolved_config.json").read_text()))
    if source_cfg.model_decide != "gpt-6-luna" or source_cfg.model_speak != "gpt-6-luna":
        raise ValueError("Source model differs from the fixed approved model")
    cs = cases()
    for case in cs:
        original = fixed_facts(case["payload"])
        for c in [False, True]:
            for h in [False, True]:
                system, p = variant(case, c, h)
                assert fixed_facts(p) == original
                assert p["conversation"] == case["payload"]["conversation"]
    actual_v22 = usage_in(REPO / "runs/executable-v22-20261227")["total"]
    reserve = uncertainty_tokens(REPO / "runs/executable-v22-20261227")
    if actual_v22 + reserve + CAP > 1000000:
        raise ValueError("Original v22 plus this probe would exceed its one-million ceiling")
    pr = dict(
        type="recorded_context_2x2_measurement_probe",
        source=str(SOURCE.relative_to(REPO)),
        source_requests_sha256=hashlib.sha256((SOURCE / "requests.jsonl").read_bytes()).hexdigest(),
        cases=[
            dict(
                index=c["source_index"],
                agent=c["context"]["agent"],
                tick=c["context"]["tick"],
                payload_sha256=digest(c["payload"]),
                system_sha256=digest(c["system"]),
            )
            for c in cs
        ],
        order=design(),
        calls=32,
        cap=CAP,
        combined_v22_cap=1000000,
        v22_used_before_probe=actual_v22,
        model="gpt-6-luna",
        endpoint="api.openai.com",
        flex=True,
        flex_fallback=False,
        history_factor=(
            "private reflections + prior directed relationship + "
            "prior appraisal bundle, not all memory"
        ),
        criterion_factor=(
            "original incremental instruction vs explicit none/performed-help category contract"
        ),
        transmission=(
            "Existing virtual personas, generated dialogue, received task/cost/decision "
            "facts and optional generated interpretation-history bundle; fixed calibration "
            "instructions and response schema. No credentials or repository source files "
            "in payload."
        ),
        predefined_measures=[
            "invalid_identity_or_evidence",
            "none_nonzero_consistency",
            "effect_category_relabeling",
            "valence_shift_with_fixed_utterances_and_facts",
            "within_case_repeat_disagreement",
            "history_bundle_sensitivity",
        ],
        success_rule=(
            "Contract coherence is a measurement property, not evidence that neutral "
            "or negative outcomes are more human-valid. Do not seek more conflict or "
            "lower scores."
        ),
        limitations=[
            "Four purposive contexts and two repeats do not establish population effects.",
            "Ablation identifies this history bundle, not independent components of memory.",
            "One fixed model cannot isolate model-intrinsic tendencies or human validity.",
            "No original simulation state updates; no post-fix behavioral claim.",
        ],
    )
    if not args.execute:
        print(json.dumps(pr, ensure_ascii=False, indent=2))
        return
    if os.environ.get("ALLOW_PAID_API_EXPERIMENTS") != "1":
        raise PermissionError("Paid probe not authorized by environment")
    root.mkdir(parents=True)
    parent = REPO / "runs/factorial-night-20261224"
    plan = dict(
        budget_parent=str(parent),
        approved_family_token_cap=50000000,
        aggregate_token_cap=CAP,
        revision="v22_recorded_appraisal_factors",
        external_v17_reserve=26958,
    )
    atomic(root / "plan.json", plan)
    atomic(root / "protocol.json", pr)
    cfg = Config.model_validate(
        json.loads((SOURCE / "resolved_config.json").read_text())
    ).model_copy(
        update={"backend": "openai", "max_total_tokens": CAP, "flex": True, "flex_fallback": False}
    )
    budget = SharedBudget(root, CAP, CAP, empty_response_attempts=1)
    stop = threading.Event()
    timer = threading.Timer(30 * 60, stop.set)
    timer.daemon = True
    timer.start()
    results = []
    with family_budget(
        root, SimpleNamespace(**(plan | {"approved_family_token_cap": 50000000 - 26958}))
    ):
        raw = make_backend(cfg, REPO / ".env", audit_path=root / "llm_audit.jsonl")
        if urlparse(str(raw.client.base_url)).hostname != "api.openai.com":
            raise ValueError("Unapproved API hostname")
        attach_stop(raw, stop)
        backend = RecordingGuard(budget.wrap(raw, cfg, root), root / "requests.jsonl")
        for number, t in enumerate(pr["order"]):
            if stop.is_set():
                break
            case = cs[t["case"]]
            system, payload = variant(case, t["clarified"], t["history"])
            try:
                with audit_context(
                    agent=case["context"]["agent"],
                    tick=case["context"]["tick"],
                    call_type="recorded_appraisal_factor_probe",
                    case=t["case"],
                    clarified=t["clarified"],
                    history=t["history"],
                    repeat=t["repeat"],
                ):
                    reply = backend.complete(
                        system=system,
                        prompt=json.dumps(payload, ensure_ascii=False),
                        model=cfg.model_decide,
                        temperature=cfg.temperature,
                        json_mode=True,
                        schema=reply_schema(payload["appraise"]),
                    )
                try:
                    response = reply_schema(payload["appraise"]).model_validate_json(reply)
                    issues = check_response(response, payload)
                    entry = dict(
                        **t,
                        status="response",
                        issues=issues,
                        appraisals=response.model_dump()["appraisals"],
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    entry = dict(**t, status="invalid_response", error_type=type(exc).__name__)
                results.append(entry)
                atomic(root / "results.json", results)
                print(
                    json.dumps(
                        dict(
                            completed=number + 1,
                            total=32,
                            case=t["case"],
                            status=entry["status"],
                            used_tokens=usage_in(root)["total"],
                        )
                    ),
                    flush=True,
                )
            except Exception as exc:
                atomic(
                    root / "STATUS.json",
                    dict(
                        status="stopped",
                        completed=len(results),
                        error_type=type(exc).__name__,
                        usage=usage_in(root),
                    ),
                )
                raise
    timer.cancel()
    atomic(
        root / "STATUS.json",
        dict(
            status="completed" if len(results) == 32 else "stopped",
            completed=len(results),
            usage=usage_in(root),
        ),
    )


if __name__ == "__main__":
    main()
