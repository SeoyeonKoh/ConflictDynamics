import importlib
from pathlib import Path

import pytest

from conflict_sim.usage_audit import audit_context


def test_same_tick_recovery_rejects_changed_prompt_and_reuses_once(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    module = importlib.import_module("resume_actionable_interventions")

    class Schema:
        pass

    class Backend:
        calls = 0

        def complete(self, **kw):
            self.calls += 1
            return "new"

    backend = Backend()
    q = dict(
        context=dict(agent="A", tick=66),
        system="fixed",
        prompt="same",
        model="fixed",
        temperature=0.8,
        schema="Schema",
        response="saved",
    )
    kw = {k: q[k] for k in ["system", "prompt", "model", "temperature"]} | dict(schema=Schema)
    replay = module.SameTickReplay(backend, [q], tmp_path / "replay.jsonl", 66)
    with audit_context(agent="A", tick=66):
        with pytest.raises(ValueError, match="prompt changed"):
            replay.complete(**(kw | dict(prompt="changed")))
        assert backend.calls == 0
        assert replay.complete(**kw) == "saved"
        assert replay.complete(**kw) == "new"
    with audit_context(agent="B", tick=66):
        assert replay.complete(**kw) == "new"
    assert backend.calls == 2
