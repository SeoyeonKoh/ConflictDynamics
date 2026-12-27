"""Validated shapes: run configuration, LLM exchanges, and ordered reply trees.

Every model here is an immutable IO schema shared by `environment/`, `agent/` and the loop; mutable
runtime state (task progress, stress, relations) lives as a dataclass in the package that owns it.
Timestamps are simulation ticks, not wall-clock times; a tick is global and never resets at day end.
"""

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

NonEmptyText = Annotated[str, StringConstraints(pattern=r"\S")]
Probability = Annotated[float, Field(ge=0, le=1)]
Valence = Annotated[float, Field(ge=-1, le=1)]
Importance = Annotated[float, Field(ge=1, le=10)]
Tick = Annotated[int, Field(ge=0)]

Expression = Literal[
    "neutral", "pleased", "amused", "surprised", "tired", "anxious", "annoyed", "angry"
]
# The face an agent shows others; an observer records the label's valence, never the emoji.
EXPRESSION_VALENCE: dict[Expression, float] = {
    "neutral": 0.0,
    "pleased": 0.5,
    "amused": 0.8,
    "surprised": 0.0,
    "tired": -0.3,
    "anxious": -0.5,
    "annoyed": -0.6,
    "angry": -0.9,
}

ActionKind = Literal[
    "move", "work", "rest", "eat", "talk", "message", "chat", "gossip",
    "assign", "request", "approve", "reject", "evaluate", "report", "help", "ask_help", "leave",
    "propose_allocation",
]  # fmt: skip
Authority = Literal["assign", "approve", "reject", "evaluate"]
SessionKind = Literal["talk", "message", "meeting", "private"]
Phase = Literal["arrival", "morning", "lunch", "afternoon", "closing", "overtime"]
LUNCH_TICKS = 4  # one hour from mid-day; the loop's phases and the plan check share it
PlaceKind = Literal["desk", "office", "focus_room", "meeting_room", "pantry", "cafeteria", "lobby"]
# Where `work` is allowed; the environment enforces it, and a planned work block walks there first.
WORK_PLACES: frozenset[PlaceKind] = frozenset({"desk", "office", "focus_room"})
# Where a `rest` is a break: it recovers `break_recovery` stress on top of the usual decay.
BREAK_PLACES: frozenset[PlaceKind] = frozenset({"pantry", "cafeteria", "lobby"})
# Arguments each Action kind must carry; anything else the kind may leave unset.
ACTION_ARGUMENTS: dict[str, tuple[str, ...]] = {
    "move": ("place",),
    "work": ("task",),
    "talk": ("targets", "text"),
    "message": ("target", "text"),
    "gossip": ("target", "subject", "text"),
    "chat": ("target",),
    "assign": ("task", "target"),
    "propose_allocation": ("task", "target", "text"),
    "request": ("task",),
    "approve": ("task",),
    "reject": ("task",),
    "evaluate": ("target", "text", "rating"),
    "report": ("target", "text"),
    "help": ("task",),
    "ask_help": ("task", "text"),
}


class ValidatedModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Utterance(ValidatedModel):
    id: NonEmptyText
    speaker: NonEmptyText
    text: NonEmptyText
    reply_to: str | None
    timestamp: Tick
    source_kind: Literal[
        "generated_speech", "agenda", "administrative_record", "intervention_statement"
    ] = "generated_speech"


class Decision(ValidatedModel):
    """One in-session judgement. The record axes ride along so no scoring call is needed."""

    urge: Probability
    reply_to: str | None
    reflection: NonEmptyText
    expression: Expression  # the face shown while judging; may differ from what is felt
    importance: Importance
    valence: Valence
    arousal: Probability


class Action(ValidatedModel):
    """What an agent does this tick. The LLM's output; `Environment.apply` judges validity."""

    kind: ActionKind
    target: NonEmptyText | None = None  # another agent
    targets: list[NonEmptyText] = []  # who a talk is with; only they join
    place: NonEmptyText | None = None
    task: NonEmptyText | None = None
    text: NonEmptyText | None = None
    subject: NonEmptyText | None = None  # person discussed by a hearsay message
    rating: Probability | None = None  # simulation KPI input, never a real-company score
    expression: Expression
    reflection: NonEmptyText
    importance: Importance
    valence: Valence
    arousal: Probability

    @model_validator(mode="after")
    def check_arguments(self) -> Self:
        missing = [n for n in ACTION_ARGUMENTS.get(self.kind, ()) if not getattr(self, n)]
        if missing:
            raise ValueError(f"{self.kind} needs {', '.join(missing)}")
        return self


class PlanItem(ValidatedModel):
    """One block of a flat daily plan: what to do until which tick, executable without an LLM."""

    kind: ActionKind
    target: NonEmptyText | None = None
    targets: list[
        NonEmptyText
    ] = []  # a talk block may leave this open: who is there is judged then
    place: NonEmptyText | None = None
    task: NonEmptyText | None = None
    until: Tick  # the block ends before this global tick
    text: NonEmptyText
    subject: NonEmptyText | None = None
    rating: Probability | None = None

    @model_validator(mode="after")
    def check_arguments(self) -> Self:
        needed = [n for n in ACTION_ARGUMENTS.get(self.kind, ()) if n not in ("text", "targets")]
        missing = [n for n in needed if not getattr(self, n)]
        if missing:
            raise ValueError(f"{self.kind} needs {', '.join(missing)}")
        return self


class DayPlan(ValidatedModel):
    """The `plan_day` reply. Every LLM reply is an object: strict decoding needs a root object."""

    plan: list[PlanItem]


class ScopedAuthority(ValidatedModel):
    kind: Authority
    scope: NonEmptyText


class AgentSpec(ValidatedModel):
    name: NonEmptyText
    persona: NonEmptyText
    stance: NonEmptyText | None = None  # Short observer label; never passed to the LLM.
    availability: Probability = 0.7
    # Company fields; wiki presets leave them unset. DISC is a style, never a rationality knob.
    disc: Literal["D", "i", "I", "S", "C"] | None = None
    department: NonEmptyText | None = None
    title: NonEmptyText | None = None
    role: NonEmptyText | None = None
    reports_to: NonEmptyText | None = None
    skills: list[NonEmptyText] = []
    display_name: NonEmptyText | None = None
    career_level: Literal["CL1", "CL2", "CL3", "CL4"] | None = None
    position: NonEmptyText | None = None
    job_family: NonEmptyText | None = None
    hobbies: list[NonEmptyText] = []
    tenure_band: NonEmptyText | None = None
    project_goal: NonEmptyText | None = None
    work_priority: NonEmptyText | None = None
    authorities: list[ScopedAuthority] = []
    # The persona's own words, for the human prompt style's persona card (company presets only).
    team: NonEmptyText | None = None  # the department as people call it
    communication_style: NonEmptyText | None = None
    pressure_response: NonEmptyText | None = None
    conflict_style: NonEmptyText | None = None
    relationship_notes: NonEmptyText | None = None
    backstory: list[NonEmptyText] = []  # how things stand when the run opens, as this person knows


class TaskSpec(ValidatedModel):
    """A task as the scenario states it. Progress and status live on `environment/org.py: Task`."""

    id: NonEmptyText
    description: NonEmptyText
    effort_ticks: int = Field(ge=1)
    due: Tick
    difficulty: int = Field(default=3, ge=1, le=5)
    owner: NonEmptyText | None = None
    depends_on: list[NonEmptyText] = []
    skills: list[NonEmptyText] = []
    contributors: list[NonEmptyText] = []
    reviewers: list[NonEmptyText] = []
    named_review_only: bool = False  # peer content review; manager escalation still applies
    revision_effort_ticks: int = Field(default=1, ge=1)
    track_revision_cost: bool = False
    track_cost_workers: bool = False
    handoff_to: list[NonEmptyText] = []
    authority_scope: NonEmptyText | None = None
    # A deliverable: the document finishing the task produces (its form) and what review checks.
    artifact_type: Literal["proposal", "decision_record", "execution_result"] | None = None
    deliverable: NonEmptyText | None = None
    criteria: NonEmptyText | None = None
    required_document_facts: list[str] = []
    forbidden_document_patterns: list[str] = []
    # What the office has on the task to work from: facts, figures, constraints (scenario text).
    materials: NonEmptyText | None = None
    group: NonEmptyText | None = None  # the department project it belongs to, if any
    cross: bool = False  # done for another department's project: a cross point
    # Work that comes in during the run (a support escalation, a request from above): until
    # this global tick nobody knows of it; it arrives unowned unless an owner is set.
    arrives: Tick | None = None


class TaskStart(ValidatedModel):
    """Where a task stands when the run opens on a project already under way: finished (with
    the document it left and who signed it off) or partly done."""

    state: Literal["done", "in_progress"]
    worked: float = Field(default=0, ge=0)  # ticks of effort done, for a task in progress
    summary: NonEmptyText | None = None
    document: NonEmptyText | None = None
    approved_by: NonEmptyText | None = None


class PlaceSpec(ValidatedModel):
    id: NonEmptyText
    kind: PlaceKind
    capacity: int | None = Field(default=None, ge=1)  # None: unlimited


class OfficeConfig(ValidatedModel):
    places: list[PlaceSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def check_unique_ids(self) -> Self:
        if len({place.id for place in self.places}) != len(self.places):
            raise ValueError("Place ids must be unique")
        return self


class OrgConfig(ValidatedModel):
    departments: list[NonEmptyText] = Field(min_length=1)
    titles: dict[NonEmptyText, list[Authority]] = Field(min_length=1)
    tasks: list[TaskSpec] = []  # Static in A; a manager LLM generates them in C (plan §6 row 13).
    # Most people on one task: owner, contributors and helpers who joined it (0: no helping).
    max_task_workers: int = Field(default=0, ge=0)
    # Unowned tasks appear (role "assigner") to whoever may assign them: a kickoff hands them out.
    show_unowned: bool = False
    initial: dict[NonEmptyText, TaskStart] = {}  # tasks already finished or begun at tick 0

    @model_validator(mode="after")
    def check_task_references(self) -> Self:
        ids = [task.id for task in self.tasks]
        if len(set(ids)) != len(ids):
            raise ValueError("Task ids must be unique")
        for task in self.tasks:
            for dependency in task.depends_on:
                if dependency not in ids or dependency == task.id:
                    raise ValueError(f"Task {task.id} depends on unknown task {dependency}")
        pending = {task.id: set(task.depends_on) for task in self.tasks}
        completed: set[str] = set()
        while pending:
            ready = {task_id for task_id, deps in pending.items() if deps <= completed}
            if not ready:
                raise ValueError("Task dependency graph must be acyclic")
            completed.update(ready)
            pending = {task_id: deps for task_id, deps in pending.items() if task_id not in ready}
        if unknown := set(self.initial) - set(ids):
            raise ValueError(f"Initial state for unknown tasks: {sorted(unknown)}")
        return self


class CalendarBlock(ValidatedModel):
    id: NonEmptyText
    day: Tick
    tick: Tick
    duration_ticks: int = Field(ge=1)
    participants: list[NonEmptyText] = Field(min_length=1)
    kind: Literal["preparation", "external_meeting", "transition", "briefing", "task_review"]
    text: NonEmptyText
    task: NonEmptyText | None = None
    release_when_unavailable: bool = False


class PriorityRevision(ValidatedModel):
    day: Tick
    tick: Tick
    actor: NonEmptyText
    recipients: list[NonEmptyText]
    text: NonEmptyText
    defer: list[NonEmptyText] = []
    expedite: dict[str, Tick] = {}


class WeeklyOperations(ValidatedModel):
    """Opt-in enterprise calendar. Ratios are guidance, never action quotas."""

    lunch_start_tick: int = Field(default=16, ge=1)
    max_breakers: int = Field(default=3, ge=1)
    norms: NonEmptyText
    blocks: list[CalendarBlock] = []
    revisions: list[PriorityRevision] = []


class EnvironmentConfig(ValidatedModel):
    allow_owned_reassignment: bool = False
    protected_deadlines: list[str] = []
    skill_checked_tasks: list[str] = []
    uncapped_review_tasks: list[str] = []
    weekly_operations: WeeklyOperations | None = None
    normal_ticks: int = Field(default=32, ge=1)
    day_span: int = Field(default=32, ge=1)
    office: OfficeConfig
    org: OrgConfig
    # Temporary: ticks before a blocked agent may ask the same blocker's owner again (0: off).
    chase_cooldown_ticks: int = Field(default=0, ge=0)


class ShockSpec(ValidatedModel):
    id: NonEmptyText
    event_id: Literal["E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08", "E09", "E10"]
    kind: Literal[
        "dependency_failure",
        "deadline_compression",
        "resource_loss",
        "evaluation_announcement",
        "information_delay",
        "requirement_change",
    ]
    day: Tick
    tick: Tick  # tick within the normal 32-tick workday
    task: NonEmptyText | None = None
    resource: NonEmptyText | None = None
    agent: NonEmptyText | None = None
    amount: int = 0
    until_tick: Tick | None = None


class MeetingSpec(ValidatedModel):
    id: NonEmptyText
    day: Tick
    tick: Tick
    duration_ticks: int = Field(ge=1)
    organizer: NonEmptyText
    participants: list[NonEmptyText] = Field(min_length=2)
    agenda: NonEmptyText
    place: NonEmptyText
    public: bool = True
    # turn_taking: each in turn judges whether to speak. everyone: all speak once, in order,
    # and a participant busy elsewhere is left out instead of cancelling the meeting.
    rule: Literal["turn_taking", "everyone"] = "turn_taking"


class InterventionSpec(ValidatedModel):
    id: NonEmptyText
    kind: Literal[
        "manager_clarification",
        "workload_redistribution",
        "private_mediation",
        "deadline_adjustment",
        "resource_adjustment",
    ]
    day: Tick
    tick: Tick
    actor: NonEmptyText
    task: NonEmptyText | None = None
    target: NonEmptyText | None = None
    amount: int = 0


class ScenarioConfig(ValidatedModel):
    id: NonEmptyText = "baseline"
    research_question: NonEmptyText = "How does the fixed organization behave without a shock?"
    shocks: list[ShockSpec] = []
    meetings: list[MeetingSpec] = []
    interventions: list[InterventionSpec] = []
    evaluation_season: bool = False
    promotion_slots: int = Field(default=0, ge=0)


class MemoryConfig(ValidatedModel):
    """Retrieval and reflection parameters (plan §2-6). `alpha_mood` is the one free variable."""

    alpha_mood: Probability = 0
    top_k: int = Field(default=10, ge=0)
    recency_decay: Probability = 0.995
    reflect_threshold: float = Field(default=150, gt=0)
    relation_reflect_threshold: float = Field(default=-30, lt=0)
    reflect_window: int = Field(default=100, ge=1)
    reflect_questions: int = Field(default=3, ge=1)
    reflect_insights: int = Field(default=5, ge=1)
    observation_importance: Importance = 3


class CognitiveBiasSpec(ValidatedModel):
    initial_activation: Probability = 0.0
    hostile_attribution: Probability = 0.6
    confirmation: Probability = 0.6
    self_protection: Probability = 0.5
    minimum_returns: int = Field(default=1, ge=1)
    minimum_actual_revision_ticks: int = Field(default=2, ge=1)
    fulfillment_multiplier: Probability = 0.5
    observed_pressure_enabled: bool = False
    exposure_units_for_full: float = Field(default=4, gt=0)


class TaskReviewDecision(ValidatedModel):
    decision: Literal["approve", "reject", "defer"]
    reason: NonEmptyText


class WorkflowSpeechRule(ValidatedModel):
    task: NonEmptyText
    condition: Literal["receipt", "review_decision", "document", "revision_work"]
    pattern: NonEmptyText


class Config(ValidatedModel):
    """The whole resolved run. Hydra composes it; Pydantic validates it."""

    rule: Literal["round_robin", "random", "bidding", "event_driven"] = "bidding"
    max_ticks: int = Field(default=12, ge=1)
    max_utterances: int | None = Field(default=None, ge=1)
    random_seed: int = 7
    n_agents: int = Field(default=4, ge=3)
    # None uses the seed shipped in conf/; a path is absolute or relative to the launch dir.
    seed_file: NonEmptyText | None = None
    agents: list[AgentSpec]
    backend: Literal["demo", "openai", "claude"] = "demo"
    trial_allow_provider_refusal_gaps: bool = False  # preserve refusal as missing observation
    trial_allow_speech_gaps: bool = False  # record unavailable speech; never invent words
    end_tick_exclusive: int | None = Field(default=None, ge=1)
    trial_strict_work_adjustment: bool = False
    trial_safe_plans: bool = False  # opt-in validation of impossible top-manager reports
    live: bool = False
    stream_port: int = Field(default=8765, ge=0, le=65535)
    stream_paused: bool = False
    stream_speed: float = Field(default=1, gt=0, le=100, allow_inf_nan=False)
    stream_map: str | None = None  # Tiled JSON; None uses the packaged small office
    model_decide: NonEmptyText | None = None
    model_speak: NonEmptyText | None = None
    model_embed: NonEmptyText | None = None  # only memory retrieval embeds; wiki runs never do
    # claude runs only: where embeddings come from (the Agent SDK has none) and how many CLI
    # processes may run at once.
    embed_backend: Literal["openai", "local"] | None = None
    claude_max_concurrent: int = Field(default=4, ge=1)
    embed_cache: NonEmptyText | None = (
        None  # sqlite path, relative to the launch dir; shared across runs
    )
    reasoning_effort: Literal["none", "low", "medium", "high", "xhigh", "max"] | None = None
    # OpenAI Flex processing: half price, slower and now and then unavailable (then the call
    # falls back to standard processing). Off with flex=false (Hydra) or --no-flex.
    flex: bool = Field(default=True, strict=False)  # Hydra flex=0 / flex=false both turn it off
    # When Flex is out of capacity: true sends the call on standard processing (full price);
    # false waits for Flex with backoff, never paying standard rates. flex_fallback=0 / false.
    flex_fallback: bool = Field(default=True, strict=False)
    max_tokens_decide: int = Field(default=512, ge=1)
    max_tokens_speak: int = Field(default=384, ge=1)
    max_total_tokens: int | None = Field(default=100_000, ge=1)  # None: no cap
    max_input_chars: int = Field(default=64_000, ge=1)
    temperature: float = Field(default=0.8, ge=0, le=2)
    context_size: int = Field(default=10, ge=1)
    memory_mode: Literal["none", "summary", "full"] = "summary"
    persona_placement: Literal["payload", "system"] = "system"
    language: NonEmptyText = "English"
    weekly_operations: WeeklyOperations | None = None
    start_weekday: int = Field(default=0, ge=0, le=4)  # the run's first day: 0 Monday .. 4 Friday
    # "engine": JSON views and engine field names (the default). "human": what the person knows,
    # told in Korean with names and task titles (agent/human.py, docs/agent-context-research.md).
    prompt_style: Literal["engine", "human"] = "engine"
    task_receipts_enabled: bool = False
    task_cost_evidence_enabled: bool = False
    workflow_receipt_catchup: bool = False
    cognitive_bias: dict[str, CognitiveBiasSpec] = {}
    experience_protocol: bool = False
    cost_attribution_grounding: bool = False
    local_decisions_enabled: bool = False
    decision_scope_grounding: bool = False
    person_attribution_context: bool = False
    incremental_appraisal_calibration: bool = False
    source_grounding: bool = False
    appraisal_evidence_grounding: bool = False
    operational_decision_context: bool = False
    integrated_operational_context: bool = False
    independent_decision_recheck: bool = False
    received_allocation_actions: bool = False
    causal_state_context: bool = False  # own current state, not inferred colleague states
    remaining_work_replan: bool = False  # re-plan when time planned to finish a task fell short
    allocation_authority: str = "HDS-001"
    decision_recheck_min_tick: int = Field(default=38, ge=20, le=64)
    organizational_kpis: dict[str, list[str]] = {}
    workflow_speech_rules: list[WorkflowSpeechRule] = []
    conversation_recall_days: int = Field(default=1, ge=1, le=7)
    conversation_recall_chars: int = Field(default=70, ge=70, le=500)

    # Company world (plan §1-1, §1-7, §2-6). None environment means a wiki run.
    environment: EnvironmentConfig | None = None
    resume: bool = False  # continue a paused run from its last checkpoint (same run dir)
    workers: int = Field(default=1, ge=1)  # threads for LLM judgements; applying stays sequential
    memory: MemoryConfig = MemoryConfig()
    max_days: int = Field(default=1, ge=1)
    ticks_per_day: int = Field(default=32, ge=1)
    overtime_ticks_per_day: int = Field(default=0, ge=0)
    turns_per_tick: dict[SessionKind, int] = {"talk": 12, "message": 12}
    # How a finished session moves relations: "llm" asks each participant to appraise every
    # other speaker (one call each, with a reason); "listener" uses each post's listener
    # judgement from inside the session, with no extra call.
    relation_appraisal: Literal["llm", "listener"] = "llm"
    # outcome → relation. 0.1, not 0.2: with LLM appraisals four warm talks saturated a relation
    # at +1 (0.2 × 0.8 × 1.5 per talk, real-2day-b).
    w_valence: float = Field(default=0.1, ge=0)
    w_structural: float = Field(default=0.15, ge=0)  # a refusal or ignored request
    public_mult: float = Field(default=1.5, ge=1)  # face cost in front of others
    w_arousal: float = Field(default=0.1, ge=0)  # outcome → stress
    stress_decay: Probability = 0.02  # per tick
    break_recovery: Probability = 0  # extra stress recovered by a rest in a break place, per tick
    mood_window: int = Field(default=8, ge=1)  # ticks
    stall_recheck_ticks: int = Field(default=1, ge=1)  # judge a blocked plan block this often
    interrupted_work_rate: Probability = 0.7  # work done in a tick someone pulls you into a talk
    blocked_nudge_ticks: int = Field(default=2, ge=1)  # demo rule: message the owner
    blocked_report_ticks: int = Field(default=4, ge=1)  # demo rule: report to the manager
    no_reply_ticks: int = Field(default=3, ge=1)
    p_blocked: Probability = 0.01
    p_due: Probability = 0.02
    p_overdue: Probability = 0.03
    p_inbox: Probability = 0.01
    p_work: Probability = 0.02  # a tick of work done: the job itself wears, not only its deadlines
    p_max: Probability = 0.04  # the most work pressure one tick adds, however many tasks press
    # The design document intentionally leaves the overtime coefficient undecided. None records
    # overtime without injecting an invented stress effect.
    p_overtime: Probability | None = None
    # Pressure from outside the work itself: an open evaluation season presses every tick, and a
    # rating presses its target once, by p_evaluated × (1 − rating).
    p_evaluation_season: Probability = 0.005
    p_evaluated: Probability = 0.2
    # Stress slows work rather than stopping it: a work tick does 1 − stress_work_penalty × stress
    # of a tick's effort.
    stress_work_penalty: Probability = 0.5
    scenario: ScenarioConfig = ScenarioConfig()

    @model_validator(mode="after")
    def check_relationships(self) -> Self:
        if self.n_agents != len(self.agents):
            raise ValueError("n_agents must match the number of configured agents")
        if len({agent.name.casefold() for agent in self.agents}) != self.n_agents:
            raise ValueError("Agent names must be unique (case insensitive)")
        if self.backend != "demo" and (self.model_decide is None or self.model_speak is None):
            raise ValueError(
                f"Set model_decide and model_speak before using the {self.backend} backend"
            )
        if self.backend == "claude":
            if self.embed_backend is None:
                raise ValueError("Set embed_backend (openai or local) for the claude backend")
            if self.embed_backend == "openai" and self.model_embed is None:
                raise ValueError("Set model_embed for OpenAI embeddings")
        if any(turns < 1 for turns in self.turns_per_tick.values()):
            raise ValueError("turns_per_tick values must be at least 1")
        if self.blocked_nudge_ticks > self.blocked_report_ticks:
            raise ValueError("blocked_nudge_ticks must not exceed blocked_report_ticks")
        self._check_org()
        return self

    def _check_org(self) -> None:
        names = {agent.name for agent in self.agents}
        org = self.environment.org if self.environment else None
        for agent in self.agents:
            if org is None:
                if agent.department or agent.title or agent.reports_to:
                    raise ValueError(f"{agent.name} has org fields but the run has no environment")
                continue
            if agent.department not in org.departments:
                raise ValueError(f"{agent.name}: unknown department {agent.department}")
            if agent.title not in org.titles:
                raise ValueError(f"{agent.name}: unknown title {agent.title}")
            if agent.reports_to is not None and (
                agent.reports_to not in names or agent.reports_to == agent.name
            ):
                raise ValueError(f"{agent.name} reports to unknown agent {agent.reports_to}")
        for task in org.tasks if org else []:
            if task.owner is not None and task.owner not in names:
                raise ValueError(f"Task {task.id} is owned by unknown agent {task.owner}")
            participants = set(task.contributors) | set(task.reviewers) | set(task.handoff_to)
            if unknown := participants - names:
                raise ValueError(f"Task {task.id} references unknown agents {sorted(unknown)}")
        if org is not None:
            task_ids = {task.id for task in org.tasks}
            scenario = self.scenario
            for shock in scenario.shocks:
                if shock.tick >= self.ticks_per_day:
                    raise ValueError(f"Shock {shock.id} tick must be within a workday")
                if shock.task is not None and shock.task not in task_ids:
                    raise ValueError(f"Shock {shock.id} references unknown task {shock.task}")
                if shock.agent is not None and shock.agent not in names:
                    raise ValueError(f"Shock {shock.id} references unknown agent {shock.agent}")
            places = {place.id for place in self.environment.office.places}
            for meeting in scenario.meetings:
                if meeting.tick >= self.ticks_per_day:
                    raise ValueError(f"Meeting {meeting.id} tick must be within a workday")
                if set(meeting.participants) - names or meeting.organizer not in names:
                    raise ValueError(f"Meeting {meeting.id} references unknown participants")
                if meeting.place not in places:
                    raise ValueError(f"Meeting {meeting.id} references unknown place")
            for intervention in scenario.interventions:
                if intervention.actor not in names:
                    raise ValueError(f"Intervention {intervention.id} has unknown actor")
                if intervention.target is not None and intervention.target not in names:
                    raise ValueError(f"Intervention {intervention.id} has unknown target")
                if intervention.task is not None and intervention.task not in task_ids:
                    raise ValueError(f"Intervention {intervention.id} has unknown task")


class MemoryRecord(ValidatedModel):
    """One memory stream entry. Access times live in `MemoryStore.last_access`, not here."""

    id: NonEmptyText
    agent_id: NonEmptyText
    type: Literal["observation", "utterance", "action", "plan", "reflection", "hearsay"]
    description: NonEmptyText
    created_tick: Tick
    importance: Importance
    valence: Valence  # good or bad for me
    arousal: Probability  # how heated
    self_relevance: Probability  # my stake in it
    subjects: list[NonEmptyText] = []
    session_id: str | None = None
    evidence: list[NonEmptyText] = []  # memory IDs for reflections; utterance IDs for appraisals


class Insight(ValidatedModel):
    """One reflection as the LLM returns it; stored as a `reflection` MemoryRecord."""

    text: NonEmptyText
    evidence: list[NonEmptyText] = []
    importance: Importance
    valence: Valence
    arousal: Probability
    subjects: list[NonEmptyText] = []


class Questions(ValidatedModel):
    """The first reflection reply: what to ask about recent memories."""

    questions: list[str]


class Insights(ValidatedModel):
    """The second reflection reply: the answers to one question."""

    insights: list[Insight]


class TaskView(ValidatedModel):
    id: NonEmptyText
    description: NonEmptyText
    owner: NonEmptyText | None
    progress: Probability
    due: Tick
    remaining_ticks: int = Field(default=0, ge=0)
    depends_on: list[NonEmptyText] = []
    status: Literal[
        "unassigned", "ready", "in_progress", "blocked", "review", "done", "overdue"
    ] = "ready"
    # `status` names one state; an overdue task may still be waiting for review, so both show.
    lifecycle: Literal["ready", "in_progress", "review", "done"] = "ready"
    overdue: bool = False
    role: Literal["owner", "contributor", "helper", "reviewer", "handoff", "assigner"] = "owner"
    can_approve: bool = False
    can_reject: bool = False
    helpers: list[NonEmptyText] = []
    help_wanted: bool = False
    summary: str | None = None  # the owner's account of the work, once it reached review or done
    deliverable: str | None = None  # the form of the document this task produces, if any
    criteria: str | None = None  # what review checks the document against
    required_document_facts: list[str] = []
    forbidden_document_patterns: list[str] = []
    materials: str | None = None  # the facts the office has on it, while it is open
    document: str | None = None  # the document itself, once written
    inputs: list[dict] = []  # prerequisites' documents or summaries, for those working on it
    rejections: list[dict] = []  # returns so far, with what was missing
    project: str | None = None  # the department project it belongs to
    cross: bool = False  # a step I do for another department's project
    record: dict | None = None  # a finished task's file: who, when, sign-off, summary


class TaskSummary(ValidatedModel):
    """The owner's account of a task that just reached review or done."""

    summary: NonEmptyText


class TaskDeliverable(ValidatedModel):
    """The document a deliverable task produces, and the account that goes with it."""

    document: NonEmptyText
    summary: NonEmptyText


class HelpWanted(ValidatedModel):
    """Someone else's task that asked for help and still has room for a helper."""

    task: NonEmptyText
    description: NonEmptyText
    owner: NonEmptyText | None
    free_slots: int = Field(ge=1)
    due: Tick


class BlockedTask(ValidatedModel):
    task: NonEmptyText  # mine
    waiting_on: NonEmptyText  # the unfinished prerequisite
    owner: NonEmptyText  # who owns the prerequisite
    since_tick: Tick
    due: Tick  # my deadline
    asked_tick: Tick | None = None  # when I last asked the owner (chase cooldown)


class Message(ValidatedModel):
    sender: NonEmptyText
    text: NonEmptyText
    tick: Tick
    session_id: NonEmptyText
    provenance: Literal["direct", "hearsay"] = "direct"
    subject: NonEmptyText | None = None


class Unanswered(ValidatedModel):
    to: NonEmptyText
    since_tick: Tick


class Rejected(ValidatedModel):
    action: Action
    reason: NonEmptyText


class AllocationOption(ValidatedModel):
    task: NonEmptyText
    observed_owner: NonEmptyText | None
    as_of_tick: Tick
    observed_lifecycle: str
    proposal_id: str | None = None
    proposed_owner: str | None = None


class View(ValidatedModel):
    """Everything one agent may see this tick; the loop assembles it, the agent only reads it."""

    agent: NonEmptyText
    day: Tick
    tick: Tick
    phase: Phase
    place: NonEmptyText
    places: dict[NonEmptyText, PlaceKind] = {}  # where I could move to
    present: dict[NonEmptyText, Expression] = {}  # co-present agents and their faces
    tasks: list[TaskView] = []
    blocked: list[BlockedTask] = []
    help_wanted: list[HelpWanted] = []
    workable: list[NonEmptyText] = []  # my tasks I may work on now, soonest due first
    task_board: list[str] = []  # every finished task, one line each: the official record
    allocation_options: list[AllocationOption] = []
    proposable_tasks: list[str] = []
    last_meeting: list[str] = []  # what was said at my last meeting, while I have work to hand out
    resources: dict[NonEmptyText, int] = {}  # free units per shared resource
    inbox: list[Message] = []
    unanswered: list[Unanswered] = []
    rejected: Rejected | None = None  # my previous tick's Action, if the environment refused it
    clock: NonEmptyText | None = None  # the time of day, "HH:MM"; a tick is 15 minutes from 09:00
    stress: Probability
    mood: Valence


class Appraisal(ValidatedModel):
    """How one person treated me in a conversation that just ended, as I see it."""

    person: NonEmptyText
    valence: Valence
    arousal: Probability
    reason: NonEmptyText


class AppraisalTaskEvidence(ValidatedModel):
    task_id: NonEmptyText
    affected_worker: NonEmptyText
    as_of_tick: Tick


class GroundedAppraisal(Appraisal):
    evidence_ids: list[NonEmptyText] = Field(min_length=1)
    task_evidence: list[AppraisalTaskEvidence]
    new_effect_type: Literal[
        "none",
        "new_information",
        "promise",
        "performed_help",
        "pressure",
        "acknowledgment",
        "other",
    ]
    previously_credited_memory_id: NonEmptyText | None


class GroundedAppraisals(ValidatedModel):
    appraisals: list[GroundedAppraisal]


class Appraisals(ValidatedModel):
    """The appraise reply. Every LLM reply is an object: strict decoding needs a root object."""

    appraisals: list[Appraisal]


class Received(ValidatedModel):
    speaker: NonEmptyText
    valence: Valence
    arousal: Probability


class Outcome(ValidatedModel):
    """Session facts about one agent. `Agent.apply_outcome` turns them into numbers."""

    session_id: NonEmptyText
    public: bool
    received: list[Received] = []  # utterances aimed at me
    refused: list[NonEmptyText] = []  # who refused my request
    ignored: list[NonEmptyText] = []  # who left my request unanswered
    rebutted: list[NonEmptyText] = []  # who contradicted me in front of others
    opposed: list[NonEmptyText] = []  # who sided against me


class Event(ValidatedModel):
    """One `events.jsonl` row. Decisions, actions, task changes, outcomes, shocks: all kinds."""

    tick: Tick
    day: Tick
    kind: Literal[
        "decision",
        "action",
        "rejected",
        "task",
        "outcome",
        "session",
        "shock",
        "evaluation",
        "intervention",
        "overtime",
        "organizational_experience",
        "allocation_proposal",
        "allocation",
    ]
    actor: NonEmptyText
    target: NonEmptyText | None = None
    location: NonEmptyText | None = None
    session: NonEmptyText | None = None
    payload: dict[str, Any] = {}


@dataclass
class Thread:
    utterances: list[Utterance] = field(default_factory=list)

    def __post_init__(self):
        # Rebuild through add() so every thread, however constructed, is validated.
        pending, self.utterances = self.utterances, []
        for utterance in pending:
            self.add(utterance)

    def get(self, utterance_id: str) -> Utterance:
        for utterance in self.utterances:
            if utterance.id == utterance_id:
                return utterance
        raise ValueError(f"Unknown utterance ID: {utterance_id}")

    def add(self, utterance: Utterance) -> None:
        if any(u.id == utterance.id for u in self.utterances):
            raise ValueError(f"Duplicate utterance ID: {utterance.id}")
        if self.utterances:
            if utterance.reply_to is None:
                raise ValueError("Only the first utterance may be a root")
            self.get(utterance.reply_to)
            if utterance.timestamp < self.utterances[-1].timestamp:
                raise ValueError("Utterances must be added in timestamp order")
        elif utterance.reply_to is not None:
            raise ValueError("The first utterance must be the root")
        self.utterances.append(utterance)

    def after(self, tick: int) -> list[Utterance]:
        return [u for u in self.utterances if u.timestamp > tick]
