"""Standalone local Flex batch. No Codex calls, automatic semantic approval or fallback."""

from conflict_sim.nightly import main

if __name__ == "__main__":
    raise SystemExit(main())
