"""Narrow recovery of an assembled talk-ID alias against the supplied conversation.

Scores, reasons, actor identities and facts are never changed. Unknown/ambiguous
references remain errors. Raw responses are preserved by the experiment recorder.
"""

import json
import re


def normalize(q):
    if q.get("context", {}).get("call_type") != "appraisal" or not q.get("response"):
        return q, []
    payload = json.loads(q["prompt"])
    response = json.loads(q["response"])
    lines = payload["conversation"]
    supplied = {u["id"]: u for u in lines}
    changes = []
    for a in response["appraisals"]:
        repaired = []
        for uid in a["evidence_ids"]:
            if uid in supplied:
                repaired.append(uid)
                continue
            m = re.fullmatch(r"talk:(\d+):(HDS-\d+):sim:(\d+)", uid)
            if m is None or int(m[1]) != q["context"]["tick"] or m[2] != a["person"]:
                raise ValueError("Unknown evidence reference cannot be repaired")
            candidates = [
                u["id"]
                for u in lines
                if u["speaker"] == a["person"]
                and re.fullmatch(
                    r"talk:" + re.escape(m[1]) + r":HDS-\d+:sim:" + re.escape(m[3]), u["id"]
                )
            ]
            if len(candidates) != 1:
                raise ValueError(
                    "Evidence alias is not uniquely identified by supplied actor/time/turn"
                )
            repaired.append(candidates[0])
            changes.append(
                dict(
                    before=uid,
                    after=candidates[0],
                    person=a["person"],
                    tick=q["context"]["tick"],
                    basis="Unique supplied conversation actor, tick and turn suffix",
                )
            )
        a["evidence_ids"] = repaired
    return q | dict(response=json.dumps(response, ensure_ascii=False)), changes
