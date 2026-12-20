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
