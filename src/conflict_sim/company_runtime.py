"""Translate a validated company preset into the executable company-world engine."""

import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from .company import CompanyPreset, load_company_preset
from .models import (
    AgentSpec,
    CognitiveBiasSpec,
    Config,
    EnvironmentConfig,
    MemoryConfig,
    NonEmptyText,
    OfficeConfig,
    OrgConfig,
    PlaceSpec,
    ScenarioConfig,
    ScopedAuthority,
    TaskSpec,
    TaskStart,
    ValidatedModel,
    WeeklyOperations,
    WorkflowSpeechRule,
)
from .usage_audit import traced

CONF_DIR = Path(__file__).resolve().parents[2] / "conf"
COMPANY_MAP = Path(__file__).parent / "maps" / "company_office.json"  # the company office

# Derived from the preset's job and authority table. A missing entry means the task completes
# without an authority gate; named reviewers still remain interaction and evidence dependencies.
TASK_AUTHORITY_SCOPE = {
    "T03": "requirements",
    "T04": "experience_design",
    "T05": "architecture",
    "T06": "architecture",
    "T07": "architecture",
    "T08": "architecture",
    "T09": "quality_signoff",
    "T10": "deployment_checklist",
    "T11": "quality_signoff",
    "T12": "launch_plan",
    "T13": "quality_signoff",
    "T14": "release",
    "T15": "release",
}

PLACE_KIND = {
    "lobby": "lobby",
    "office": "office",
    "meeting_room": "meeting_room",
    "focus_room": "focus_room",
    "pantry": "pantry",
    "cafeteria": "cafeteria",
}


class TaskRuntime(ValidatedModel):
    id: str
    effort_ticks: int = Field(ge=1)
    due: int = Field(ge=0)


class ProjectStep(ValidatedModel):
    key: str
    name: str
    effort_ticks: int = Field(ge=1)
    department: str | None = None  # another department's: a cross point; None: the project's own
    after: list[str] = []  # step keys within the same project


class Project(ValidatedModel):
    """A department's own project beside the joint core release. Its steps are owned in rotation
    within the department that does them and signed off by the project's lead; a step another
    department does is a cross point, where the project waits on help from outside."""

    id: str
    name: str
    department: str
    lead: str
    due: int
    start_after: list[str] = []  # core tasks the project waits for
    steps: list[ProjectStep]


class ExtraTask(ValidatedModel):
    """Work beside the preset's workflow and the projects: a person's routine backlog (owned, no
    sign-off) or work that comes in during the run (`arrives`, unowned, handed out by whoever
    may assign `assign_scope`)."""

    id: str
    name: str
    effort_ticks: int = Field(ge=1)
    due: int
    owner: str | None = None
    depends_on: list[str] = []
    assign_scope: str | None = None
    reviewers: list[str] = []
    named_review_only: bool = False
    revision_effort_ticks: int = Field(default=1, ge=1)
    track_revision_cost: bool = False
    skills: list[str] = []
    arrives: int | None = None


class Deliverable(ValidatedModel):
    format: str
    criteria: str
    required_facts: list[str] = []
    forbidden_patterns: list[str] = []


class Measure(ValidatedModel):
    metric: Literal["stress", "mood", "relation", "task_completion", "rest_ratio"]
    subject: str  # a person id, "all", or "partners_of:<id>"
    toward: str | None = None
    direction: Literal["up", "down"]


class Experiment(ValidatedModel):
    id: NonEmptyText
    role: Literal["baseline", "variant"]
    baseline: str | None = None  # the pair's baseline scenario name (a baseline names itself)
    factor: Literal["structure", "work", "disposition", "event"] | None = None
    hypothesis: str = ""
    measures: list[Measure] = []
    behaviour_checks: list[str] = []


class C15Scenario(ValidatedModel):
    schema_version: Literal[1]
    id: str
    research_question: str
    manipulated_variable: str
    fixed_variables: list[str]
    max_days: int = Field(ge=1)
    ticks_per_day: int | None = Field(default=None, ge=1)
    weekly_operations: WeeklyOperations | None = None
    overtime_ticks: int = Field(default=2, ge=0)
    seed: int
    task_runtime: list[TaskRuntime]
    # Tasks that start with no owner and no contributors: the kickoff decides who takes them.
    unassigned: list[str] = []
    # Documents some tasks produce; the next tasks build on them and review checks them.
    deliverables: dict[str, Deliverable] = {}
    # When set, every other task (core and project steps) also ends in a document of this form.
    default_deliverable: Deliverable | None = None
    # What the office has on each task to work from (facts, figures, constraints), by task id.
    materials: dict[str, str] = {}
    # The company preset the scenario runs on, and the language its people speak and write in.
    preset: str = "large_korean_enterprise_20"
    language: str = "English"
    prompt_style: Literal["engine", "human"] = "engine"  # see Config.prompt_style
    task_receipts_enabled: bool = False
    task_cost_evidence_enabled: bool = False
    workflow_receipt_catchup: bool = False
    cognitive_bias: dict[str, CognitiveBiasSpec] = {}
    workflow_speech_rules: list[WorkflowSpeechRule] = []
    conversation_recall_days: int = Field(default=1, ge=1, le=7)
    conversation_recall_chars: int = Field(default=70, ge=70, le=500)
    relation_appraisal: Literal["listener", "llm"] = "listener"
    start_weekday: int = Field(default=0, ge=0, le=4)  # see Config.start_weekday
    projects: list[Project] = []
    # A project already under way (2026-10-09): beside the projects, routine work and work that
    # comes in during the run; which tasks are finished or begun at the start; and what each
    # person knows of how things stand.
    extra_tasks: list[ExtraTask] = []
    initial: dict[str, TaskStart] = {}
    backstory: dict[str, list[str]] = {}
    engine: ScenarioConfig
    observable_outputs: list[str]
    theory_tags: list[str]
    manipulation_check: list[str]
    termination: Literal["max_days"] = "max_days"
    experiment: Experiment | None = None

    @model_validator(mode="after")
    def unique_runtime_tasks(self):
        ids = [task.id for task in self.task_runtime]
        if len(ids) != len(set(ids)):
            raise ValueError("Scenario task_runtime IDs must be unique")
        return self


class GeneratedTask(ValidatedModel):
    id: str
    description: str
    effort_ticks: int = Field(ge=1)
    due: int = Field(ge=0)
    owner: str
    depends_on: list[str] = []
    skills: list[str] = []


class GeneratedTaskPlan(ValidatedModel):
    tasks: list[GeneratedTask] = Field(min_length=1)


def load_c15_scenario(name: str) -> C15Scenario:
    path = CONF_DIR / "scenario" / "company_c15" / f"{name}.yaml"
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    parent = data.pop("extends", None)
    if parent is not None:
        base = load_c15_scenario(parent).model_dump()
        base.update(data)
        data = base
    return C15Scenario.model_validate(data)


def build_company_config(
    scenario_name: str = "s0_baseline",
    *,
    backend: Literal["demo", "openai", "claude"] = "demo",
) -> Config:
    """Compose the company preset, then add only the scenario and runtime settings."""
    scenario = load_c15_scenario(scenario_name)
    return build_config(scenario, load_company_preset(scenario.preset), backend=backend)


def build_config(
    scenario: C15Scenario,
    preset: CompanyPreset,
    *,
    backend: Literal["demo", "openai", "claude"] = "demo",
) -> Config:
    runtime = {task.id: task for task in scenario.task_runtime}
    workflow_ids = {task.id for task in preset.environment.org.workflow.tasks}
    if set(runtime) != workflow_ids:
        missing = sorted(workflow_ids - set(runtime))
        extra = sorted(set(runtime) - workflow_ids)
        raise ValueError(f"Scenario task_runtime mismatch; missing={missing}, extra={extra}")

    names = preset.environment.org.department_names
    agents = [_agent_spec(agent, scenario.language, names) for agent in preset.personas.agents]
    agents = [
        a.model_copy(update={"backstory": scenario.backstory.get(a.name, [])}) for a in agents
    ]
    office = OfficeConfig(
        places=[
            PlaceSpec(
                id=place.id,
                kind=PLACE_KIND[place.id],
                capacity=place.capacity,
            )
            for place in preset.environment.office.places
        ]
    )
    tasks = [
        TaskSpec(
            id=task.id,
            description=task.name.replace("_", " "),
            effort_ticks=runtime[task.id].effort_ticks,
            due=runtime[task.id].due,
            owner=None if task.id in scenario.unassigned else task.owner,
            depends_on=list(task.predecessors),
            contributors=[] if task.id in scenario.unassigned else list(task.contributors),
            reviewers=list(task.reviewers),
            handoff_to=list(task.handoff_to),
            authority_scope=(
                task.authority_scope
                if task.authority_scope is not None
                else TASK_AUTHORITY_SCOPE.get(task.id)
            ),
            deliverable=(
                scenario.deliverables[task.id].format if task.id in scenario.deliverables else None
            ),
            criteria=(
                scenario.deliverables[task.id].criteria
                if task.id in scenario.deliverables
                else None
            ),
        )
        for task in preset.environment.org.workflow.tasks
    ]
    tasks += _project_tasks(agents, scenario.projects)
    tasks += [
        TaskSpec(
            id=t.id,
            description=t.name,
            effort_ticks=t.effort_ticks,
            due=t.due,
            owner=t.owner,
            depends_on=t.depends_on,
            authority_scope=t.assign_scope,
            reviewers=t.reviewers,
            named_review_only=t.named_review_only,
            revision_effort_ticks=t.revision_effort_ticks,
            track_revision_cost=t.track_revision_cost,
            skills=t.skills,
            arrives=t.arrives,
        )  # fmt: skip
        for t in scenario.extra_tasks
    ]
    if unknown := set(scenario.materials) - {t.id for t in tasks}:
        raise ValueError(f"Materials for unknown tasks: {sorted(unknown)}")
    tasks = [
        t.model_copy(update={"materials": scenario.materials[t.id]})
        if t.id in scenario.materials
        else t
        for t in tasks
    ]
    # Apply task-specific document rules to extra tasks as well as preset tasks.
    tasks = [
        t.model_copy(
            update={
                "deliverable": scenario.deliverables[t.id].format,
                "criteria": scenario.deliverables[t.id].criteria,
                "required_document_facts": scenario.deliverables[t.id].required_facts,
                "forbidden_document_patterns": scenario.deliverables[t.id].forbidden_patterns,
            }
        )
        if t.id in scenario.deliverables
        else t
        for t in tasks
    ]
    if (default := scenario.default_deliverable) is not None:
        tasks = [
            t
            if t.deliverable
            else t.model_copy(update={"deliverable": default.format, "criteria": default.criteria})
            for t in tasks
        ]
    if scenario.weekly_operations:
        _validate_weekly_calendar(scenario, agents, tasks)
    org = OrgConfig(
        departments=list(preset.environment.org.departments),
        titles={position: [] for position in preset.environment.org.positions},
        tasks=tasks,
        max_task_workers=4,  # owner, contributors and helpers together
        show_unowned=bool(scenario.unassigned)
        or any(t.owner is None for t in scenario.extra_tasks),
        initial=scenario.initial,
    )
    kwargs = {}
    if backend == "openai":
        kwargs = {
            "model_decide": "gpt-6-luna",
            "model_speak": "gpt-6-luna",
            "model_embed": "text-embedding-3-small",
            "reasoning_effort": "none",
            "max_tokens_decide": 4096,  # as in conf/company.yaml
            "max_total_tokens": 500_000,
        }
    elif backend == "claude":  # the subscription route: no paid call unless embeddings say so
        from .local_embed import DEFAULT_LOCAL_EMBED_MODEL

        kwargs = {
            "model_decide": "claude-haiku-5-5",
            "model_speak": "claude-haiku-5-5",
            "embed_backend": "local",
            "model_embed": DEFAULT_LOCAL_EMBED_MODEL,
            "reasoning_effort": "none",
            # A call costs about 11k tokens with the CLI's own context (spike result 4).
            "max_total_tokens": 30_000_000,
        }
    if scenario.weekly_operations:
        kwargs.update(no_reply_ticks=16, blocked_nudge_ticks=16, blocked_report_ticks=32)
    return Config(
        backend=backend,
        n_agents=len(agents),
        agents=agents,
        environment=EnvironmentConfig(
            office=office,
            org=org,
            chase_cooldown_ticks=16 if scenario.weekly_operations else 8,
            weekly_operations=scenario.weekly_operations,
            normal_ticks=scenario.ticks_per_day
            or preset.environment.office.time.normal_workday_ticks,
            day_span=(scenario.ticks_per_day or preset.environment.office.time.normal_workday_ticks)
            + scenario.overtime_ticks,
        ),
        max_days=scenario.max_days,
        ticks_per_day=scenario.ticks_per_day or preset.environment.office.time.normal_workday_ticks,
        weekly_operations=scenario.weekly_operations,
        overtime_ticks_per_day=scenario.overtime_ticks,
        random_seed=scenario.seed,
        workers=4,
        relation_appraisal=scenario.relation_appraisal,
        # Twenty people in one office observe each other constantly: at the default 150 a
        # 20-agent run reflected 487 times (4 calls x 100 records each), most of its input tokens.
        stall_recheck_ticks=4,
        break_recovery=0.06,  # three times the passive decay: a break is worth taking
        memory=MemoryConfig(reflect_threshold=400, reflect_questions=2, reflect_window=50),
        scenario=scenario.engine,
        language=scenario.language,
        prompt_style=scenario.prompt_style,
        task_receipts_enabled=scenario.task_receipts_enabled,
        task_cost_evidence_enabled=scenario.task_cost_evidence_enabled,
        workflow_receipt_catchup=scenario.workflow_receipt_catchup,
        cognitive_bias=scenario.cognitive_bias,
        workflow_speech_rules=scenario.workflow_speech_rules,
        conversation_recall_days=scenario.conversation_recall_days,
        conversation_recall_chars=scenario.conversation_recall_chars,
        start_weekday=scenario.start_weekday,
        stream_map=str(COMPANY_MAP),
        **kwargs,
    )


def _project_tasks(agents, projects: list[Project]) -> list[TaskSpec]:
    members: dict[str, list] = {}
    for agent in agents:
        members.setdefault(agent.department, []).append(agent)
    turn = dict.fromkeys(members, 0)  # one rotation per department, across all projects
    manager = {agent.name: agent.reports_to for agent in agents}
    tasks = []
    for project in projects:
        steps = {step.key: step for step in project.steps}
        after = {key: [s.key for s in project.steps if key in s.after] for key in steps}

        def tail(key: str) -> int:  # the longest chain of effort still to come after this step
            return max((steps[k].effort_ticks + tail(k) for k in after[key]), default=0)

        for step in project.steps:
            department = step.department or project.department
            team = members[department]
            owner = team[turn[department] % len(team)].name
            turn[department] += 1
            # The project's lead signs off its steps, a cross point included (they asked for
            # it); the lead's own step goes to the lead's manager.
            reviewer = project.lead if owner != project.lead else manager[owner]
            tasks.append(
                TaskSpec(
                    id=f"{project.id}-{step.key}",
                    description=step.name,
                    effort_ticks=step.effort_ticks,
                    due=project.due - tail(step.key),
                    owner=owner,
                    depends_on=[f"{project.id}-{k}" for k in step.after] or project.start_after,
                    reviewers=[reviewer] if reviewer else [],
                    authority_scope="project" if reviewer else None,
                    group=f"{project.id} {project.name}",
                    cross=step.department is not None and step.department != project.department,
                )
            )
    return tasks


def apply_initial_relationships(agents) -> None:
    """Load the symmetric initial relationships; no pair starts hostile or aggrieved. A smaller
    preset keeps the pairs among its agents."""
    path = CONF_DIR / "relations" / "hds_initial.yaml"
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    by_name = {agent.name: agent for agent in agents}
    for row in data["relations"]:
        if row["a"] not in by_name or row["b"] not in by_name:
            continue  # a pair with someone outside a smaller preset
        for source, target in ((row["a"], row["b"]), (row["b"], row["a"])):
            relation = by_name[source].state.relation(target)
            relation.relation = row["valence"]
            relation.familiarity = row["familiarity"]
            relation.task_trust = row["task_trust"]


# The sentence a persona is told in, per language.
PERSONA_FORMS = {
    "English": "{role} in {department}. {style} Project goal: {goal} Work priority: {priority} "
    "Under pressure: {pressure} DISC is only a communication tendency.",
    "Korean": "{department} {role}. {style} 프로젝트 목표: {goal} 업무 우선순위: {priority}. "
    "압박을 받을 때: {pressure} DISC는 소통 성향일 뿐이다.",
}


def _agent_spec(agent, language: str = "English", department_names=None) -> AgentSpec:
    persona = PERSONA_FORMS.get(language, PERSONA_FORMS["English"]).format(
        role=agent.role,
        department=(department_names or {}).get(agent.department, agent.department),
        style=agent.communication_style,
        goal=agent.project_goal,
        priority=agent.personal_work_priority,
        pressure=agent.pressure_response,
    )
    return AgentSpec(
        name=agent.id,
        display_name=agent.name,
        persona=persona,
        disc=agent.disc,
        department=agent.department,
        title=agent.position,
        position=agent.position,
        role=agent.role,
        career_level=agent.career_level,
        job_family=agent.job_family,
        reports_to=agent.reports_to,
        skills=list(agent.skills),
        hobbies=list(agent.hobbies),
        tenure_band=agent.tenure_band,
        project_goal=agent.project_goal,
        work_priority=agent.personal_work_priority,
        team=(department_names or {}).get(agent.department, agent.department),
        communication_style=agent.communication_style,
        pressure_response=agent.pressure_response,
        conflict_style=agent.conflict_engagement_style,
        relationship_notes=agent.initial_relationship_notes,
        authorities=[
            ScopedAuthority(kind=grant.kind, scope=grant.scope) for grant in agent.authorities
        ],
    )


@traced("manager_task_generation")
def generate_manager_tasks(
    llm,
    *,
    manager: AgentSpec,
    agents: list[AgentSpec],
    goal: str,
    deadline: int,
    existing_tasks: list[TaskSpec],
) -> list[TaskSpec]:
    """Generate and validate an optional manager plan without changing the static baseline."""
    payload = {
        "manager": manager.name,
        "goal": goal,
        "deadline": deadline,
        "agents": [
            {"id": agent.name, "role": agent.role, "skills": agent.skills} for agent in agents
        ],
        "existing_task_graph": [task.model_dump() for task in existing_tasks],
    }
    text = llm.complete(
        system=(
            "Generate a small work-task DAG. Use only supplied agent IDs, keep every due tick at "
            "or before the deadline, and return only JSON matching the supplied schema."
        ),
        prompt=json.dumps(payload, ensure_ascii=False),
        model="demo",
        temperature=0,
        json_mode=True,
        schema=GeneratedTaskPlan,
    )
    plan = GeneratedTaskPlan.model_validate_json(text)
    known = {agent.name for agent in agents}
    if unknown := {task.owner for task in plan.tasks} - known:
        raise ValueError(f"Generated tasks contain unknown owners: {sorted(unknown)}")
    if late := [task.id for task in plan.tasks if task.due > deadline]:
        raise ValueError(f"Generated tasks exceed the deadline: {late}")
    generated = [TaskSpec(**task.model_dump()) for task in plan.tasks]
    OrgConfig(
        departments=[manager.department or "company"], titles={"manager": []}, tasks=generated
    )
    return generated


def _validate_weekly_calendar(scenario, agents, tasks):
    """Reject stale IDs, impossible calendars and overlapping obligations before a run."""
    policy = scenario.weekly_operations
    normal = scenario.ticks_per_day or 32
    if policy.lunch_start_tick + 4 >= normal:
        raise ValueError("Lunch must fit inside regular working hours")
    names, task_map = {a.name for a in agents}, {t.id: t for t in tasks}
    occupied = set()
    for block in [*policy.blocks, *scenario.engine.meetings]:
        if block.day >= scenario.max_days or block.tick + block.duration_ticks > normal:
            raise ValueError(f"Calendar obligation outside regular hours: {block.id}")
        if len(set(block.participants)) != len(block.participants):
            raise ValueError(f"Repeated calendar participant: {block.id}")
        for name in block.participants:
            if name not in names:
                raise ValueError(f"Unknown calendar participant: {name}")
            for tick in range(block.tick, block.tick + block.duration_ticks):
                if policy.lunch_start_tick <= tick < policy.lunch_start_tick + 4:
                    raise ValueError(f"Calendar obligation during lunch: {block.id}")
                key = (block.day, tick, name)
                if key in occupied:
                    raise ValueError(f"Overlapping calendar obligations: {block.id}")
                occupied.add(key)
        task_id = getattr(block, "task", None)
        if getattr(block, "kind", None) == "task_review":
            if (
                task_id not in task_map
                or len(block.participants) != 1
                or block.participants[0] not in task_map[task_id].reviewers
            ):
                raise ValueError(f"Invalid calendar peer review: {task_id}")
        elif task_id and (
            task_id not in task_map or task_map[task_id].owner not in block.participants
        ):
            raise ValueError(f"Invalid calendar work task: {task_id}")
    for revision in policy.revisions:
        if revision.actor not in names or set(revision.recipients) - names:
            raise ValueError("Unknown priority revision participant")
        if (set(revision.defer) | set(revision.expedite)) - set(task_map):
            raise ValueError("Unknown priority revision task")
