# AGENT.md

Entry point for coding agents (Claude Code, Codex) working in this repository.
The working rules are below; the listed documents hold the details.

## Read first

| Document | When |
|---|---|
| `CLAUDE.md` | before any paid, long or resumed run: cost guard, Flex, batches, stopping, prompt layers |
| [docs/research/methods/experiment_operating_policy.md](docs/research/methods/experiment_operating_policy.md) | before designing, branching or judging an experiment |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | before changing engine behaviour: structure, ordering rules, code map |
| [docs/archive/company_world_design.md](docs/archive/company_world_design.md) and [engine_design_notes.md](docs/archive/engine_design_notes.md) | the original design decisions and their reasons |
| [docs/style_guide.md](docs/style_guide.md) | before writing a document, comment or UI text: terms, style, file names |
| [docs/README.md](docs/README.md) | to find any other document |

## Working rules

- Complete relevant verification (`make check`) and commit after each finished user-requested
  work unit.
- Keep implementation consistent with the existing readable, minimal style. Do not split a file
  before it is actually large.
- Commit messages carry no `Co-Authored-By` or other AI attribution trailer.
- Paid runs, pushes and deletions need the user's approval first. Keys live only in `.env`.
- Never rewrite recorded results, frozen analysis plans (`docs/research/personal_intervention/analysis_plan*.json`)
  or run records under `runs/`. A new analysis goes in a new file and says it is exploratory.
- When a piece lands, update [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); do not describe planned
  code as existing.

## Invariants

- `environment/` and `agent/` never import each other. Shared types live in `models.py`.
- Agents see a read-only `View` and return an `Action`; `loop.py` applies it, and only
  `Environment.apply` checks validity.
- `models.py` holds immutable IO schemas; mutable runtime state lives in its owning package.
- Nothing outside `agent/` mutates `agent.state`. `score.py` imports nothing from the package, and
  measurements are never fed back to the agents.
- `conversation.py` and `agent/` never import `storage.py`; `loop.py` is the single writer.
- No scripted hostile lines or endings: conflict arises from structure.

`tests/test_architecture.py` checks the import rules.

## Commands

```bash
uv sync --all-extras                     # llm, claude, embed, dashboard, score; see gotcha below
uv run conflict-company-experiment r10_documents_ko --backend claude --pilot --days 1  # Claude subscription (Agent SDK), local embeddings
uv run conflict-company-experiment r10_human --backend openai --pilot --days 1 --max-total-tokens 3000000  # one paid pilot (needs ALLOW_PAID_API_EXPERIMENTS=1); Flex by default, --no-flex for standard
ALLOW_PAID_API_EXPERIMENTS=1 uv run conflict-company-experiment --scenarios r10_auth_single r10_auth_scoped r10_auth_cross --backend openai --allow-repeated --replicates 10 --parallel-runs 3 --max-in-flight 12 --workers 4 --no-flex-fallback --days 1 --max-total-tokens 3000000 --output-root runs/<exp>  # a batch in one process; add --dry-run first, --resume to continue
uv run python -m conflict_sim.run_summary runs/<exp>/<scenario>/replicate-1 --format md  # a run's metrics (json|md, --out PATH), as /summary.html shows them
uv run --all-extras pytest               # full suite
uv run --extra llm pytest tests/test_conversation.py::test_random_order_is_reproducible  # one
uv run ruff check .
uv run conflict-sim                      # wiki demo run, no API needed
uv run conflict-sim --config-name company hydra.run.dir=runs/company  # one company day, demo backend
uv run conflict-sim rule=random random_seed=12 max_ticks=6 hydra.run.dir=runs/demo
uv run conflict-sim --cfg job --resolve  # print the composed config without running
uv run conflict-sim -m rule=round_robin,bidding random_seed=7,42   # multirun sweep
uv run --all-extras streamlit run src/conflict_sim/dashboard.py   # live + saved + scoring
uv run --extra score conflict-score --all runs   # CRAFT p(t) for every run
uv run conflict-seeds runs/cga/source/cga-wiki runs/cga/seeds/train  # new output only
```

**Gotcha:** plain `uv sync` *removes* the `llm` extra, and `tests/test_llm.py` (10 tests) then
silently skips on a missing `httpx` import — the suite reports success at a lower count.
`tests/test_dashboard.py` skips the same way without `--extra dashboard`.
Sync with `--all-extras`, or use `uv run --no-sync` when the extras are already installed.

`make check` runs the linter and the full suite. In a clean clone every test passes; tests that need
CRAFT weights, optional extras or unpublished run records are skipped with the reason.
`uv run ruff format` is not enforced on the whole repository: format the files you change.
