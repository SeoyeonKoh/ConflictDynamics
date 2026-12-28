"""No-network launch integration; scripted failures are not behavioral evidence."""

import importlib
import json
import threading
import time
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from openai import OpenAI

from conflict_sim.llm import OpenAIBackend
from conflict_sim.usage_audit import audit_context


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("run_v25_interventions")


def needs_v24_records(runner):
    if not (runner.STUDY / "resolved_config.json").exists():
        pytest.skip("needs the unpublished v24 run records in runs/")


def mock_raw(folder, seen):
    def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-6-luna",
                "service_tier": "flex",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "offline"},
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    client = OpenAI(
        api_key="offline-no-credential",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handle)),
    )
    return OpenAIBackend(
        client,
        flex=True,
        flex_fallback=False,
        model_embed="text-embedding-3-small",
        audit_path=folder / "llm_audit.jsonl",
    )


def test_paid_guard_and_no_scope_expansion(runner, monkeypatch, tmp_path):
    monkeypatch.delenv("ALLOW_PAID_API_EXPERIMENTS", raising=False)
    with pytest.raises(PermissionError):
        runner.worker(tmp_path)
    with pytest.raises(PermissionError):
        runner.launch(tmp_path)
    assert runner.CAP == 4000000 and runner.FAMILY_CAP == 55000000
    assert runner.LIMITS == dict(completion=450, embedding=180, http=1000)
    assert runner.APPROVAL["standard_embeddings_allowed"]
    assert not runner.APPROVAL["baseline_rerun"]


def test_wire_deadline_http_ceiling_and_no_standard_fallback(runner, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "LIMITS", dict(completion=5, embedding=5, http=1))
    seen = []
    stop = threading.Event()
    fence = runner.WireFence(tmp_path, stop, time.monotonic() + 60)
    raw = mock_raw(tmp_path, seen)
    fence.wire(raw)
    try:
        raw.complete(system="S", prompt="P", model="gpt-6-luna", temperature=0, json_mode=False)
        with pytest.raises(Exception):
            raw.complete(system="S", prompt="P", model="gpt-6-luna", temperature=0, json_mode=False)
        assert len(seen) == 1 and seen[0]["service_tier"] == "flex"
        assert stop.is_set()
        assert raw._flex_client.max_retries == 0
    finally:
        raw.client.close()


def test_prepare_identical_clones_and_reject_tampering(runner, tmp_path):
    needs_v24_records(runner)
    root = tmp_path / "trial"
    runner.prepare(root)
    assert json.loads((root / "LAUNCH_GATE.json").read_text())["passed"]
    assert not (root / "branches/C0").exists()
    cfg = json.loads((root / "branches/T2/resolved_config.json").read_text())
    cfg["temperature"] = 0.1234
    (root / "branches/T2/resolved_config.json").write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match="config differs"):
        runner.gate(root)


def test_mock_worker_continues_independent_arms_and_automatically_reports(
    runner, monkeypatch, tmp_path
):
    import audit_actionable_candidates as audit

    needs_v24_records(runner)
    root = tmp_path / "trial"
    runner.prepare(root)
    (root / "LAUNCH_INTENT.json").write_text(json.dumps(dict(deadline_unix=time.time() + 60)))
    monkeypatch.setenv("ALLOW_PAID_API_EXPERIMENTS", "1")
    monkeypatch.setattr(runner, "family_budget", lambda *args: nullcontext())
    seen = []

    def fake_run(scenario, folder, **kw):
        if folder.name == "T2":
            raise ValueError("Deliberate offline condition failure")
        cfg = kw["resolved_config"]
        assert kw["flex"] and not kw["flex_fallback"]
        raw = mock_raw(folder, seen)
        backend = kw["configure_backend"](raw, cfg, folder)
        with audit_context(
            audit_path=folder / "llm_audit.jsonl",
            agent="HDS-005",
            tick=60,
            call_type="offline_probe",
        ):
            assert (
                backend.complete(
                    system="S", prompt="P", model="gpt-6-luna", temperature=0, json_mode=False
                )
                == "offline"
            )
        w = audit.build_loop(
            runner.SOURCE, folder, cfg, deepcopy(runner.load(runner.SOURCE / "FINAL.json"))
        )
        try:
            w.on_tick = kw["on_tick"]
            kw["configure_loop"](w)
            w.before_tick()
            w.tick_now = 75  # synthetic observation only; no LLM trajectory implied
            w.on_tick(w, [], [])
        finally:
            w.close()
            w.writer.close()
        return dict(run_status="completed")

    monkeypatch.setattr(runner, "run_scenario", fake_run)
    runner.worker(root)
    result = json.loads((root / "RESULTS.json").read_text())
    status = {r["arm"]: r["status"]["status"] for r in result["runs"]}
    assert status == dict(T1="completed", T2="failed", T3="completed")
    assert len(seen) == 2
    assert (root / "FINAL_REPORT.md").exists()
    assert (root / "CAUSAL_EVIDENCE.json").exists()
    assert not (root / "branches/C0").exists()
    for arm in ("T1", "T3"):
        folder = root / "branches" / arm
        assert (folder / "recovery/next-76/manifest.json").exists()
        assert (folder / "SECONDARY.json").exists()


def test_recovery_retention_keeps_two_complete_generations(runner, tmp_path):
    for tick in (61, 62, 63):
        generation = tmp_path / "recovery" / f"next-{tick}"
        generation.mkdir(parents=True)
        (generation / "memory.sqlite").write_bytes(b"offline checker")
        (generation / "manifest.json").write_text("{}")
        (generation / "checkpoint.json").write_text("{}")
    runner.retain_recovery_memory(tmp_path)
    assert not (tmp_path / "recovery/next-61/memory.sqlite").exists()
    assert (tmp_path / "recovery/next-61/checkpoint.json").exists()
    assert (tmp_path / "recovery/next-62/memory.sqlite").exists()
    assert (tmp_path / "recovery/next-63/memory.sqlite").exists()


def test_stop_provenance_preserves_first_cause(runner, tmp_path):
    stop = runner.AuditedStop(tmp_path)
    stop.trigger("disk_floor", threshold=1073741824)
    stop.trigger("batch_finished")
    record = json.loads((tmp_path / "STOP_REASON.json").read_text())
    assert record["reason"] == "disk_floor"
    assert record["details"]["threshold"] == 1073741824
    assert stop.is_set()
