# ruff: noqa: E501
"""Finish the interrupted v25 batch in a copy. Same frozen code, prompts, state and 4M-token/$1 caps;
only the wall limit and the Flex waiting rule change. CONFLICT_MAIN names the repository copy that
holds the interrupted batch (default: this one)."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MAIN = Path(os.environ.get("CONFLICT_MAIN", HERE))
KEEP_AWAKE = ["/usr/bin/caffeinate", "-i"] if shutil.which("caffeinate") else []  # macOS only
ROOT = HERE / "runs/v25-continued"
OLD = MAIN / "runs/interventions-v25-approved"
sys.path[:0] = [str(MAIN / "scripts"), str(MAIN / "src")]
sys.dont_write_bytecode = True

import run_v25_interventions as v25  # noqa: E402

from conflict_sim.intervention_trial import atomic, load  # noqa: E402

# The gate is loaded from my copy by path, so that every simulator module stays the frozen one.
source = (HERE / "scripts/run_v26.py").read_text()
space = dict(time=time, atomic=atomic, load=load)
import threading  # noqa: E402
from collections import Counter  # noqa: E402

from conflict_sim import llm as llm_module  # noqa: E402

space.update(
    Counter=Counter,
    threading=threading,
    llm_module=llm_module,
    FLEX_PATIENCE=3600.0,
    FLEX_PROBE=600.0,
)
exec(source[source.index("class TierGate:") : source.index("class DemoAnswers:")], space)  # noqa: S102
GATE = space["TierGate"](ROOT / "TIER.json", ROOT.parent / "FLEX_SHORTAGE.json")


def guard(backend, *, allow_standard_embeddings=False):
    client = backend.client._client

    def request(req):
        if req.url.host != "api.openai.com" or not req.url.path.endswith(
            ("/chat/completions", "/embeddings")
        ):
            raise RuntimeError("Unapproved API destination")
        if req.url.path.endswith("/chat/completions") and json.loads(req.content).get(
            "service_tier"
        ) not in ("flex", "default"):
            raise RuntimeError("Unexpected service tier")

    def response(resp):
        return None

    client.event_hooks.setdefault("request", []).append(request)
    client.event_hooks.setdefault("response", []).append(response)
    space["use_tier_gate"](backend, GATE)
    return request, response


def prepare():
    for file in ROOT.rglob("RECOVERY.json"):
        file.write_text(file.read_text().replace(str(OLD), str(ROOT)))
    held = load(ROOT / "budget_reservations.json")["in_flight"]
    atomic(
        ROOT / "CONTINUATION.json",
        dict(
            source=str(OLD),
            uncertain_tokens_kept_as_spent=sum(held.values()),
            at=time.time(),
            changed="wall limit; Flex first, standard after an hour of shortage",
        ),
    )
    atomic(ROOT / "budget_reservations.json", dict(in_flight={}, aggregate_token_cap=v25.CAP))
    atomic(
        ROOT / "LAUNCH_INTENT.json",
        dict(started_unix=time.time(), deadline_unix=time.time() + 5 * 3600),
    )
    status = load(ROOT / "STATUS.json")
    atomic(
        ROOT / "STATUS.json",
        status
        | dict(status="recovering", runs={a: dict(status="queued_recovery") for a in v25.ARMS}),
    )
    (ROOT / "STOP_REASON.json").rename(ROOT / "STOP_REASON.first_part.json")


if __name__ == "__main__":
    if "--worker" in sys.argv:
        v25.CAP -= load(ROOT / "CONTINUATION.json")["uncertain_tokens_kept_as_spent"]
        v25.install_flex_wire_guard = guard
        v25.family_budget = lambda root, plan: contextlib.nullcontext()
        serial = v25.base.independent_map
        v25.base.independent_map = lambda arms, job, workers: serial(arms, job, workers=3)
        v25.APPROVAL["trial_token_cap"] = load(ROOT / "APPROVAL.json")["trial_token_cap"]
        v25.worker(ROOT)
    else:
        prepare()
        with (ROOT / "continue.log").open("ab", buffering=0) as log:
            child = subprocess.Popen(
                [*KEEP_AWAKE, sys.executable, "-u", __file__, "--worker"],
                cwd=MAIN,
                env=os.environ | dict(ALLOW_PAID_API_EXPERIMENTS="1", PYTHONDONTWRITEBYTECODE="1"),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        print("launched", child.pid)
