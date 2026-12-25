import gzip
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "blind_packet", Path(__file__).resolve().parents[1] / "scripts/prepare_blind_semantic_review.py"
)
packet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packet)


def test_blind_packet_allowlist_preserves_quotes_and_excludes_judgment_metadata(tmp_path):
    source = tmp_path / "source"
    run = source / "baselines/seed-secret-v99/replicate-1"
    (run / "corpus").mkdir(parents=True)

    def write(p, v):
        p.write_text(json.dumps(v))

    write(run / "manifest.json", {"status": "completed", "prior_judgment": "SECRET_VERDICT"})
    write(
        run / "resolved_config.json",
        {
            "random_seed": 123,
            "cognitive_bias": {"secret": 1},
            "agents": [
                {
                    "name": "A",
                    "display_name": "A Name",
                    "department": "Planning",
                    "persona": "SECRET_PERSONA",
                }
            ],
            "environment": {
                "org": {
                    "tasks": [
                        {
                            "id": "T",
                            "owner": "A",
                            "description": "Visible task",
                            "effort_ticks": 2,
                            "arrives": None,
                        }
                    ]
                }
            },
        },
    )
    write(
        run / "corpus/conversations.json",
        {"m": {"meta": {"public": True}}, "private": {"meta": {"public": False}}},
    )
    rows = [
        {
            "id": "agenda",
            "speaker": "A",
            "timestamp": 0,
            "conversation_id": "m",
            "reply-to": None,
            "text": "FIXED_AGENDA",
        },
        {
            "id": "public",
            "speaker": "A",
            "timestamp": 1,
            "conversation_id": "m",
            "reply-to": "agenda",
            "text": "Exact observed words.",
        },
        {
            "id": "private",
            "speaker": "A",
            "timestamp": 2,
            "conversation_id": "private",
            "reply-to": None,
            "text": "SECRET_THOUGHT",
        },
    ]
    (run / "corpus/utterances.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    write(run / "baseline_gate_review.json", {"status": "SECRET_VERDICT"})
    write(run / "public-scores.json", {"p": "SECRET_SCORE"})
    folder = run.parent / "fork_points"
    folder.mkdir()
    for tick in (1, 2):
        with gzip.open(folder / f"next-tick-{tick:03d}.json.gz", "wt") as f:
            json.dump(
                {
                    "tick": tick,
                    "agents": {"A": {"reflection": "SECRET_REFLECTION"}},
                    "env": {
                        "org": {
                            "tasks": {
                                "T": {
                                    "owner": "A",
                                    "worked_by": {"A": 1},
                                    "lifecycle": "in_progress",
                                }
                            }
                        }
                    },
                },
                f,
            )
    output = tmp_path / "clean"
    mapping = tmp_path / "private-mapping.json"
    result = packet.prepare(source, output, mapping)
    assert result[0]["public_utterances"] == 1
    text = "".join(f.read_text() for f in output.rglob("*") if f.is_file())
    assert "Exact observed words." in text
    for forbidden in (
        "SECRET_VERDICT",
        "SECRET_PERSONA",
        "SECRET_THOUGHT",
        "SECRET_SCORE",
        "SECRET_REFLECTION",
        "seed-secret-v99",
        "FIXED_AGENDA",
    ):
        assert forbidden not in text
    assert mapping.exists() and "seed-secret-v99" in mapping.read_text()
    assert (output / "case-01/states/before-001.json").exists()
    assert (output / "case-01/states/after-001.json").exists()
    with pytest.raises(FileExistsError):
        packet.prepare(source, output, mapping)


def test_source_mapping_cannot_live_inside_blind_packet(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        packet.prepare(tmp_path / "source", tmp_path / "clean", tmp_path / "clean/mapping.json")
