# Common commands. `make help` lists them.
.DEFAULT_GOAL := help
.PHONY: help install lint test check demo viewer stats

help: ## list the commands
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/'

install: ## Python environment for development (no paid API needed)
	uv sync --extra llm --extra claude --extra dashboard --extra analysis

lint: ## ruff over the whole repository
	uv run --no-sync ruff check .

test: ## full test suite, offline
	uv run --no-sync pytest -q

check: lint test ## what must pass before a commit

demo: ## one company day with the demo backend, no API key
	uv run --no-sync conflict-sim --config-name company hydra.run.dir=runs/company-demo

viewer: ## build the viewer and serve it on http://127.0.0.1:8780
	cd viz && npm ci && npm run build
	uv run --no-sync conflict-server

stats: ## recompute the statistics of both experiments from the published records
	uv run --no-sync python runs/exp_auth_delegation_main_n10/analyze_two_sided.py
	uv run --no-sync python docs/research/structural_intervention/reanalysis/paired_permutation.py
	uv run --no-sync python docs/research/personal_intervention/stats.py docs/research/personal_intervention/analysis_plan.json
	uv run --no-sync python docs/research/personal_intervention/sensitivity.py
