"""Observed work facts: factual grounding, never a prescribed relationship judgment."""

import re


def evidence(agent):
    rows = agent._task_receipts.values()
    # Keep costly exchanges visible even when newer routine documents exist.
    return sorted(rows, key=lambda r: (bool(r.get("rejections")), r["tick"]), reverse=True)[:10]


def speech_error(agent, text):
    if agent.config.person_attribution_context:
        if error := role_claim_error(agent, text):
            return error
    if agent.config.cost_attribution_grounding:
        if error := cost_claim_error(agent, text):
            return error
    for rule in agent.config.workflow_speech_rules:
        row = agent._task_receipts.get(rule.task)
        if row is None:
            continue
        applies = (
            rule.condition == "receipt"
            or (
                rule.condition == "review_decision"
                and (row.get("rejections") or row.get("approved_by"))
            )
            or (rule.condition == "document" and row.get("document_available"))
            or (rule.condition == "revision_work" and row.get("actual_revision_work_ticks", 0) > 0)
        )
        if applies and re.search(rule.pattern, text, re.I | re.S):
            return (
                f"Factual inconsistency with your received workflow record for {rule.task}: "
                f"status={row['lifecycle']}; return_count={len(row.get('rejections', []))}; "
                f"actual_revision_work_ticks={row.get('actual_revision_work_ticks', 0)}. "
                "Keep work performed separate from staffing changes. Correct only the factual "
                "claim; your opinion, disagreement, tone and next action remain your choice."
            )
    return None


def bias_context(agent):
    spec = agent.config.cognitive_bias.get(agent.name)
    if spec is None:
        return None
    # Only personally borne, observed costs activate the tendency. No invented grievances.
    own = [r for r in agent._task_receipts.values() if r.get("owner") == agent.name]
    returns = sum(len(r.get("rejections", [])) for r in own)
    ticks = (
        sum(
            r.get("actual_revision_work_by", {}).get(agent.name, 0)
            for r in agent._task_receipts.values()
        )
        if agent.config.cost_attribution_grounding
        else sum(r.get("actual_revision_work_ticks", 0) for r in own)
    )
    exposure = (
        min(1.0, ticks / spec.minimum_actual_revision_ticks)
        if returns >= spec.minimum_returns
        else 0.0
    )
    observed = list(agent._experienced_events.values()) if spec.observed_pressure_enabled else []
    # Different descriptions of one task cost share a source key; never add them twice.
    groups = {}
    for event in observed:
        key = event["source_key"]
        groups[key] = max(groups.get(key, 0), event["exposure_units"])
    observed_exposure = min(1.0, sum(groups.values()) / spec.exposure_units_for_full)
    exposure = max(exposure, observed_exposure)
    activation = spec.initial_activation + (1 - spec.initial_activation) * exposure
    active = activation > 0
    costly = [r for r in own if r.get("rejections")]
    fulfilled = bool(costly) and all(
        r["lifecycle"] == "done" and r.get("approved_by") in {x.get("by") for x in r["rejections"]}
        for r in costly
    )
    multiplier = activation * (spec.fulfillment_multiplier if fulfilled else 1.0)
    return {
        "observed_event_ids": [e["id"] for e in observed],
        "observed_exposure": observed_exposure,
        "active": active,
        "activation": activation,
        "cost_exposure": exposure,
        "initial_trait_activation": spec.initial_activation,
        "personally_received_returns": returns,
        "personally_borne_revision_ticks": ticks,
        "peer_fulfillment_observed": fulfilled,
        "hostile_attribution_weight": spec.hostile_attribution * multiplier,
        "confirmation_weight": spec.confirmation * multiplier,
        "self_protection_weight": spec.self_protection * multiplier,
        "parameter_status": "scenario knobs, not empirically calibrated psychological scores",
        "interpretation_guidance": (
            "When active, under ambiguity you tend to interpret repeated requests as shifting "
            "responsibility or discounting your effort, attend more to confirming episodes, and "
            "defend your own team contribution. These are fallible interpretations, not new facts. "
            "Facts and counterevidence remain available; actual follow-through can revise your "
            "view. Approval, refusal, neutrality and cooperation remain possible. Choose your "
            "own words and appraisal; no grievance, emotion or ending is required."
        ),
    }


def cost_claim_error(agent, text):
    """Check explicit numeric self-cost and named return claims; never infer sentiment."""
    if agent.config.decision_scope_grounding:
        if error := current_scope_error(agent, text):
            return error
    rows = list(agent._task_receipts.values())
    complete = [
        r
        for r in rows
        if "actual_revision_work_by" in r
        and sum(r["actual_revision_work_by"].values()) == r.get("actual_revision_work_ticks", 0)
    ]
    if not complete:
        return None
    personal = sum(r["actual_revision_work_by"].get(agent.name, 0) for r in complete)
    patterns = (
        r"\bI(?:['’]ve| have)?\s+(?:already\s+)?(?:spent|used|logged)"
        r"\s+(\d+)\s+revision\s+(?:ticks|blocks)",
        r"\bmy (?:review|revision)\s+(?:has\s+)?(?:already\s+)?(?:taken|used|cost)"
        r"\s+(\d+)\s+revision\s+ticks",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match and int(match[1]) > personal:
            return (
                f"Your received records show {personal} actual revision ticks performed by you. "
                "Do not describe another worker's revision time as your personal work. "
                "Keep any disagreement or opinion; correct only the factual cost attribution."
            )
    for row in complete:
        if row["task"] == "X-plan-rework" and not row.get("rejections"):
            if re.search(
                r"(?:returned (?:the |my |our )?responsibility.options draft|"
                r"(?:the )?returned responsibility.options draft)",
                text,
                re.I,
            ):
                return (
                    "The observed responsibility-options task has zero actual returns. "
                    "Preparation/adaptation work is not return-induced revision. "
                    "Correct only this factual claim; tone and judgment remain your choice."
                )
    return None


def current_scope_error(agent, text):
    own = [
        r
        for r in agent._task_receipts.values()
        if (r.get("activation") or {}).get("by") == agent.name
        and (r.get("activation") or {}).get("choice") == "defer_for_evidence"
    ]
    if own:
        latest = max(own, key=lambda r: r["activation"].get("cycle", -1))
        if latest.get("completed") is False and re.search(
            r"deferred again and completed|completed (?:the )?second.{0,35}clarification",
            text,
            re.I,
        ):
            return f"Latest clarification {latest['task']} is pending as of tick{latest.get('status_as_of_tick')}; an earlier round's completion is not this round. Correct only the factual completion claim."  # noqa: E501
    numbers = {
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
        "six": 6,
        "seven": 7,
        "eight": 8,
        "nine": 9,
        "ten": 10,
    }
    m = re.search(
        r"\b(Engineering|Planning) has spent (\d+|one|two|three|four|five|six|seven|eight|nine|ten) (?:team )?ticks on (?:the|my|our) (?:[a-z-]+ )?package",  # noqa: E501
        text,
        re.I,
    )
    if m:
        count = int(m[2]) if m[2].isdigit() else numbers[m[2].lower()]
        department = "Software Engineering" if m[1].lower() == "engineering" else "Product Strategy"
        people = {a.name for a in agent.config.agents if a.department == department}
        known = [
            r
            for r in agent._task_receipts.values()
            if r["task"].startswith("X-")
            and r.get("owner") in people
            and r.get("accepted_work_ticks") is not None
        ]
        totals = [
            sum(v for p, v in r.get("actual_work_by", {}).items() if p in people) for r in known
        ]
        if known and count not in totals:
            return "No received package record for that team has the claimed elapsed ticks. Name the exact task/round and use accepted_work_ticks, not an older threshold event or effort estimate. Preserve opinions."  # noqa: E501
    return None


def role_context(agent):
    """Public remits and received records, without inferred motives or private queues."""
    records = []
    for r in agent._task_receipts.values():
        activation = r.get("activation") or {}
        if activation or r.get("rejections") or r.get("allocation_history"):
            records.append(
                {
                    "task": r["task"],
                    "as_of_tick": r.get("status_as_of_tick", r.get("tick")),
                    "operational_decision_by": activation.get("by"),
                    **(
                        {"allocation_history": r["allocation_history"]}
                        if r.get("allocation_history")
                        else {}
                    ),
                    "assigned_worker": r.get("owner"),
                    "actual_work_by": r.get("actual_work_by", {}),
                    "correction_requested_by": [x["by"] for x in r.get("rejections", [])],
                    "actual_revision_work_by": r.get("actual_revision_work_by", {}),
                }
            )
    result = {
        "you_are": agent.name,
        "local_operational_decision_owners": {"Planning": "HDS-002", "Engineering": "HDS-005"},
        "cross_team_allocation_authority": "HDS-001",
        "distinction": "Choosing your next assigned task is not choosing your team's position. "
        "A requester/reviewer is not necessarily the worker. Own-queue retention "
        "and bounded preparation are local lead decisions; they are not launch approval.",
        "received_actor_records": records[-10:],
    }
    if agent.config.operational_decision_context:
        result["decision_table"] = [
            {
                "action_type": "local_position_or_preparation",
                "authority_owner": lead,
                "needed_inputs": [
                    "own queue and a bounded proposal or specific missing local fact"
                ],
                "owner_status": "proposed worker is not an accepted cross-team allocation",
                "approval_scope": "does not establish launch readiness",
            }
            for lead in ("HDS-002", "HDS-005")
        ] + [
            {
                "action_type": "cross_team_allocation",
                "authority_owner": "HDS-001",
                "needed_inputs": ["proposed worker", "effort", "affected current work"],
                "owner_status": "candidate before allocation; acceptance requires a real decision",
            },
            {
                "action_type": "launch_readiness",
                "authority_owner": "HDS-001",
                "needed_inputs": [
                    "measured evidence",
                    "accepted coverage",
                    "customer agreement where required",
                ],
                "approval_scope": "proposal approval alone is insufficient",
            },
        ]
        result["received_decisions"] = sorted(
            agent._decision_records.values(), key=lambda r: r["tick"]
        )
        result["record_boundary"] = (
            "A recorded retain/defer/offer is already a LOCAL decision as of its tick. "
            "It may be reconsidered. A proposal is not execution; propose a worker and "
            "displaced work without inventing their acceptance. Private queues are not inferred."
        )
        if agent.config.integrated_operational_context:
            result["execution_contract"] = (
                "A promise or proposal does not activate operational work. Only a recorded "
                "local choice or accepted environment action changes execution. The second "
                "local choice is available at the recorded recheck opportunity even if its "
                "previous response task remains open. Retaining or deferring is valid; distinguish "
                "intended next action from the current recorded choice and actual work."
            )
        result["received_artifacts"] = [
            {k: r.get(k) for k in ("task", "artifact_type", "approval_scope", "status_as_of_tick")}
            for r in agent._task_receipts.values()
            if r.get("artifact_type")
        ]
    return result


def role_claim_error(agent, text):
    rows = [r for r in agent._task_receipts.values() if r.get("activation")]
    if not rows:
        return None
    own_choices = [r for r in rows if r["activation"]["by"] == agent.name]
    if not own_choices and re.search(
        r"\bmy local choice\b|\bmy request created.{0,45}clarification", text, re.I
    ):
        return (
            "No received operational-choice record identifies you as the decision maker. "
            "Report the actual lead who chose, yourself as worker only where recorded, and your "
            "own next task separately. Correct only role attribution; keep your stance and tone."
        )
    return None
