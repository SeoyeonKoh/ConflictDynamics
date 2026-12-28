"""Offline wire rendering and approval plan; never constructs a network client."""

import argparse
import json
import statistics
import tempfile
from collections import Counter
from copy import deepcopy
from pathlib import Path

from audit_actionable_candidates import build_loop
from run_autonomous_interventions import family_usage, safe_rows
from validate_intervention_redesign import SOURCE, STUDY, catalog, fingerprint

from conflict_sim.intervention_redesign import PARTICIPANTS, VOTERS, Choice, Contract, install
from conflict_sim.intervention_trial import atomic
from conflict_sim.llm import strict_schema
from conflict_sim.models import Config, Outcome, Utterance


class Captured(BaseException):
    """Stop before inference, outside agent response-validation retry handlers."""


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    before = fingerprint()
    cfg = Config.model_validate(json.loads((STUDY / "resolved_config.json").read_text()))
    state = json.loads((SOURCE / "FINAL.json").read_text())
    options = catalog(cfg, state)
    rows, skipped = [], []
    phase = {}

    class Sink:
        def complete(self, **kw):
            schema = kw.pop("schema", None)
            rows.append(
                phase.copy()
                | kw
                | dict(
                    response_schema=strict_schema(schema) if schema else None,
                    service_tier="flex",
                    max_retries=0,
                    scope="Native rendered template with synthetic no-inference probe context",
                )
            )
            raise Captured()

        def embed(self, texts):
            # Only render prompts. This is NOT a memory or behavioral validation.
            return [[0.0] * 1536 for _ in texts]

    with tempfile.TemporaryDirectory(prefix="v25-wire-") as tmp:
        for arm in ("T1", "T2", "T3"):
            folder = Path(tmp) / arm
            folder.mkdir()
            w = build_loop(SOURCE, folder, cfg, deepcopy(state))
            try:
                w.tick_now = 62
                for a in w.agents:
                    a.llm = Sink()
                c = Contract(w, arm, folder, options, "bounded_HDS-014")
                c.decide(
                    {
                        p: dict(
                            choice="keep_current",
                            candidate_id=None,
                            modified_solution=None,
                            reason="Synthetic dissent probe",
                        )
                        for p in VOTERS
                    },
                    62,
                )
                c.expose_to_judgments()
                sid = c.open_meeting(60)
                session = w.live[sid]
                thread = session.thread
                thread.add(
                    Utterance(
                        id="probe-public-statement",
                        speaker="HDS-002",
                        text="I have an existing queue and request clarification.",
                        reply_to=thread.utterances[0].id,
                        timestamp=61,
                    )
                )
                for pid in PARTICIPANTS:
                    a = w.agent(pid)
                    view = w._view(a, 62, 1, "closing", with_inbox=True)
                    probes = {
                        "act": lambda: a.act(view, 62),
                        "plan": lambda: a.plan_day(view, 62, "Rendering probe only"),
                        "speech": lambda: a._speak_once(
                            thread, None, session.instructions.speak, seen=0
                        ),
                        "appraise": lambda: a.appraise(
                            thread, Outcome(session_id=sid, public=True), 62
                        ),
                        "choice": lambda: a._ask(
                            "Choose keep_current, a supplied candidate, "
                            "or a complete modification.",
                            a._base_payload() | dict(candidates=options, record=c.view()),
                            Choice,
                            "intervention rendering probe",
                        ),
                    }
                    for kind, fn in probes.items():
                        phase.update(arm=arm, actor=pid, call_type=kind, tick=62)
                        try:
                            fn()
                            skipped.append(phase.copy() | dict(reason="No request needed"))
                        except Captured:
                            pass
                        except Exception as exc:
                            skipped.append(
                                phase.copy() | dict(error=type(exc).__name__, detail=str(exc)[:200])
                            )
            finally:
                w.close()
                w.writer.close()
        # Render the exact installed formal-choice path separately from schema probes.
        for arm in ("T1", "T2", "T3"):
            for stage in ("native_initial_choice", "native_review_choice"):
                folder = Path(tmp) / (arm + stage)
                folder.mkdir()
                w = build_loop(SOURCE, folder, cfg, deepcopy(state))
                try:
                    w.tick_now = 62
                    for a in w.agents:
                        a.llm = Sink()
                    c = install(w, arm, folder, options, "bounded_HDS-014")
                    c.open_meeting(60)
                    if stage == "native_review_choice":
                        c.decide(
                            {
                                p: dict(
                                    choice="keep_current",
                                    candidate_id=None,
                                    modified_solution=None,
                                    reason="Synthetic dissent probe",
                                )
                                for p in VOTERS
                            },
                            62,
                        )
                        w.tick_now = 69
                    phase.update(arm=arm, actor=VOTERS[0], call_type=stage, tick=w.tick_now)
                    try:
                        w.before_tick()
                    except Captured:
                        pass
                finally:
                    w.close()
                    w.writer.close()
    for row in rows:
        assert row["prompt"].count("Received formal intervention record") == (
            0 if row["call_type"] == "native_initial_choice" else 1
        )
    with (output / "RENDERED_REQUESTS.jsonl").open("w") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    old = [
        r
        for p in (STUDY / "branches").rglob("llm_audit.jsonl")
        for r in safe_rows(p)
        if r.get("event") == "completion"
    ]
    usage = json.loads((STUDY / "COST_DIAGNOSTICS.json").read_text())
    family = family_usage()
    chars = [len(r["system"]) + len(r["prompt"]) for r in rows]
    summary = dict(
        actual_api_calls=0,
        baseline_ticks_run=0,
        frozen_inputs_unchanged=before == fingerprint(),
        fingerprints=before,
        captured=len(rows),
        skipped=skipped,
        captured_types=dict(Counter(r["call_type"] for r in rows)),
        max_system_plus_prompt_chars=max(chars),
        max_input_chars=cfg.max_input_chars,
        all_rendered_prompts_fit=max(chars) <= cfg.max_input_chars,
        prompt_scope="Actual native renderers; synthetic dissent and zero query embeddings. "
        "Not a prediction of future LLM prompts or behavior. Formal choice is a schema probe.",
        family_budget=family,
        v24_reference=usage,
        historical_completion_mean_tokens=statistics.mean(r["total_tokens"] for r in old),
        launch_status="NO_GO_PENDING_BUDGET_AND_EMBEDDING_SCOPE_APPROVAL",
        plan=dict(
            new_arms=["T1", "T2", "T3"],
            repeats=1,
            start=60,
            primary_end_exclusive=72,
            end_exclusive=76,
            historical_C0_only=True,
            expected_tokens=[2600000, 3500000],
            proposed_token_cap=4000000,
            completion_cap=450,
            embedding_cap=180,
            http_cap=1000,
            wall_seconds=10800,
            request_timeout_seconds=900,
            expected_wall_minutes=[45, 120],
            destination="api.openai.com",
            completion_model=cfg.model_decide,
            embedding_model=cfg.model_embed,
            flex=True,
            fallback=False,
            strict_flex_embedding_cache_miss="stop before dispatch",
            minimum_additional_family_headroom=max(0, 4000000 - family["remaining"]),
            expected_usd_range=[0.10, 0.35],
            conservative_usd_ceiling=1.00,
            cost_scope="Estimate, not account balance. Embedding cache misses require "
            "separate permission for standard embeddings; no completion fallback.",
        ),
    )
    atomic(output / "PREFLIGHT.json", summary)
    assert summary["frozen_inputs_unchanged"] and summary["all_rendered_prompts_fit"]
    assert not any("error" in x for x in skipped), skipped
    print(
        json.dumps(
            {
                k: summary[k]
                for k in (
                    "captured",
                    "captured_types",
                    "skipped",
                    "max_system_plus_prompt_chars",
                    "family_budget",
                    "launch_status",
                )
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
