"""Bounded Flex-only baseline pilot with resumable tape and per-tick fork states.

Run from the repository root. Credentials stay in .env; outputs stay under runs/.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import signal
import threading
from pathlib import Path

from conflict_sim.company_runtime import build_company_config
from conflict_sim.experiment import run_scenario
from conflict_sim.intervention_trial import SharedBudget, atomic


def capture_fork(root, loop, events, retrievals):
    state = loop.checkpoint(include_live=True)
    body = json.dumps(state, ensure_ascii=False, sort_keys=True).encode()
    folder = root / "fork_points"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"next-tick-{state['tick']:03d}.json.gz"
    temp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(temp, "wb") as stream:
        stream.write(body)
    temp.replace(path)
    atomic(
        root / "latest_fork.json",
        {
            "completed_tick": loop.tick_now,
            "next_tick": state["tick"],
            "sha256": hashlib.sha256(body).hexdigest(),
            "checkpoint": str(path.relative_to(root)),
        },
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="release_quality_v12_reciprocal_decisions_en")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--execute", action="store_true", help="Paid pilot; otherwise config preview only"
    )
    parser.add_argument("--token-cap", type=int, default=9_000_000)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    if args.token_cap <= 0 or args.workers <= 0:
        parser.error("--token-cap and --workers must be positive")
    root = args.output.absolute()
    cfg = build_company_config(args.scenario, backend="openai").model_copy(
        update={
            "flex": True,
            "flex_fallback": False,
            "max_total_tokens": args.token_cap,
            "workers": args.workers,
            "trial_safe_plans": True,
        }
    )
    print(
        json.dumps(
            {
                "scenario": args.scenario,
                "days": cfg.max_days,
                "flex": True,
                "fallback": False,
                "token_cap": args.token_cap,
                "output": str(root),
                "execute": args.execute,
            },
            indent=2,
        )
    )
    if not args.execute:
        return 0
    root.mkdir(parents=True, exist_ok=True)
    # Includes historical audit usage and conservative reservations for parallel calls.
    budget = SharedBudget(root, args.token_cap, args.token_cap)
    stop = threading.Event()
    previous_handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in previous_handlers:
        signal.signal(sig, lambda signum, frame: stop.set())
    try:
        result = run_scenario(
            args.scenario,
            root / "replicate-1",
            backend="openai",
            pilot=True,
            resume=args.resume,
            resolved_config=cfg,
            flex=True,
            flex_fallback=False,
            max_total_tokens=args.token_cap,
            workers=args.workers,
            on_tick=lambda loop, events, retrievals: capture_fork(root, loop, events, retrievals),
            configure_backend=budget.wrap,
            stop=stop,
        )
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
    atomic(root / "execution_result.json", result)
    return 0 if result.get("run_status") == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
