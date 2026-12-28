# AGENT.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Complete relevant verification and commit after each finished user-requested work unit.
Keep implementation consistent with the existing readable, minimal style.
Commit messages carry no `Co-Authored-By` or other AI attribution trailer.
Before any paid or long run, read "Running experiments — operating rules" in `CLAUDE.md` (cost
guard, OpenAI Flex, single-process batches, stopping/resuming, results, prompt layers);
`README.md` has the same for users, in Korean.

## Status and direction

`master` has reached **milestone A: the company simulation engine runs a demo day** (plan §6
tasks 1–7 done; `uv run conflict-sim --config-name company`) and **A-8 is done** (real-API
preparation: checkpoint/resume, embed cache, parallel judgements). **B-9 is implemented** (frames +
WebSocket journal/control transport) and **B-10/B-11 are done** (live and replay Phaser viewer in `viz/`). Next: B-12 real-API check, then **C persona tests**
(C-13 onwards). Plan §1-14 and §6 were revised on 2026-09-19: the viewer comes before the
persona tests because it is how a real-LLM run gets checked before scenarios and experiments are
built on it, and the phases were renamed to match (B = visualisation, C = persona tests).
The wiki simulator as it stood at the fork is preserved on branch `wiki`
(tag `wiki-fork`, commit `76d6e9e`). Wiki-direction research happens there; `master` never merges
from `wiki`. Shared improvements go `master` → `wiki` by cherry-pick.

The design source of truth is [docs/company-world-plan.md](docs/company-world-plan.md). Decisions
recorded there are settled — do not reopen them in code: English only; CRAFT scored per session;
`persona_placement: system` becomes the default; no deliberately irrational personas (conflict
comes from structure: scarce resources, zero-sum rewards, dependency failure, partial observation);
memory nested under `agent/`; one `environment/` package; websocket between engine and the Phaser
viewer; order A engine (incl. A-8 real-API prep) → B visualisation → C persona tests (renamed
2026-09-19).

**Phase A target** (plan §5, §6). Two packages and a few renamed files — no more than that:

```
src/conflict_sim/
  models.py          every schema: Config · AgentSpec · Action · View · Task · MemoryRecord · Relationship
  llm.py             + embed(); rule-based demo that can run a full day without an API
  conversation.py    engine.py renamed: Session.step(tick) · ordering rules · session prompts · outcome hook · run() wrapper
  agent/             agent.py (perceive · act · decide/speak · flat daily plan) · state.py (stress · mood · expression · relation) · memory.py
  environment/       __init__ (Environment.apply · view · snapshot) · office.py · org.py
  loop.py            tick loop · phases · shock schedule · action apply · session scheduling · end-of-tick writes
  storage.py         multi-conversation corpus · events.jsonl        (in place)
  score.py           per-session CRAFT                              (in place, no internal imports)
  cli.py · settings.py (frozen, wiki presets only) · dashboard.py
```

Milestone A (reached): the demo backend runs 6 agents × 1 day (32 ticks of 15 min) end to end and
writes `corpus/`, `events.jsonl`, `memory.sqlite`, and `conflict-score` writes `scores.json` per
session; the wiki presets still run as a demo smoke test through `conversation.run()`
(`tests/test_cli.py::test_company_demo_day_writes_corpus_events_memory_and_scores`).

Rules while building A (plan §5-3, audit in §6):

- `environment/` and `agent/` never import each other. Types they exchange live in `models.py`.
  Agents see a read-only `View` and return an `Action`; `loop.py` applies it.
  Action validity (authority, place, capacity) is checked in `Environment.apply` only — no
  precondition module or utility selector on the agent side; the Action is the LLM's output.
  `talk · message · chat` are not physical: `apply` only validates them; session creation, DM
  append and live switching are the loop's.
- `models.py` holds **immutable IO schemas only** (`frozen=True` as today): `Config · AgentSpec ·
  TaskSpec · Action · View · Outcome · Event · MemoryRecord`. Mutable runtime state is a dataclass
  in its owning package — `environment/org.py: Task`, `agent/state.py: AgentState · Relationship`.
  `MemoryRecord` has no `last_access` field; `MemoryStore.last_access{id→tick}` does.
- The loop assembles `View`: `Environment.env_view(agent)` gives place, co-present **ids**, my
  tasks, blocked, resources; the loop adds co-present agents' `expression` (read-only), inbox,
  the latest rejected Action, and my `stress`/`mood`.
- `Session.step` only calls `decide · speak`. At session end it returns `outcomes()`; the loop
  dispatches `agent.apply_outcome()`. Sessions never mutate agents.
- Embeddings are batched by the loop once per tick across all agents (`memory.pending_texts()` →
  one `embed` → `memory.set_embeddings()`); `agent/memory.py` calls the LLM directly only for
  reflection. `memory.sqlite`'s schema and writes belong to `storage.py`; `agent/memory.py`
  hands back `pending_writes` and never opens the file.
- `conversation.py` and `agent/` never import `storage.py`. `loop.py` owns persistence and writes
  `events.jsonl` and `memory.sqlite` once per tick (single writer; agents hand back records).
- `score.py` keeps importing nothing from the package. `storage.py` imports `agent.PROMPT_VERSION`,
  so routing the scorer through storage would pull the engine into it.
- No extra LLM calls for record scoring: utterance `importance · valence · arousal` ride in the
  `decide` JSON; observation records use the expression table. No small "importance model".
- The only free experimental parameter is `alpha_mood` (mood-congruent recall). Everything else in
  plan §2-6 is a fixed default in `conf/config.yaml`.
- Deferred to C (plan §6 row 13), do not build earlier: manager-LLM task generation (A uses the
  scenario's static task list), meeting turn-taking, private/gossip sessions, hearsay, forgetting,
  KPI/promotion slots, interventions, overtime, shock schedule. Checkpoint/resume, embed cache and
  parallel LLM calls were A-8 and exist.
- `Agent` = `spec` (immutable `AgentSpec`) + `state` (`stress · mood · expression · relations`) +
  `memory` + `plan` + intent methods (`act · decide · speak · observe · apply_outcome · end_tick ·
  snapshot`). Per-thread bookkeeping (`last_seen`) lives on `conversation.Participant`,
  owned by the `Session`; scheduling state (current session, inbox) lives in `loop.py`. Today's
  `Agent.last_seen` moves to `Participant` — do not turn it into a `dict[thread_id, int]`.
- Nothing outside `agent/` mutates `agent.state`. A session produces an `Outcome` (facts: valence
  toward me, rejected/ignored/sided, public); `Agent.apply_outcome()` owns the numeric rules.
  `MemoryStore` takes the `llm` by injection and is the only place that calls it for reflection.
- Do not split a file before it is actually large. `org.py` gets a `tasks.py` only when the Task
  part outgrows it.

Update the *Current code* section below as each piece lands; do not describe planned code as
existing.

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

**Known pre-existing failure:** `uv run ruff format --check .` fails on
`docs/conflict-sim-design.md`. Ruff 0.16 reformats Markdown code blocks.
Unrelated to current work — do not "fix" it as a side effect.

## Current code

Latest completed research: v23 (four20-tick arms) and v24 (new T1/T2/T3 for16 ticks,
a historical C0 prefix,12-tick primary endpoint) have finished. Read
`HANDOFF_CONFLICTDYNAMICS.md` and `docs/research/HANDOFF_READING_GUIDE.md` first.
Actual work/deadline changes, resistance and managerial reversal were observed;
intervention superiority and post-work psychological causality remain unproven.
The opt-in follow-up below was free-tested only and was not applied to those runs.


Earlier v22 causal repair work on `experiment/handoff-baseline` is documented in
`docs/research/v22_causal_review.md`. The opt-in allocation path shares plan/action kinds,
records accepted allocation provenance and neutral receipt milestones, and preserves
pre-transfer work. `causal_state_context` (default false) supplies only the actor's current
state to shared JSON requests. `remaining_work_replan` (default false) asks for one new
plan when the slots planned to finish a task ran out and work is left; `level_setup(...,
label_deadlines=True)` marks each due date as recorded, proposed or implemented. Both are
free-checked only: `docs/research/v24_followup_deadline_and_replan.md`. Real v22 ran before these repairs; free replay/tests are not
post-repair LLM behavior. The separate appraisal-factor probe remains blocked pending
explicit approval; see its frozen protocol and the handoff for budget/authorization state.


**Recent (2026-11-17 to 11-20): cost, batches, prompts, results, viewer.** The rules for running
these are in `CLAUDE.md`; the code is as follows.

- *OpenAI Flex and 429s* (`llm.py`). `Config.flex` (default true) sends Chat Completions with
  `service_tier="flex"`, a 900 s per-request timeout and the SDK's own retries off
  (`client.with_options(max_retries=0)`, made once under a lock); standard calls keep the
  client's `max_retries=8`. `_waiting_out_rate_limits` tells 429s apart (`_flex_capacity`):
  `insufficient_quota` raises at once; a per-minute TPM/RPM limit is waited out on Flex;
  Flex out of capacity goes to standard after `FLEX_ATTEMPTS` (2), or with
  `Config.flex_fallback=false` waits with backoff (cap `FLEX_BACKOFF_CAP` 60 s, `FLEX_WAITS` 240).
  `prompt_cache_key` is `conflict-sim:<scenario id>:<model>` (`cache_key`). Every wait goes
  through the run's stop event (`attach_stop`): a stopped run raises `CallStopped` (an
  `LLMError`), so it pauses at once on the budget-stop path.
- *Batches in one process* (`experiment.py`). `--scenarios … --parallel-runs N --max-in-flight M`
  runs `run_batch` in replicate-major order with one `SharedRateGate` per process. The gate
  allows at most M calls in flight; a per-minute 429 in any run sets a cooldown all runs
  honour, re-checked after a slot is taken (Flex out of capacity holds only the refused call). Each run has its own stop event plus a batch-wide cancel that keeps
  queued runs from starting. SIGTERM or a first Ctrl+C pauses all; a second exits (130,
  `console_main` is the script entry). `_check_replicates` is the cost guard: paid backends get
  one `--pilot` run unless `--allow-repeated` and `ALLOW_PAID_API_EXPERIMENTS=1` (1-100
  replicates). `replay_config` re-applies only transport overrides (`max_total_tokens`,
  `workers`, `flex`, `flex_fallback`, `claude_max_concurrent`) when a resume replays its tape;
  models and prompts stay as recorded. `resolved_config.json` is not rewritten, so the flags
  must be passed on every resume.
- *Prompt layers for the provider's cache* (`agent/human.py`, `agent/agent.py`). Human style:
  `shared_prefix(d)` = `PERSONA_ANCHOR` + norms (+ weekly-operations norms) + speech rules +
  `roster(d)` (everyone, the speaker included). It opens both `system()` and
  `conversation_system()`, then the call's head (conversations add the softened `CANDOR`), then
  the persona card. Engine style: office norms, instructions, then the persona (system
  placement); `_base_payload` puts fixed fields first and no longer carries `office_norms`.
  `MemoryStore._ask` dumps with `ensure_ascii=False` (escaped Korean was 2.36× the tokens).
  The arrival `plan_day` burst runs one call first when the loop has a pool
  (`Loop._judge(warm=True)`). Decisions and measurements:
  `docs/research/token_cost_investigation.md`.
- *Run summary and export* (`run_summary.py`). `summarize(run_dir)` (cached by journal stamps)
  gives tasks, idle causes, stress and relations; `to_markdown` renders the same for prompts.
  It is served at `/api/runs/<run>/summary` (`?format=md`), shown at `viz/summary.html` (JSON
  download, "copy for agent"), and printed by `python -m conflict_sim.run_summary`.
- *Viewer*. `Stream.publish` adds a status line whenever usage changes, and the status carries
  `max_total_tokens` (`Stream.budget`, paid runs only); `#tokens` in `view.html` shows spent
  against cap. People appear by display name everywhere (`World.who`); ids are in titles and
  next to the inspector's name.
- *Approval-delegation scenarios*. `r10_auth_single` (S, HDS-001 signs everything),
  `r10_auth_scoped` (D, the baseline preset) and `r10_auth_cross` (M, crossed lead approvers)
  extend `r10_human` and change only `authorities`, via the
  `korean_enterprise_10_ko_auth_{single,cross}` presets.
  Design: `docs/research/approval_delegation_experiment_design.md`.

**H3 exact retrieval embedding reuse is wired into C16.** New experiment runs share
the existing `EmbedCache` for agent/reflect query scopes only; memory writes bypass
it. `--no-retrieval-cache` provides the OFF baseline, and the manifest preserves
the policy on resume. No query, retrieval ranking or prompt rules were changed.
See `docs/research/token_efficiency_h3_cache.md` for paired no-cost smoke evidence
and the remaining concurrent cold-miss limitation.

**B-9 viewer transport is implemented.** Every company run writes `frames.jsonl` protocol v1;
`live=true` also serves a loopback WebSocket (default port 8765). `stream_paused=true` starts
before tick 0; pause/resume/step/speed are applied between ticks. `Loop.viewer_snapshot()`
assembles detached state; `frames.py` maps places through packaged `maps/office.json` (Tiled
object rectangles; occupants take `seat` points, index-keyed so seats stay put, overflow stands
in a grid) and emits frame/task/resource deltas plus timeline events. `stream.py`
only handles plain messages: journal, per-client history cursors, controls and cached inspect
responses. Inspect panels are also journaled to `inspect.jsonl` (per agent, changes only) so
replay inspect reads files, not `memory.sqlite`. Resume removes messages at or after the
checkpoint tick in both journals. The protocol is documented in `viz/README.md` and
`viz/src/messages.d.ts`. The live viewer (B-10) is `viz/` (Vite + TS + Phaser 3.90): `world.ts`
reduces messages (replay reuses it), `scene.ts` draws the map, furniture layer and characters,
`hud.ts` is the DOM controls/task board/inspect/timeline; `replay.ts` plays `runs/<dir>/frames.jsonl` (`?replay=<dir>`). Tests: 417 passed,
1 skipped.

**`loop.py` is the tick loop (A-6 done) and the only module that touches `environment/`,
`agent/` and `conversation.py` together.** `Loop(cfg, agents, env, llm, rng, writer)`;
`run()` = `max_days × ticks_per_day` ticks, `run_until(tick)` for tests. The loop keeps no event
history — every tick's events and memory rows go to the `TickWriter` and are dropped
(`tests/test_loop.py::Recorder` stands in for storage). `phase_of(tick, ticks_per_day)`: tick 0
of a day `arrival`, then `morning`, a 4-tick `lunch` from mid-day, `afternoon`, the last tick
`closing`; no overtime in A. One tick: a phase change `finish`es every live session (outcomes
dispatched) → last tick's `outbox` becomes this tick's `inbox` (a message is never read the tick
it was sent, whatever the acting order) → `env.advance` (`task` events) → on `arrival` every
agent `plan_day`s (an `action` event with `payload.kind = "plan"`) and `outstanding` is cleared →
per agent, in config order: `_view` (env part + co-present faces read from
`agent.state.expression` + inbox + unanswered + last rejection + stress/mood; an agent in a live
session gets an empty inbox so queued messages are recorded once, when it is free again),
`perceive`, and, unless busy, `act` → `env.apply`; `talk`/`chat` then open a session and
`message`/`report` append to the pair's DM thread (`dm:<a>:<b>:<day>`) and the target's outbox;
`outstanding[(from, to)]` shows a `View.unanswered` entry exactly once, the tick the silence
reaches `no_reply_ticks` → every live session `step`s (`decision` events; each new utterance
becomes an `utterance` record for every participant: the speaker's with the decision's axes, a
listener's with the valence of the first judgement it made after hearing it, 0 if none — plan
§2-3a names only the speaker's decide axes, so this is the loop's rule) → on the run's last tick
every live session is finished with reason `end` → `end_tick` per agent → one `llm.embed` batch
for every new record → `writer.write_tick`. Session ids are conversation ids and equal their root
utterance id (`talk:<tick>:<opener>`, `dm:…`). A `talk` session takes the people its `targets`
name and nobody else at the place (2026-09-21: it used to take everyone co-present, and on the
fourth real-API day that kept agents busy 15–19 of 32 ticks); the environment has checked they
are here, the loop leaves out those already in a session, and with none free it refuses
(`X is in a session`), rule `event_driven`; a `chat` needs today's thread and a free partner and runs
`bidding` on it (plan §1-7 would answer a busy partner asynchronously, but a `chat` carries no
text, so the loop refuses it and the agent can choose `message` in a same-tick retry — a deliberate
deviation);
both use `cfg.turns_per_tick[kind]`. `Outcome.refused/ignored/rebutted/opposed` stay empty in A —
the loop does not derive them from Actions yet. Loop-level refusals (partner busy, nobody free)
look like environment ones (`Rejected` in the view, a `rejected` event). A refused Action gets
up to two replacement attempts in the same tick; each retry sees the latest reason and is told
to choose a different Action. If both retries fail, the last rejection remains for the next tick.
`sessions` holds
the meta (`kind · participants · place · start · end · public`) that `conversations.json`
carries; `end` is set for `talk` only — a DM thread stays open for async messages after a live
segment, whose start and end are `session` events.

**Checkpoint and resume (A-8).** Every day's last tick closes all live sessions (`day_end`) and
the loop hands `writer.write_checkpoint(day, loop.checkpoint())` a JSON-friendly dict: next
`tick`, the `rng` state, `env.snapshot()`, every `agent.snapshot()` (state, `PlanItem` dumps,
memory counters — records and vectors are already in `memory.sqlite`), threads, session meta,
inbox/outbox/outstanding/rejected — not the backend's `usage`: the loop stays inside the
`LanguageModel` protocol, so `max_total_tokens` is a **per-process** budget and a resumed run
starts a fresh one. `RunWriter` writes `checkpoints/day-<n>.json`. `cli._company_run` catches
*every* `LLMError` in a company run (budget, API error, refusal, empty reply) and every
`ValueError` (a reply that passed the strict schema but not a model validator) and writes
`paused.json` (`status · reason · tick · checkpoint`) with exit status 0 instead of failing;
`resume: true` on the
same `hydra.run.dir` (`Config.resume`, `ProtectOutput` lets it through when `checkpoints/` exists
and `corpus/` does not) reads the latest checkpoint, `storage.truncate_run`s the partial day's
rows from `events.jsonl` and `memory.sqlite`, `Loop.restore`s with `storage.read_memory`, and
continues; `tests/test_loop.py::test_a_restored_loop_replays_the_second_day_exactly` proves the
replay is bit-identical on the demo backend. `Environment`, `Task`, `AgentState`, `MemoryStore`
and `Agent` all pair `snapshot()` with `restore()`.

**Embedding cache (A-8).** `llm.EmbedCache(backend, path)` wraps any backend and answers `embed`
from a sqlite table keyed by `sha256(model_embed + text)`, calling the backend only for misses;
`complete` and `usage` pass through untouched — completions are never cached (plan §1-10: a
cached `temperature 0.8` call would collapse "3 runs per condition" into one). `Config.embed_cache`
is a path relative to the launch directory (`conf/company.yaml`: `runs/embed-cache.sqlite`, shared
across runs); `cli.simulate` wraps the backend when it is set. Because runs side by side may open
one file, the connection uses WAL, a 30 s `busy_timeout`, and one lock per file shared by every
`EmbedCache` in the process (`_lock_for`).

**Parallel judgements (A-8).** `Config.workers > 1` gives the loop a `ThreadPoolExecutor`
(threads, not asyncio: the OpenAI client is sync and thread-safe). Judgements are independent
per agent and run through `Loop._judge`: every free agent's `act` on the same tick-start views,
`plan_day` on arrival, `end_tick` (reflections); a `bidding` session's fresh `decide`s run through
`Session._judge_ahead` before the round proceeds (`round_robin · random · event_driven` let
later participants read earlier posts, so they stay sequential). Applying — `env.apply`,
session opening, posting, outcomes — is sequential: talks and chats first, then the rest, each
group in config order. An agent a talk pulled into a session this tick still does what it chose,
work at `interrupted_work_rate` (0.7); its own talk joins nothing new (one session per agent): to
people already in it, it is the same talk, to anyone else it is sent as a message, and a chat is
refused. Dropping the judged action had made one's place in the list decide, and the dropped
action was remembered as done (r10_human-v4: a review sent back only in memory). So
`tests/test_loop.py::test_parallel_judgements_reproduce_the_sequential_run_and_use_several_threads`
holds. With a pool, the arrival `plan_day` runs one agent first (`Loop._judge(warm=True)`) so the
others read the provider's cached prefix instead of all missing it at once; results stay in
order and a run without a pool is unchanged. Agents mutate only themselves during a judgement; `EmbedCache` guards its sqlite
connection with a lock and `OpenAIBackend` its usage counters with another; `Loop.close()`
shuts the pool down and `cli._company_run` calls it in `finally`. `conf/company.yaml` sets
`workers: 4`.

**Run files.** `storage.RunWriter(run_dir)` appends `events.jsonl` (one `Event` per line) and
commits `memory.sqlite` (`records` with float64 embedding blobs, `retrievals`) once per tick; it
owns the schema. `save_company_run` publishes `corpus/` with one ConvoKit conversation per session
(utterance rows carry `conversation_id`, `conversations.json` carries the session meta) and
`run.json` with `stop_reason: max_days · ticks · days`; decisions are `events.jsonl` rows, so
there is no `decisions.jsonl` or `seed.json` (`score.CORPUS_FILES` is the shared set,
`WIKI_CORPUS_FILES` adds those two). `save_run` (wiki) shares `_write_corpus` and counts
generated posts from `RunResult.seed_count`. `score.score_run` still writes the whole-run
`metrics` and now adds `sessions: {id: metrics}` (`read_sessions` groups by `conversation_id`;
rows without one form a single session) and `summary` (`sessions · exceeded ·
exceeded_fraction · first_exceeded {session, tick}`); `completed_corpus` accepts `max_days`;
`forecast_public` still serves the wiki live snapshot only. `cli.simulate` branches on
`cfg.environment`: set → `_company_run` (no `live.json`, dashboard live mode is wiki-only until B),
None → `_wiki_run` (unchanged behaviour).


Flow: `conf/*.yaml` + CLI overrides → `cli.parse_config` → `Config` → `storage.load_seed` →
`conversation.run` → `storage.save_run` → `runs/<date>/<time>/corpus/` in ConvoKit format.
`cli.main` installs the mandatory `ProtectOutput` Hydra callback and calls `cli.simulate`.
The callback reserves run/sweep roots using `.run.lock` before Hydra writes configuration or logs.
Only empty directories or the live UI's console.log-only directory may be claimed. Failed roots
remain reserved. Sweeps require `${hydra.job.num}` subdirectories to prevent job-path collisions.
`loop.py` runs company days; `ProtectOutput` stays and lets `resume=true` through when
`checkpoints/` exists and `corpus/` does not (A-8).

**`conf/` lives at the repo root, outside the package.** `cli.py` therefore passes an *absolute*
`config_path=str(CONF_DIR)` to `@hydra.main`. A relative `config_path` will not work: Hydra
resolves it as a Python package path. `conf/` is not in the wheel — the tool runs from a checkout
via `uv run`. There are no `__init__.py` files; `conflict_sim` is an implicit namespace package.
`agent/` and `environment/` are real packages with `__init__.py`; `environment/__init__.py`
holds the `Environment` class. Config groups `conf/environment/office/` and
`conf/environment/org/` compose into `Config.environment` (`conf/company.yaml`).

**`models.py` holds the config schema, the conversation models and every phase-A IO schema
(A-1 done).** Everything extends `ValidatedModel` (`strict=True, extra="forbid", frozen=True`);
strict mode rejects string numbers and booleans, `int` → `float` is still accepted. Wiki models:
`Config · AgentSpec · Utterance · Decision · Thread`. Company models:
`Action` (kind + args, `ACTION_ARGUMENTS` says which args a kind needs; `talk` needs `targets`,
a non-empty list of names, while a `PlanItem` talk block may leave `targets` empty and `act`
then asks the LLM who is there), `TaskSpec`, `View`
(`TaskView · BlockedTask · Message · Unanswered · Rejected`), `Outcome` (`Received`), `Event`,
`MemoryRecord`, and nested `Config.environment: EnvironmentConfig{office: OfficeConfig(places),
org: OrgConfig(departments, titles→authority, tasks)}` / `Config.memory: MemoryConfig`.
`environment` is `None` for wiki runs; when set, `AgentSpec.department/title/reports_to` and
`TaskSpec.owner/depends_on` must resolve. `Expression` is the closed 8-label set with
`EXPRESSION_VALENCE`; `Decision` requires `expression · importance · valence · arousal`
(the decide prompt asks for them since v3). Plan §2-6 C parameters are flat
`Config` fields (`w_valence · w_structural · public_mult · w_arousal · stress_decay · mood_window ·
turns_per_tick · blocked_nudge_ticks · blocked_report_ticks · no_reply_ticks`) plus
`max_days · ticks_per_day`; all ticks are global (never reset at day end). `Config.n_agents` has
no upper bound; `settings.py` keeps its wiki-editor cap of 6. Mutable runtime state (`Task`,
`AgentState`, `Relationship`) is *not* here — it belongs to the owning package.

**`environment/` is the world the loop applies Actions to (A-5 done).** `Environment(config.
environment, config.agents)` wraps `office.Office` (places, `location{name→place}`, co-presence,
free seats of capped places) and `org.Org` (titles→authority, `manager{name→reports_to}`,
mutable `@dataclass Task` per `TaskSpec`: `owner · due · worked · done_tick · blocked_since ·
overdue · request`). `apply(actor, action, tick) -> Rejected | None` is the one validity check:
`_refusal` returns a reason string per kind (unknown place, full room, not my task, blocked by an
unfinished prerequisite, no desk here, no food here, a named person not here for `talk`, no such
agent for `message · chat`, `report` only to my `reports_to`, `assign · approve · reject` need
the title's authority, `request` needs ownership and no pending request), `_perform` mutates only
`move · work · assign · request · approve · reject`; `talk · message · chat · report` change
nothing beyond that. A `place` on *any* kind means "go there first" (moving costs no tick, plan
§1-1): capacity is checked, the agent is moved, then the kind is judged where it now stands, and
`talk` co-presence is judged at the destination. One `work` = one tick of effort; `approve`
moves `due` to `max(due, tick) + remaining`. Helping (2026-10-03, off unless `org.
max_task_workers` > 0; the C-14 preset sets 4): `ask_help` marks a task I work on as
`help_wanted`; `help` joins a ready, unblocked task as one of its `helpers` while owner +
contributors + helpers stay under the cap, and helpers `work` it like its owner. A task in review
is signed off by `Org.signers`: holders of its approval scope other than those too close to it
(its owner, and anyone who did more of it than the owner, so a lead who helped a little may
sign); without one, or after `MAX_RETURNS` returns, the first manager up the owner's line who is
not too close; the owner only when nobody is beside or above (r10_human v4-v5: a lead named to
help a report's task left the report signing their own work). `TaskView` shows
`lifecycle` and `overdue` beside `status`, because an overdue task can still wait for review.
`advance(tick)` sets `blocked_since` / `overdue` and returns `(task_id, "blocked" | "unblocked" |
"overdue")` pairs for the loop to log; `env_view(name) -> EnvView` (frozen dataclass: `place ·
present ids · TaskView tuple · BlockedTask tuple · resources`) reads `blocked_since`, so call
`advance` first each tick. `snapshot()` is plain dicts. Never imports `agent`, `llm`, `storage`
(a test greps for it). Config groups: `conf/environment/office/small.yaml` (5 places, meeting room
capacity 4) and `conf/environment/org/flat.yaml` (one manager, `spec` gates `api` and `ui`,
`docs` unowned for `assign`); `conf/company.yaml` composes them with 6 English personas.

**`conversation.py` (A-3, was `engine.py`) owns sessions; the loop owns ticks.**
`Session(id, kind, participants, thread, rng, instructions, rule, turns_per_tick,
max_utterances, on_update)` is config-agnostic and imports nothing from the config layer.
`step(tick)` runs the ordering rule (everyone with unread posts judges → one gate draw → post) up
to `turns_per_tick` rounds and returns that tick's decision events (the old `decisions.jsonl`
rows plus a `session` key). **A judgement is one draw** (2026-09-21): nothing is kept to retry in
a later round — the wiki engine's `pending` retry, carried into the inner rounds by plan §1, let a
0.03-urge decision roll the dice 12 times a tick for ticks on end, and the first real-API day
held five people in a `talk` for 8 ticks on 10 leaked posts. Without a retry, a round in which
nobody posts leaves nobody with anything unread, so it ends the session (`silence`) whatever the
kind — `talk` and a live `message` DM alike (the loop flips the DM thread back to async);
`max_utterances` ends either. `silence_limit` is gone with it. `finished` holds the stop reason
(`silence · max_utterances`, or whatever the loop passes to `finish(reason)` at a phase end) and
`step` raises once it is set. `public` is derived from `kind`. A session may call only
`agent.decide(thread, instructions, seen=…)` and `agent.speak(thread, target, instructions,
seen=…)` and never assigns to an agent (the tests use a frozen scripted agent to prove it).
`outcomes() → {name: Outcome}` is rule-based (plan §1-7): `received` lists, for every generated
post that replied to or @-mentioned the participant, the `valence · arousal` of the participant's
own next judgement after it (a post they never judged counts for nothing; seed posts carry no
decision). With `relation_appraisal: llm` (the default) the loop then asks each participant
`agent.appraise()` — one call judging every other speaker, with a reason kept as a memory — and
those appraisals replace `received`; `listener` keeps the per-post judgements.
`refused · ignored · rebutted · opposed` stay empty — a conversation alone has no request
structure to derive them from; the loop fills them from Actions if it ever can.
`run(agents, thread, rule=, max_ticks=, random_seed=, max_utterances=, on_update=)` is the
wiki wrapper: one `talk` session with `WIKI` instructions, one round per
tick, stepped `max_ticks` times from the seed's last timestamp + 1; `RunResult` is unchanged.
Bit-identical reproduction of old wiki output is **not** required on `master` — that is what the
`wiki` branch is for.

**Session instructions live in `conversation.py`, not `agent.py`.** `Instructions(decide, speak)`
comes in three flavours — `WIKI` (talk page, editor), `TALK` (co-present colleagues), `MESSAGE`
(private DM) — sharing one JSON field spec and reflection rules. `agent.py` no longer mentions
"Wikipedia" or "editor": the payload key is `speaker`, the system prefix is `You are <name>.
<persona>`, and the prompt kind is whatever the session passes in.

**`Participant.last_seen` is a count of utterances already read, not a tick.** It lets an agent
see a reply posted earlier in the same tick and makes `event_driven` and the `no_new_posts`
short-circuit correct. A failed gate or a lost bid is final: the agent judges again only when
someone posts something it has not read, and a 15-minute tick holds several exchanges because
`turns_per_tick` rounds each let everyone answer what was just said (plan §1-7). The field moved
off `Agent`: the agent gets `seen` as an argument and stays free of per-thread state.

**`agent/` is spec + state + memory + plan + intent methods (A-4 done).** `Agent(spec, config,
llm)` — the whole `Config` comes in, so prompt knobs, §2-6 weights and memory parameters are read
from it and tests vary them by building a `Config`. `agent/state.py`: mutable `AgentState(stress ·
mood · expression · relations{name → Relationship(relation · grievances · summary ·
last_interaction_tick)})` with the §1-7 arithmetic: `apply_outcome(outcome, cfg, tick)` returns the
relation delta per other (`w_valence · mean received valence − w_structural · [refused or
ignored]`, `× public_mult` when public; stress `+= w_arousal · Σ arousal + w_structural · [refused]`;
`rebutted`/`opposed` only create the relation entry — no weight for them in §2-6) and
`end_tick(recent_valences, cfg)` decays stress by `stress_decay` and sets mood to the mean valence
of records in the last `mood_window` ticks (0 when none). Work itself wears: a tick whose `work`
action went through adds `p_work` (the loop passes `worked`), so it has no decay. Stress from outside the work: an open
evaluation season adds `p_evaluation_season` per tick, and `apply_evaluation(rating)` adds
`p_evaluated · (1 − rating)` to the rated agent once (the loop also leaves them an observation).
Stress slows work instead of stopping it: `work_rate(cfg) = 1 − stress_work_penalty · stress`
is the effort one `work` tick adds (`Task.worked` is a float; `remaining` rounds up). Stress never
bursts: every rise goes through `_press`, which scales it by `1 − stress`, and one tick's work
pressure is capped at `p_max`. It shows a little in talk: from 0.4 the conversation payload
carries `stress: "medium"|"high"` (`stress_band()`, absent when calm), and the office
`Instructions` (not `WIKI`) say it makes the speaker curter, never uncivil; the act prompt says
the same of an action's `text` (messages, reports). Each act judgement also sees
`recent_actions`: my last `RECENT_KEPT` actions, plan-followed or judged, a repeat merged into
one entry with a tick range and a refusal's reason marked on it (persisted in the checkpoint). The
day is planned at arrival and the rest of it re-planned (`plan_day(view, tick, reason)`, payload
`replan` + `plan_so_far`, `lunch` only while ahead) when `replan_reason` says so: once at the
first free afternoon tick, and when my own tasks changed since the last plan (newly mine, newly
workable, back from review), at most every `REPLAN_COOLDOWN` ticks. The loop runs replans in
parallel before act and logs them as `plan` actions with their `reason`. A scenario's
`default_deliverable` gives every task without its own a document (`p0_documents`). In an agent's
view a finished task carries only its `record`, without the document (that reaches dependants
through `inputs`), and the plan payload leaves finished tasks out: the repeats cost +36% tokens. An agent sees
only its own tasks (owner, contributor, helper), reviews waiting for its sign-off and unowned
tasks it may assign; no `task_board`, and the environment's `blocked`/`workable` lists and each
task's `status` stay out of every prompt (`_HIDDEN`). What it can work on is its own form memory,
`task_notes` (`_notes`: `can_work`, `waits_on` with owners, `since`, `noted_tick`, `how` =
assigned | notice | refused | worked, `why`): briefed from the view the first time a task is its
own (`_known`), updated by `notice_done` (the loop's `_notice` when a prerequisite is done or
approved), by a work refusal and by its own work, and persisted in the checkpoint. The agent's plan
logic runs on `_known(view)`, its notes, while stress pressure still reads the environment. Act
and conversation payloads carry `relations` for the people in them (relation when |r| >= 0.1, the
last two grievances, the summary; neutral people left out). A scenario names its company
`preset` and `language`: `p0_kickoff_ko` / `p0_documents_ko` run the Korean preset
(`large_korean_enterprise_20_ko`: Korean personas, roles, task, project and step names,
documents and agendas, same ids, graph and timing) with `language: Korean`. `r10_documents_ko`
is the repeat-test cut: `p0_documents_ko` on `korean_enterprise_10_ko` (ten of the Korean
personas: product strategy 001-003, software 005/006/008, experience 011/013, quality 014/015;
the same 15 tasks with owners, reviewers and RACI redrawn over them), one day with a 16-tick
critical path and four projects (P1, P3, P4, P12). A preset has 20 agents or a 10-agent cut;
the DISC 5/5/5/5 lock holds for the 20, and `hds_initial` relations keep the pairs present.
`r10_midweek` is r10_human as one day of a project already under way (Tuesday of week three,
`start_weekday: 1`, release Thursday): r10's day ran the whole project from nothing, so at most a
quarter of the office's time had work in it. A scenario's `initial` starts tasks finished (with
document, summary, approver; `done_tick` -1, "yesterday") or partly worked; `extra_tasks` add a
person's routine work (owned, no sign-off) and work that comes in during the run (`arrives`, a
global tick: unknown and refused before it, then unowned for whoever may assign its
`assign_scope`; an `assign` takes only unowned work, so a second assigner the same tick is told
who has it); `backstory` lines are how things stood that morning, on the persona card. Department ids stay
English (the office map and project rotation key on them); `department_names` gives the Korean
names personas are told in (`PERSONA_FORMS`). Engine-written text (refusal reasons, "I chose
to …" records, the day plan heading) stays English. A scenario's `materials` (task id → text)
gives each task what the office has on it to work from (facts, figures, constraints;
`TaskSpec.materials` → `TaskView.materials` while the task is open, and always in the summary
call); `p0_kickoff_ko` has them for all 81 tasks. The view carries `clock` ("HH:MM", 09:00 plus 15
minutes a tick). Prompts ask for concrete answers: a time estimate when asked when something will
be done, a stated working assumption instead of "unconfirmed" (act, office speech via `_COMMIT`,
documents and summaries may use figures from the materials). The act payload also carries
`can_work_now` (from the notes; "work only for one of them") and the plan as blocks with their
end tick, the current one marked and a blocked work block marked with what it waits on;
prerequisite `inputs` carry their `lifecycle` (written work may still wait for approval), each
`waits_on` entry its `ask_again_tick`, and a refused action is remembered (importance 6).

**`prompt_style: human`** (`Config.prompt_style`, a scenario field; `r10_human`): the LLM-facing
layer of act, plan, decide and speak is replaced by `agent/human.py`, the engine untouched
(`docs/agent-context-research.md`). `Directory(config)` holds the office's common knowledge
(display names, team, role, position, tenure, task titles, who was given which task);
`situation()` renders only what the person knows as narrative: my tasks with due clock
times, remaining effort in minutes, what each waits on and whose (from the notes, never another
task's lifecycle or progress), finished inputs only, reviews waiting for me, what I did and the
gist of what I asked (not my words), refusals in words (`Directory.reason`), memories and engine
text with names and titles for ids (`humanize`). The system prompt is human norms (only what you
saw or were told, no re-asking every tick, idle like a person, answer, `CANDOR`), the kinds in
words, speech rules (names, no codes or system words), a persona card (`AgentSpec` now carries
`team`, `communication_style`, `pressure_response`, `conflict_style`, `relationship_notes`) and
the directory. Since 2026-11-19 these are layered for the prompt cache: `shared_prefix` (the
`PERSONA_ANCHOR` role-immersion rules, norms, speech rules, the whole company roster) opens every
act, plan, decide and speak system prompt, then the call's head, then the persona card; the
conversation `CANDOR` now says to stay within workplace bounds rather than "polite" (see
*Recent* above). Replies choose from enums of open task titles (not my own work awaiting sign-off),
names (a talk: only people here), places and, for a plan, clock times; `to_action`/`to_plan` map
them to ids; `prepare` (look ahead at a waiting task) is a rest to the engine, and in a plan a
work block on that task; `fit_lunch` moves an eat block onto lunch. The situation lists today's
conversations by their last two lines (`talked`, from my utterance memories). Conversations are
lines `#n 이름: 말` with a one-line brief of my work and the earlier talks with the same people
(`human_instructions(language)` in conversation.py, chosen by the loop); `decision_from` maps the
label to the utterance id. The words follow the scenario's `language`: `agent/human_ko.py` for
Korean, `agent/human_en.py` otherwise (another language is named in the speech rules); both have
the same names, and `human.fill` turns a Korean particle mark like `⟨이/가⟩` into the form that
fits. `p0_human` is `p0_documents` (English) in this style. Reviews waiting for me come before my
own work, with what waits on them (one I helped with is marked so and not listed again as my
work; the owner who must close their own is told so); an assignment's people may be anyone (not only who is here)
and the owner named again among them is dropped. A conversation prompt starts with the time and
names any review the other person has asked of me.
`ENGINE_PAYLOAD` carries the engine payload beside the narrative so the demo backend still
answers, in the engine's shape, which the converters pass through. Memory records keep their
engine templates and are humanized when rendered; a judged action is remembered in words
(`remembered`). Summaries, documents, appraisals and reflections keep the engine prompts.

**`conflict-probe`** (`probe.py`, cases in `probes/`): put one agent (a list, or `all`) in a
tick you describe and ask the real model K times. A case names a world (`base: {run, day}` for a
run's day-end checkpoint, or `{scenario, warmup}` fast-forwarded with the demo), `world.tasks`
overrides, and `context` (place, inbox, rejected, notes, plan, recent_actions, relations,
stress, memories); `expect` rules and `refused: false` (would the office refuse it?) score each
answer. Only the judged call is paid (embeddings aside); `--dry` prints the exact prompt;
`--variant` tries an engine change without editing it; `call: speak` with `speak: {meeting,
agenda, before}` asks for one turn in a conversation instead (`probes/kickoff/`). Paid probes need
`ALLOW_PAID_API_EXPERIMENTS=1`. `agent/memory.py`: `MemoryStore` keeps
immutable `MemoryRecord`s in memory (`id = "<agent>:<n>"`, `self_relevance = 1` when I am a subject
or `about_my_task`), queues `pending_writes` and a `retrieval_log` that the loop `drain()`s once per
tick for `storage.py`; embeddings are the loop's (`pending_texts()` → `set_embeddings()`, kept as
float64 numpy arrays — `storage.py` and `EmbedCache` pack blobs with `tobytes`/`frombuffer`);
`retrieve(query, vector, tick, mood, k)` scores min-max-scaled recency (`recency_decay ^ (tick −
last_access)`) + importance + cosine relevance (one matrix product over the records that have a
vector) + `alpha_mood · |valence|` when mood and valence share a sign, takes the top k by
`np.lexsort` (highest score, then newest record), bumps `last_access` and logs
`{tick, query, ids}`; `reflections(k)` is the wiki
`memory_mode` channel (`none | summary | full` → `k = 0 | 1 | None` over `type=reflection`
records); `due_reflection()` (cumulative importance of non-reflection records ≥
`reflect_threshold` — the trigger counts events perceived, not thoughts about them) and
`due_relation_reflections()` (a subject's cumulative valence ≤ `relation_reflect_threshold`)
trip `reflect(tick, mood, about=None)`: questions → per-question retrieval → `Insight`s stored as
`reflection` records citing `evidence` ids (unknown ids dropped); a relation reflection asks one
fixed question about that person. Only `reflect` calls the LLM here. `agent/agent.py`:
`plan_day(view, tick)` (one LLM call → `PlanItem` blocks + a `plan` record), `perceive(view,
tick)` (faces → `observation` records at `observation_importance` with the label's valence; inbox
messages → records with valence 0; no LLM), `act(view, tick)` (follows the current plan block
with no LLM call and `importance 1`; when `inbox · rejected · blocked · unanswered` is non-empty
or the plan is exhausted it asks the LLM with `{"view", "manager", "plan", "memories"}` and
records the reaction as an `action` record; a block the environment refused is dropped — its
verdict stands — unless the refusal is only that the block's task still waits on a prerequisite,
in which case the block stays and is followed when the task is free), `decide` (payload gains
`memories`, the reflection becomes a `reflection` record whose subjects are the unread speakers),
`speak` (reuses the last retrieval), `observe(...)` (the loop's hook for utterance records),
`apply_outcome(outcome, tick)`
(state rule + a grievance `observation` record whose id goes on `Relationship.grievances`; returns
`outcome` event rows `{a, b, relation_delta, grievance}`), `end_tick(tick)` (state + reflections;
a relation reflection's first insight becomes `Relationship.summary`), `snapshot()`. Retrieval
embeds the query through `llm.embed` only when the store already has vectors — only the loop makes
them, so wiki runs never embed and never carry `memories`. The act and plan instructions live
here, session instructions in `conversation.py`. `PROMPT_VERSION` is `"4"` (2026-09-21): the
first real-API day put task *descriptions* in `task` (30 of 57 refusals; a refused plan block is
dropped, so Alex lost the day's work blocks and `spec` never finished) and never chose `talk`
(0 of 198 actions — no live session, no outcomes). Both prompts now share `_KINDS`, one line per
kind with its arguments and what it does (`task` = a task `"id"`, `target` = a name from the
payload, `talk` = everyone `present`, `chat` = today's thread, `report` = the manager's name), the
plan prompt says when lunch is (four ticks from mid-day) and that eating is silent, so company
comes from a `talk` block, and the plan payload carries `manager`. Probed on the real backend:
task ids and names all valid, five of six agents plan a lunch `talk`.

**`persona_placement` decides where the persona text goes, not what it says.** `system`
(default since A-1) prefixes both instruction strings with `You are the editor <name>. <persona>`;
`payload` keeps the persona as a JSON field. Presets `gpt-luna` and `gpt-luna-irrational` pin
`payload` to stay reproducible; `conf/scenario/*` follow the default. Since `"3"`
(A-2) the decide prompt asks for the four session fields and no longer tells the agent to
"revise earlier impressions" or that "prior impressions can be mistaken" — it keeps the concerns
that still matter.
Session-type instructions live in `conversation.py`; `agent/agent.py` does not hard-code
"Wikipedia talk-page" / "editor".

**Seed path resolution** (`cli.simulate`): `seed_file: null` uses the bundled
`conf/seeds/example.json`; other values resolve against `HydraConfig.runtime.cwd`. A seed holds
one or more utterances (`storage.parse_seed`, A-3): a session starts from its first utterance or
message, timestamps are the ticks those posts were made at, and the run continues from the last
one. `cga.extract_seeds` still writes two-utterance, tick-0 seeds; the editor validates through
the same `parse_seed`.

**`cga.extract_seeds` reads a local CGA corpus without importing ConvoKit.** Preserves matched
pairs within one split, excludes section headers, takes the chronological first two comments,
refuses existing output. Keep raw CGA data outside any `runs/**/corpus/` directory. Unchanged in A.

**LLM failure is never recorded as silence.** API errors, malformed decision JSON and truncated
replies raise `LLMError`/`ValueError`. In a wiki run `cli.simulate` turns them into
`SystemExit`; a failed run leaves Hydra logs but no corpus. In a company run an `LLMError`
pauses at the last day-end checkpoint instead (see *Checkpoint and resume*); a `ValueError`
still fails. `save_run` stages into a sibling temporary directory then renames to `corpus/`.
Scoring requires all corpus files and a completed stop reason; `max_days` is accepted since A-6.

**Two backends behind one `LanguageModel` protocol: `complete` and `embed` (A-2).**
`complete(system, prompt, model, temperature, json_mode, schema=None)`: every JSON reply names
its pydantic model (`Action · Decision · DayPlan · Questions · Insights` — all root objects) and
`OpenAIBackend` sends it as a strict `json_schema` response format (`llm.strict_schema`: every
property required, optional ones nullable, no `default`/`title`; identical to the SDK's own
converter minus those two keys), so the decoder cannot produce a wrong shape; the reply is still
the JSON text and the caller still `model_validate_json`s it, because cross-field rules (`work`
needs a task) are pydantic validators the schema cannot express. `Agent._ask` asks once more
with the validator's complaint as `previous_reply_error` in the payload (real-day3 t0: the
manager, who owns no task, planned `work` with `task: null`); a second invalid reply raises
`ValueError`, and `cli._company_run` pauses on it like on an `LLMError`. `OpenAIBackend` wraps Chat Completions
(plain JSON mode when no schema) and the Embeddings API for `embed` (`Config.model_embed`, optional — only memory retrieval embeds, so wiki runs and the old
presets leave it unset and `embed` raises `LLMError` if called without it), reads
`OPENAI_API_KEY` from the launch directory's `.env` at call time (Flex processing, 429 handling,
the shared rate gate and stop handling: see *Recent* at the top of this section), accumulates
usage per role
(`decide · speak · embed`) into `usage.json` / `run.json.llm_usage`, enforces `max_total_tokens`
(soft, may overshoot one response) and `max_input_chars` (hard, no truncation). `DemoBackend`
is rule-based and never an observation: `embed` is a sha256 → 32-dim unit vector, and
`complete` reads the prompt kind off the payload's **top-level keys** — this is the contract the
real prompts (A-4) must keep: `view` present → **act** (`{"view": View.model_dump(),
"manager": id | null, …}` → `Action` JSON); `tasks` present without `view` → **daily plan**
(`{"speaker", "day", "tick", "last_tick", "place", "places", "tasks": [TaskView…], …}` →
`{"plan": [PlanItem…]}`: move to the first desk/office, the two most urgent tasks split around a
one-tick lunch `eat` then a `talk` block at the food place — lunch starts at `first + (last + 1
− first) // 2`, the same tick as `loop.phase_of` — work until `last_tick`; the closing tick is
left unplanned so the end of the day is a judgement); `question` present →
reflection **insights** (one `Insight` citing the records about the person named in the question);
`records` present without `question` → reflection **questions** (one per person seen, most
negative first); `utterances` present → session **decide** (`json_mode=True`, replies to the last
utterance, `expression` from optional `stress`/`mood` keys) or **speak** (`json_mode=False`, one
fixed line). Act rules, in order:
`lunch` → `talk` when at a pantry/cafeteria with someone `present`, else `eat` there (`place`
set, so the environment moves the agent first); a `blocked` entry waited exactly
`blocked_report_ticks` → `report` to `manager` (skipped when null), exactly
`blocked_nudge_ticks` → `message` its `owner` (exact ticks, not ≥, so a stateless demo does not
spam every tick); else `work` on the earliest-due unfinished task that is not itself blocked;
else `rest`. `expression_for(stress, mood)` is the fixed band table, first row wins: stress ≥ 0.7
anxious · mood ≤ −0.6 angry · mood ≤ −0.3 annoyed · stress ≥ 0.4 tired · mood ≥ 0.5 amused ·
mood ≥ 0.2 pleased · else neutral; an act's `valence` is the label's table value and `arousal`
its magnitude. `llm.py` stays one file; no call cache in A (caching `temperature 0.8`
completions would collapse "3 runs per condition" into one).

**`dashboard.py` does not import the engine.** Live mode starts `python -m conflict_sim.cli` as
a subprocess with `live=true`; Streamlit polls `live.json` every 0.5 s. `settings.py` is the
named-settings editor over `conf/experiments/<name>/{config.yaml,seed.json}`; it shares
`storage.parse_seed` with the CLI, freezes a draft under `runs/live/<id>/inputs/` before launch,
and never starts generation on load/save. UI tests use Streamlit AppTest.
`settings.py` is **frozen** — wiki presets only; company scenarios are YAML, not edited in
the UI. Do not add new `AgentSpec` fields to the editor. `dashboard.py` changes come in C
(session picker, expression timeline, per-session CRAFT via Altair) and it still never imports the
engine; spatial replay is the Phaser viewer (B), which talks to the engine only over websocket.

**ConvoKit must be 3.x, and `torch` must be imported first.** 4.x's `forecaster/__init__.py`
hard-requires `unsloth` (NVIDIA/Intel GPUs only), so CRAFT cannot load on Apple Silicon. In 3.x
CRAFT is exported only when `"torch" in sys.modules`, so `score.forecast_corpus` imports torch
before anything from `convokit.forecaster`. `craft_tokenize` is the 2.x API and no longer exists.

**`score.py` reads finished corpora or live public snapshots and imports nothing from the
package.** Generation and measurement stay separate (design §6): the scorer can be swapped without
re-running, and no score feeds back into generation. `conflict-score --live RUN` builds an
in-memory corpus from public fields only. The optional `craft` integration test needs
`CONFLICT_CRAFT_INTEGRATION=1` and real cached weights.
Since A-6 one corpus holds many conversations (one per session) and `scores.json` carries
`sessions: {id: metrics}` + `summary` next to the whole-run `metrics`; `forecast_public` takes
`conversation_id` (default: the first row's id, the wiki live case).

**On-disk vs. in-memory field name:** ConvoKit's loader expects `reply-to` in
`utterances.jsonl`, while the Python models use `reply_to`. `save_run` renames on write.

## Ordering rules

`bidding` evaluates every agent against the same conversation snapshot, picks the single highest
`urge` (ties broken by the seeded RNG), then applies the probability gate — a loser of the gate
means *nobody* posts that round. The gate is `urge × availability`, except in a two-person
session (a talk or chat with one other person), where it is `urge` alone: availability is how
free one is to join a group's talk, not whether one answers the person who spoke to you
(r10_human-v2: 11 of 24 talks ended unanswered after replies with urge 0.99 lost the draw). `round_robin`, `random` and `event_driven` allow several posts
per round, and later agents immediately read earlier ones. `event_driven` reads the seed on its
first evaluation, then reacts only to a direct reply or an exact `@name` mention.
`random_seed` fixes only ordering and probability draws; real LLM responses stay non-deterministic.
A tick is 15 simulated minutes and `Session.step(tick)` repeats the rule `turns_per_tick`
times (talk 12, DM live 12; meeting 16 in C). `max_ticks`/`max_utterances` keep their meaning
inside the wiki wrapper.

## Scope

Wiki simulator: stages 1–5 of [docs/conflict-sim-design.md](docs/conflict-sim-design.md), private
reflection memory, persona placement, live scoring (pending-decision retries were removed on
`master` on 2026-09-21; the `wiki` branch keeps them). Experiments so far
(`docs/*-experiment.md`, 2026-09-15): attacks appear only with `persona_placement: system`, and
CRAFT stayed below threshold — the rational-persona baseline with system placement is the control
for everything that follows. The bundled seed is handwritten English, not CGA data; demo output is
not evidence about conflict rates or LLM behaviour.

Company simulation: phase A complete (plan §6 items 1–8). Known gaps to close in C-13, not now:
the demo manager never `assign`s the unowned task; `Outcome.refused/ignored/rebutted/opposed`
are never filled; no overtime phase; no shock schedule (`Event.kind = "shock"` exists, nothing
emits it); `stress` rises only through outcomes (no deadline term); `dashboard.py` cannot show
a company run; a `chat` to a busy partner is refused rather than answered asynchronously.

## H3 final-validation preparation (2026-10-05)

`token_efficiency_final_validation.py` isolates query-cache effects with RAM-only completion/
memory-write replay; ON query embeddings still call the configured backend on misses.
Retrieval scoring-context/vector/ranking/result metadata and completion prompt hashes support
exact comparison. Demo 8/32-tick and local SDK fixtures pass; no paid API was executed.
Paid execution requires explicit approval plus the environment gate, isolated cold caches,
maximum ticks and a shared conservative reservation budget. Replay is an experiment device,
not production completion caching or an independent stochastic-run outcome study.
See `docs/research/token_efficiency_final_validation_plan.md` for interpretation and limitations.

## Domain-informed weekly scenario (2026-10-14)

`r10_enterprise_weekly` is an opt-in six-workday, ten-agent scenario: 09–18 work,
13–14 lunch, daily standup, Friday weekly direction review, two offstage Monday
executive reports, and a priority-change/WBS chain. `WeeklyOperations` reserves
calendar obligations, limits simultaneous rests to three, and follows blocked-work
requests in working time across days. Existing scenarios keep their prior defaults.
`accepted_activity` records distinguish breaks from preparation and interrupted rests.
Run `python scripts/weekly_operations_validation.py --output runs/new-week-preview`
for a demo-only audit. Role ratios and formal-help reporting remain prompt norms,
not enforced quotas or consent machinery. See `docs/research/enterprise_weekly_operations.md`.
