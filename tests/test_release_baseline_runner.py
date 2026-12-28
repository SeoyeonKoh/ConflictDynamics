import gzip
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "baseline_runner", ROOT / "scripts/run_release_baseline.py"
)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_preview_makes_no_paid_call_or_output_directory(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Preview must never call the execution backend")

    monkeypatch.setattr(runner, "run_scenario", forbidden)
    folder = tmp_path / "new-pilot"
    assert runner.main(["--output", str(folder)]) == 0
    assert not folder.exists()


def test_fork_checkpoint_preserves_live_state_and_reports_next_tick(tmp_path):
    state = {
        "tick": 12,
        "live": {"meeting": {"turn_cursor": 1}},
        "agents": {"A": {"task_receipts": {"X": {"lifecycle": "review"}}}},
    }

    class World:
        tick_now = 11

        def checkpoint(self, *, include_live):
            assert include_live is True
            return state

    runner.capture_fork(tmp_path, World(), [], [])
    meta = json.loads((tmp_path / "latest_fork.json").read_text())
    with gzip.open(tmp_path / meta["checkpoint"], "rb") as stream:
        body = stream.read()
    assert json.loads(body) == state and meta["next_tick"] == 12
    assert meta["completed_tick"] == 11
    assert meta["sha256"] == hashlib.sha256(body).hexdigest()
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize("option", ["--token-cap", "--workers"])
def test_nonpositive_caps_and_worker_counts_are_rejected(tmp_path, option):
    with pytest.raises(SystemExit):
        runner.main(["--output", str(tmp_path / "new"), option, "0"])
