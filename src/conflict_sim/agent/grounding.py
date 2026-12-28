"""Validate factual evidence identity, never the observer's sentiment or interpretation."""

from typing import Literal

from pydantic import create_model

from ..models import GroundedAppraisal, GroundedAppraisals


def reply_schema(people):
    """Constrain wire identity before generation; labels never replace canonical IDs."""
    item = create_model(
        "GroundedAppraisal", __base__=GroundedAppraisal, person=(Literal[tuple(people)], ...)
    )
    return create_model(
        "GroundedAppraisals", __base__=GroundedAppraisals, appraisals=(list[item], ...)
    )


INSTRUCTIONS = """
person must be an exact canonical ID from appraise, never a display name.
For each appraisal, evidence_ids must cite one or more supplied generated utterance IDs
spoken by that person. Agenda and administrative text are context, never their conduct.
Keep the assessed actor distinct from other people named in their words. task_evidence
may be empty; when claiming worker costs, cite only a received task_id, affected_worker
and its as_of_tick. Assignment alone is not evidence of work performed. new_effect_type
is none/new_information/promise/performed_help/pressure/acknowledgment/other.
previously_credited_memory_id is null or a supplied prior appraisal ID for this same person.
Use prior records to distinguish repetition from a new effect. Evidence identity is checked;
all score directions and reasoned disagreement remain possible. Do not invent evidence.
"""


def context(agent, people, tick):
    return {
        "observer": agent.name,
        "as_of_tick": tick,
        "actor_names": {p: agent._dir.who(p) for p in people},
        "received_task_records": sorted(
            agent._task_receipts.values(), key=lambda r: r.get("tick", 0)
        )[-12:],
        "prior_appraisals": [
            {
                "id": r.id,
                "tick": r.created_tick,
                "subjects": r.subjects,
                "reason": r.description,
                "evidence_ids": r.evidence,
                "valence": r.valence,
            }
            for r in agent.memory.records
            if r.description.startswith("After ")
            and r.created_tick <= tick
            and any(p in r.subjects for p in people)
        ][-12:],
    }


def validate(agent, reply, lines, tick):
    utterances = {
        u.id: u for u in lines if u.source_kind in {"generated_speech", "intervention_statement"}
    }
    supplied = context(agent, [a.person for a in reply.appraisals], tick)
    prior = {r["id"]: r for r in supplied["prior_appraisals"]}
    tasks = {r["task"]: r for r in supplied["received_task_records"]}
    for a in reply.appraisals:
        for uid in a.evidence_ids:
            u = utterances.get(uid)
            if u is None or u.speaker != a.person or u.timestamp > tick:
                raise ValueError(f"{uid} is not supplied speech by {a.person} as of {tick}")
        for ref in a.task_evidence:
            r = tasks.get(ref.task_id)
            if r is None or r.get("status_as_of_tick", r.get("tick")) != ref.as_of_tick:
                raise ValueError("Task evidence must identify a received record and its exact time")
            if (
                ref.as_of_tick > tick
                or r.get("actual_work_by", {}).get(ref.affected_worker, 0) <= 0
            ):
                raise ValueError("Worker evidence must identify an actual performer, not an owner")
        if a.previously_credited_memory_id is not None:
            r = prior.get(a.previously_credited_memory_id)
            if r is None or a.person not in r["subjects"]:
                raise ValueError("Prior credit must cite a supplied appraisal of the same person")
