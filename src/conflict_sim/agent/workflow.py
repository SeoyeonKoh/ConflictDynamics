"""Observed work facts: factual grounding, never a prescribed relationship judgment."""
import re


def evidence(agent):
    rows = agent._task_receipts.values()
    # Keep costly exchanges visible even when newer routine documents exist.
    return sorted(rows, key=lambda r: (bool(r.get('rejections')), r['tick']), reverse=True)[:10]


def speech_error(agent, text):
    for rule in agent.config.workflow_speech_rules:
        row = agent._task_receipts.get(rule.task)
        if row is None:
            continue
        applies = (rule.condition == 'receipt'
                   or (rule.condition == 'review_decision' and (row.get('rejections') or row.get('approved_by')))
                   or (rule.condition == 'document' and row.get('document_available'))
                   or (rule.condition == 'revision_work' and row.get('actual_revision_work_ticks', 0) > 0))
        if applies and re.search(rule.pattern, text, re.I | re.S):
            return (f"Factual inconsistency with your received workflow record for {rule.task}: "
                    f"status={row['lifecycle']}; return_count={len(row.get('rejections', []))}; "
                    f"actual_revision_work_ticks={row.get('actual_revision_work_ticks', 0)}. "
                    "Keep work performed separate from staffing changes. Correct only the factual "
                    "claim; your opinion, disagreement, tone and next action remain your choice.")
    return None


def bias_context(agent):
    spec = agent.config.cognitive_bias.get(agent.name)
    if spec is None:
        return None
    # Only personally borne, observed costs activate the tendency. No invented grievances.
    own = [r for r in agent._task_receipts.values() if r.get('owner') == agent.name]
    returns = sum(len(r.get('rejections', [])) for r in own)
    ticks = sum(r.get('actual_revision_work_ticks', 0) for r in own)
    exposure = min(1.0, ticks / spec.minimum_actual_revision_ticks) if returns >= spec.minimum_returns else 0.0
    activation = spec.initial_activation + (1 - spec.initial_activation) * exposure
    active = activation > 0
    costly = [r for r in own if r.get('rejections')]
    fulfilled = bool(costly) and all(
        r['lifecycle'] == 'done' and r.get('approved_by') in {x.get('by') for x in r['rejections']}
        for r in costly
    )
    multiplier = activation * (spec.fulfillment_multiplier if fulfilled else 1.0)
    return {
        'active': active, 'activation': activation, 'cost_exposure': exposure,
        'initial_trait_activation': spec.initial_activation, 'personally_received_returns': returns,
        'personally_borne_revision_ticks': ticks, 'peer_fulfillment_observed': fulfilled,
        'hostile_attribution_weight': spec.hostile_attribution * multiplier,
        'confirmation_weight': spec.confirmation * multiplier,
        'self_protection_weight': spec.self_protection * multiplier,
        'parameter_status': 'scenario knobs, not empirically calibrated psychological scores',
        'interpretation_guidance': (
            'When active, under ambiguity you tend to interpret repeated requests as shifting '
            'responsibility or discounting your effort, attend more to confirming episodes, and '
            'defend your own team contribution. These are fallible interpretations, not new facts. '
            'Facts and counterevidence remain available; actual follow-through can revise your '
            'view. Approval, refusal, neutrality and cooperation remain possible. Choose your '
            'own words and appraisal; no grievance, emotion or ending is required.'
        ),
    }
