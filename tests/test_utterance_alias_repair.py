import importlib
import json
from pathlib import Path

import pytest


def test_alias_is_uniquely_supplied_and_scores_are_unchanged(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    repair = importlib.import_module("utterance_alias_repair").normalize
    a = dict(
        person="HDS-008",
        valence=-0.2,
        arousal=0.3,
        reason="Same reason",
        evidence_ids=["talk:68:HDS-008:sim:2"],
    )
    lines = [dict(id="talk:68:HDS-005:sim:2", speaker="HDS-008", text="Actual supplied speech")]
    q = dict(
        context=dict(call_type="appraisal", tick=68),
        prompt=json.dumps(dict(conversation=lines)),
        response=json.dumps(dict(appraisals=[a])),
    )
    fixed, changes = repair(q)
    response = json.loads(fixed["response"])["appraisals"][0]
    assert response | dict(evidence_ids=a["evidence_ids"]) == a
    assert response["evidence_ids"] == ["talk:68:HDS-005:sim:2"]
    assert len(changes) == 1 and json.loads(q["response"])["appraisals"][0] == a
    for invalid in ([], lines + lines, [lines[0] | dict(speaker="HDS-006")]):
        with pytest.raises(ValueError):
            repair(q | dict(prompt=json.dumps(dict(conversation=invalid))))
    with pytest.raises(ValueError):
        repair(q | dict(context=dict(call_type="appraisal", tick=69)))
