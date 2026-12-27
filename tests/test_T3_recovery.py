import importlib
from pathlib import Path

import pytest

from conflict_sim.usage_audit import audit_context


@pytest.fixture
def recovery(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("resume_autonomous_T3")


def request():
    return dict(
        context=dict(agent="A", tick=70),
        system="system",
        prompt="unchanged",
        model="fixed",
        temperature=0.8,
        schema="Schema",
        response="original response",
    )


def test_partial_response_reuse_is_exact_once_and_same_actor_tick(tmp_path, recovery):
    class Schema:
        pass

    class Backend:
        def __init__(self):
            self.calls = 0

        def complete(self, **kw):
            self.calls += 1
            return "fresh"

    q = request()
    backend = Backend()
    replay = recovery.PartialTickReplay(backend, [q], tmp_path / "replay.jsonl")
    kw = dict(
        system=q["system"],
        prompt=q["prompt"],
        model=q["model"],
        temperature=q["temperature"],
        schema=Schema,
    )
    with audit_context(agent="B", tick=70):
        assert replay.complete(**kw) == "fresh"
    with audit_context(agent="A", tick=71):
        assert replay.complete(**kw) == "fresh"
    with audit_context(agent="A", tick=70):
        assert replay.complete(**(kw | {"prompt": "changed"})) == "fresh"
        assert replay.complete(**kw) == "original response"
        assert replay.complete(**kw) == "fresh"
    assert backend.calls == 4
    assert len((tmp_path / "replay.jsonl").read_text().splitlines()) == 1
