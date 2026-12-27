// What can be edited by hand on a draft's preview, item by item. Each form changes a copy of the
// version; the caller sends the copy to the server, which checks it with the engine's own rules.
import type { Block, Extra, Experiment, Meeting, Person, Project, Shock, Step, Task, Version } from './create';
import { openForm, type Field, type FormOptions, type Option, type Row } from './draft-form';
import { place, t, type Key } from './i18n';
import { duration, OVERTIME, shortClock } from './time';

export interface DraftSettings { title?: string; factor?: string | null; experiment?: Experiment | null }
export interface EditContext {
  version: () => Version;
  /** undefined: only one version can change. Otherwise the first state of "apply to both". */
  both: () => boolean | undefined;
  settings: () => Required<DraftSettings>;
  /** Runs `change` on a copy of the version (or of both) and stores it; an error message, or null. */
  save: (what: string, change: ((v: Version) => void) | null, both: boolean, settings?: DraftSettings) => Promise<string | null>;
}

const arr = <T>(x: unknown): T[] => (Array.isArray(x) ? (x as T[]) : []);
const text = (key: string, label: Key, more: Partial<Field> = {}): Field => ({ key, label: t(label), kind: 'text', ...more });
const long = (key: string, label: Key, more: Partial<Field> = {}): Field => ({ key, label: t(label), kind: 'long', ...more });
const lines = (key: string, label: Key): Field => ({ key, label: t(label), kind: 'lines' });
const pick = (key: string, label: Key, options: Option[], more: Partial<Field> = {}): Field =>
  ({ key, label: t(label), kind: 'pick', options, half: true, ...more });
const many = (key: string, label: Key, options: Option[], more: Partial<Field> = {}): Field => ({ key, label: t(label), kind: 'many', options, ...more });

/** The next free id in the style of the ones there: HDS-015 → HDS-016. */
function nextId(ids: string[], prefix: string): string {
  const numbered = ids.map(id => /^(.*?)(\d+)$/.exec(id)).filter((m): m is RegExpExecArray => m !== null);
  const style = numbered.find(m => m[1] === prefix) ?? (prefix === '' ? numbered[0] : undefined);
  const head = style?.[1] ?? prefix, width = style?.[2].length ?? 1;
  let n = Math.max(0, ...numbered.filter(m => m[1] === head).map(m => Number(m[2]))) + 1;
  while (ids.includes(head + String(n).padStart(width, '0'))) n += 1;
  return head + String(n).padStart(width, '0');
}

class NotThere extends Error {}
/** The same item in another copy of the version; an edit to both stops when one lacks it. */
function find<T extends { id: string }>(items: unknown, id: string): T {
  const item = arr<T>(items).find(x => x.id === id);
  if (!item) throw new NotThere(id);
  return item;
}
export const isNotThere = (error: unknown) => error instanceof NotThere;

const without = (ids: unknown, id: string) => arr<string>(ids).filter(x => x !== id);

const SHOCKS: Record<string, [Key, string]> = { // kind → its name and the event it stands for
  dependency_failure: ['edShDependency', 'E01'], deadline_compression: ['edShDeadline', 'E02'], resource_loss: ['edShResource', 'E03'],
  evaluation_announcement: ['edShEvaluation', 'E07'], information_delay: ['edShInfo', 'E08'], requirement_change: ['edShRequirement', 'E04'],
};
const BLOCK_KINDS: [string, Key][] = [['preparation', 'blockPrep'], ['external_meeting', 'blockExternal'], ['transition', 'blockTransition'], ['briefing', 'blockBriefing']];
const METRIC_KINDS: [string, Key][] = [['stress', 'metricStress'], ['mood', 'metricMood'], ['relation', 'metricRelation'], ['task_completion', 'metricTasks'], ['rest_ratio', 'metricRest']];
export const FACTOR_KINDS: [string, Key][] = [['structure', 'factorStructure'], ['work', 'factorWork'], ['disposition', 'factorDisposition'], ['event', 'factorEvent']];
const ROOMS = ['meeting_room', 'focus_room', 'office', 'pantry', 'cafeteria', 'lobby'];
const named = (kinds: [string, Key][]): Option[] => kinds.map(([v, k]) => [v, t(k)]);

export function draftEditor(ctx: EditContext) {
  const span = (v: Version) => (v.scenario.ticks_per_day || 32) + (v.scenario.overtime_ticks ?? OVERTIME);
  const days = (v: Version) => v.scenario.max_days || 1;
  const clocks = (): Option[] => {
    const v = ctx.version(), s = span(v);
    return Array.from({ length: s * days(v) + 1 }, (_, tick) => [String(tick), shortClock(tick, s, days(v))]);
  };
  const time = (key: string, label: Key, now: unknown, more: Partial<Field> = {}): Field => {
    const v = ctx.version(), options = clocks();
    if (typeof now === 'number' && !options.some(([o]) => o === String(now))) options.unshift([String(now), shortClock(now, span(v), days(v))]);
    return { key, label: t(label), kind: 'pickNumber', options, half: true, ...more };
  };
  const length = (key: string, label: Key, now: unknown): Field => {
    const all = new Set([...Array.from({ length: 16 }, (_, i) => i + 1), 20, 24, 28, 32, ...(typeof now === 'number' ? [now] : [])]);
    return { key, label: t(label), kind: 'pickNumber', options: [...all].sort((a, b) => a - b).map(n => [String(n), duration(n)]), half: true };
  };
  const staff = (except?: string): Option[] => arr<Person>(ctx.version().company.people).filter(p => p.id !== except).map(p => [p.id, p.name || p.id]);
  const depts = (): Option[] => arr<{ id: string; name: string }>(ctx.version().company.departments).map(d => [d.id, d.name]);
  const coreTasks = (except?: string): Option[] => arr<Task>(ctx.version().company.tasks).filter(x => x.id !== except).map(x => [x.id, `${x.id} ${x.name}`]);
  const scopes = (kind: string): Option[] => [...new Set(arr<Person>(ctx.version().company.people)
    .flatMap(p => arr<{ kind: string; scope: string }>(p.authorities).filter(a => a.kind === kind).map(a => a.scope)))].map(s => [s, s]);
  const none = () => ({ none: t('edNone') });

  /** Every form ends the same way: name it, change the copy, store it. */
  const open = (o: Omit<FormOptions, 'apply' | 'remove' | 'both'> & {
    what: (changed: Row) => string; change: (v: Version, changed: Row) => void; drop?: (v: Version) => void;
  }) => openForm({
    ...o, both: ctx.both(),
    apply: (changed, both) => ctx.save(o.what(changed), v => o.change(v, changed), both),
    remove: o.drop && !o.adding ? both => ctx.save(`${o.what({})} ${t('edDelete')}`, o.drop!, both) : undefined,
  });

  function company() {
    const c = ctx.version().company;
    open({ title: t('edCompany'), values: { organization: c.organization, project: c.project, departments: c.departments },
      fields: [text('organization', 'edOrgName', { required: true, half: true }), text('project', 'edProjectName', { required: true, half: true }),
        { key: 'departments', label: t('edDepts'), kind: 'rows', hint: t('edDeptsHint'), columns: [text('name', 'edName', { required: true })], blank: () => ({ name: '' }) }],
      what: () => t('edCompany'),
      change: (v, x) => {
        const rows = x.departments as { id?: string; name: string }[] | undefined;
        if (rows) {
          const ids = rows.flatMap(d => (d.id ? [d.id] : []));
          x = { ...x, departments: rows.map(d => { if (d.id) return d; const id = nextId(ids, 'Department '); ids.push(id); return { id, name: d.name }; }) };
        }
        Object.assign(v.company, x);
      } });
  }

  function person(p?: Person) {
    const all = arr<Person>(ctx.version().company.people);
    const from = p ?? all.find(x => x.reports_to) ?? all[0];
    const made: Person = p ?? { ...structuredClone(from), id: nextId(all.map(x => x.id), ''), name: '', role: '', authorities: [], main_dependencies: [] };
    open({ title: p ? t('edEdit', { name: p.name || p.id }) : `${t('edPerson')} ${t('edAdd')}`, adding: !p, values: made as unknown as Row,
      hint: p ? undefined : t('edCopied', { name: from.name }),
      fields: [text('name', 'edName', { required: true, half: true }), text('role', 'edRole', { required: true, half: true }),
        pick('department', 'edDept', depts()),
        pick('position', 'edPosition', [['member', t('edPosMember')], ['senior_member', t('edPosSenior')], ['functional_lead', t('edPosLead')], ['team_manager', t('edPosManager')]]),
        pick('reports_to', 'edBoss', staff(made.id), { none: t('edNoBoss') }), pick('disc', 'edDisc', ['D', 'i', 'S', 'C'].map(x => [x, x])),
        long('communication_style', 'commStyle', { required: true }), long('pressure_response', 'pressureStyle', { required: true }),
        long('conflict_engagement_style', 'conflictStyle', { required: true }), long('project_goal', 'edGoal', { required: true }),
        long('personal_work_priority', 'edPriority', { required: true }), long('initial_relationship_notes', 'edRelations', { required: true }),
        { key: 'authorities', label: t('edGrants'), kind: 'rows', hint: t('edGrantsHint'), blank: () => ({ kind: 'approve', scope: '' }), columns: [
          pick('kind', 'edKind', [['assign', t('edAssign')], ['approve', t('edApprove')], ['reject', t('edReject')], ['evaluate', t('edEvaluate')]]),
          text('scope', 'edScope', { required: true })] }],
      what: x => String(x.name ?? made.name),
      change: (v, x) => {
        if (p) Object.assign(find<Person>(v.company.people, p.id), x);
        else v.company.people = [...arr<Person>(v.company.people), { ...made, ...x }];
      },
      drop: v => {
        const gone = find<Person>(v.company.people, made.id);
        v.company.people = arr<Person>(v.company.people).filter(x => x !== gone);
        // Their reports move up to their manager and lists drop them; work they owned or led is left
        // for the checks to point out, since only a person can say who takes it over.
        for (const x of v.company.people) {
          if (x.reports_to === gone.id) x.reports_to = gone.reports_to;
          x.main_dependencies = without(x.main_dependencies, gone.id);
        }
        for (const x of arr<Task>(v.company.tasks)) {
          x.contributors = without(x.contributors, gone.id); x.reviewers = without(x.reviewers, gone.id); x.handoff_to = without(x.handoff_to, gone.id);
        }
        for (const x of arr<Extra>(v.scenario.extra_tasks)) x.reviewers = without(x.reviewers, gone.id);
        for (const x of [...arr<Meeting>(v.scenario.engine?.meetings), ...arr<Block>(v.scenario.weekly_operations?.blocks)]) x.participants = without(x.participants, gone.id);
      } });
  }

  /** The ids of all work, which share one namespace. */
  const workIds = (v: Version) => [...arr<Task>(v.company.tasks), ...arr<Project>(v.scenario.projects), ...arr<Extra>(v.scenario.extra_tasks)].map(x => x.id);
  const setMaterial = (v: Version, id: string, value: unknown) => {
    v.scenario.materials = { ...v.scenario.materials };
    if (value) v.scenario.materials[id] = String(value); else delete v.scenario.materials[id];
  };
  const forget = (v: Version, id: string) => { // what else names a task that is gone
    setMaterial(v, id, null);
    if (v.scenario.deliverables) delete v.scenario.deliverables[id];
    for (const x of arr<Task>(v.company.tasks)) x.predecessors = without(x.predecessors, id);
    for (const x of arr<Project>(v.scenario.projects)) x.start_after = without(x.start_after, id);
    for (const x of arr<Extra>(v.scenario.extra_tasks)) x.depends_on = without(x.depends_on, id);
  };

  function task(old?: Task) {
    const v0 = ctx.version(), s = v0.scenario;
    const made: Task = old ?? { id: nextId(arr<Task>(v0.company.tasks).map(x => x.id), ''), name: '', owner: staff()[0]?.[0], contributors: [], reviewers: [], handoff_to: [], predecessors: [], authority_scope: null };
    const run = arr<{ id: string; effort_ticks: number; due: number }>(s.task_runtime).find(r => r.id === made.id) ?? { effort_ticks: 2, due: span(v0) - OVERTIME };
    open({ title: old ? t('edEdit', { name: `${old.id} ${old.name}` }) : `${t('edTask')} ${t('edAdd')}`, adding: !old,
      values: { ...made, effort_ticks: run.effort_ticks, due: run.due, unowned: arr<string>(s.unassigned).includes(made.id), material: s.materials?.[made.id] ?? '' },
      fields: [text('name', 'edName', { required: true }), pick('owner', 'edOwner', staff()), length('effort_ticks', 'edEffort', run.effort_ticks),
        time('due', 'edDue', run.due), pick('authority_scope', 'edApproval', scopes('approve'), none()),
        { key: 'unowned', label: t('edUnowned'), kind: 'check' },
        many('reviewers', 'edReviewers', staff(), { hint: t('edGrantsHint') }), many('contributors', 'edContributors', staff()),
        many('predecessors', 'edAfter', coreTasks(made.id)), long('material', 'edMaterial')],
      what: x => `${made.id} ${x.name ?? made.name}`,
      change: (v, { effort_ticks, due, unowned, material, ...x }) => {
        if (old) Object.assign(find<Task>(v.company.tasks, made.id), x);
        else {
          if (workIds(v).includes(made.id)) throw new NotThere(made.id);
          v.company.tasks = [...arr<Task>(v.company.tasks), { ...made, ...x }];
        }
        const runtime = arr<{ id: string; effort_ticks: number; due: number }>(v.scenario.task_runtime);
        const row = runtime.find(r => r.id === made.id);
        const next = { id: made.id, effort_ticks: Number(effort_ticks ?? row?.effort_ticks ?? run.effort_ticks), due: Number(due ?? row?.due ?? run.due) };
        v.scenario.task_runtime = row ? runtime.map(r => (r === row ? next : r)) : [...runtime, next];
        if (unowned !== undefined) v.scenario.unassigned = [...without(v.scenario.unassigned, made.id), ...(unowned ? [made.id] : [])];
        if (material !== undefined) setMaterial(v, made.id, material);
      },
      drop: v => {
        const gone = find<Task>(v.company.tasks, made.id);
        v.company.tasks = arr<Task>(v.company.tasks).filter(x => x !== gone);
        v.scenario.task_runtime = arr<{ id: string; effort_ticks: number; due: number }>(v.scenario.task_runtime).filter(r => r.id !== gone.id);
        v.scenario.unassigned = without(v.scenario.unassigned, gone.id);
        forget(v, gone.id);
      } });
  }

  const stepFields = (steps: Step[], now: Step): Field[] => [text('name', 'edName', { required: true }), length('effort_ticks', 'edEffort', now.effort_ticks),
    pick('department', 'edStepDept', depts(), { none: t('edOwnDept') }),
    many('after', 'edAfter', steps.filter(x => x.key !== now.key).map(x => [x.key, x.name]))];

  function project(old?: Project) {
    const v0 = ctx.version();
    const made: Project = old ?? { id: nextId(arr<Project>(v0.scenario.projects).map(x => x.id), 'P'), name: '', department: depts()[0]?.[0] ?? '', lead: staff()[0]?.[0] ?? '',
      due: span(v0), start_after: [], steps: [] };
    const first: Field = text('step', 'edStep', { required: true }); // a project needs one step to be work at all
    open({ title: old ? t('edEdit', { name: old.name || old.id }) : `${t('edProject')} ${t('edAdd')}`, adding: !old, values: made as unknown as Row,
      fields: [text('name', 'edName', { required: true }), pick('department', 'edDept', depts()), pick('lead', 'edLead', staff()), time('due', 'edDue', made.due),
        many('start_after', 'edStartAfter', coreTasks()), ...(old ? [] : [first])],
      what: x => String(x.name ?? made.name),
      change: (v, { step: name, ...x }) => {
        if (old) Object.assign(find<Project>(v.scenario.projects, made.id), x);
        else v.scenario.projects = [...arr<Project>(v.scenario.projects), { ...made, ...x, steps: [{ key: 's1', name: String(name), effort_ticks: 2, department: null, after: [] }] }];
      },
      drop: v => {
        const gone = find<Project>(v.scenario.projects, made.id);
        v.scenario.projects = arr<Project>(v.scenario.projects).filter(x => x !== gone);
        forget(v, gone.id);
      } });
  }

  function step(p: Project, old?: Step) {
    const steps = arr<Step>(p.steps);
    const made: Step = old ?? { key: nextId(steps.map(x => x.key), 's'), name: '', effort_ticks: 2, department: null, after: steps.length ? [steps[steps.length - 1].key] : [] };
    open({ title: old ? t('edEdit', { name: old.name }) : `${p.name} · ${t('edStep')} ${t('edAdd')}`, adding: !old, values: made as unknown as Row, fields: stepFields(steps, made),
      what: x => `${p.name} · ${x.name ?? made.name}`,
      change: (v, x) => {
        const home = find<Project>(v.scenario.projects, p.id);
        const same = arr<Step>(home.steps).find(y => y.key === made.key);
        if (old && !same) throw new NotThere(made.key);
        if (same && old) Object.assign(same, x); else home.steps = [...arr<Step>(home.steps), { ...made, ...x }];
      },
      drop: steps.length < 2 ? undefined : v => {
        const home = find<Project>(v.scenario.projects, p.id);
        home.steps = arr<Step>(home.steps).filter(y => y.key !== made.key);
        for (const y of home.steps) y.after = without(y.after, made.key);
      } });
  }

  function extra(arrives: boolean, old?: Extra) {
    const v0 = ctx.version();
    const made: Extra = old ?? { id: nextId(arr<Extra>(v0.scenario.extra_tasks).map(x => x.id), 'X'), name: '', effort_ticks: 2, due: span(v0) - OVERTIME, reviewers: [], depends_on: [],
      owner: arrives ? null : staff()[0]?.[0], assign_scope: arrives ? scopes('assign')[0]?.[0] ?? null : null, arrives: arrives ? 8 : null };
    const kind = arrives ? 'edArriving' : 'edRoutine';
    open({ title: old ? t('edEdit', { name: old.name || old.id }) : `${t(kind)} ${t('edAdd')}`, adding: !old, values: { ...made, material: v0.scenario.materials?.[made.id] ?? '' },
      fields: [text('name', 'edName', { required: true }),
        ...(arrives ? [time('arrives', 'edArrives', made.arrives), pick('assign_scope', 'edAssignScope', scopes('assign'), none())] : [pick('owner', 'edOwner', staff())]),
        length('effort_ticks', 'edEffort', made.effort_ticks), time('due', 'edDue', made.due), many('reviewers', 'edReviewers', staff()), long('material', 'edMaterial')],
      what: x => String(x.name ?? made.name),
      change: (v, { material, ...x }) => {
        if (old) Object.assign(find<Extra>(v.scenario.extra_tasks, made.id), x);
        else v.scenario.extra_tasks = [...arr<Extra>(v.scenario.extra_tasks), { ...made, ...x }];
        if (material !== undefined) setMaterial(v, made.id, material);
      },
      drop: v => {
        const gone = find<Extra>(v.scenario.extra_tasks, made.id);
        v.scenario.extra_tasks = arr<Extra>(v.scenario.extra_tasks).filter(x => x !== gone);
        forget(v, gone.id);
      } });
  }

  // Meetings, events and calendar blocks keep a day and a tick within it; the form shows one time.
  const at = (x: { day: number; tick: number }) => x.day * span(ctx.version()) + x.tick;
  const timed = ({ at: when, ...x }: Row): Row => {
    if (when === undefined) return x;
    const s = span(ctx.version()), day = Math.min(Math.floor(Number(when) / s), days(ctx.version()) - 1);
    return { ...x, day, tick: Number(when) - day * s };
  };

  function meeting(old?: Meeting) {
    const v0 = ctx.version(), ids = arr<Meeting>(v0.scenario.engine?.meetings).map(x => x.id);
    const made: Meeting = old ?? { id: nextId(ids, 'meeting_'), day: 0, tick: 4, duration_ticks: 2, organizer: staff()[0]?.[0] ?? '', participants: [], agenda: '', place: 'meeting_room', public: true, rule: 'everyone' };
    open({ title: old ? t('edEdit', { name: t('meeting') }) : `${t('meeting')} ${t('edAdd')}`, adding: !old, values: { ...made, at: at(made) },
      fields: [long('agenda', 'edAgenda', { required: true }), time('at', 'edWhen', at(made)), length('duration_ticks', 'edLength', made.duration_ticks),
        pick('organizer', 'edOrganizer', staff()), pick('place', 'edPlace', ROOMS.map(r => [r, place(r)])), many('participants', 'edWho', staff(), { required: true })],
      what: () => `${t('meeting')} ${made.id}`,
      change: (v, x) => {
        v.scenario.engine ??= {};
        if (old) Object.assign(find<Meeting>(v.scenario.engine.meetings, made.id), timed(x));
        else v.scenario.engine.meetings = [...arr<Meeting>(v.scenario.engine.meetings), { ...made, ...timed(x) }];
      },
      drop: v => { const gone = find<Meeting>(v.scenario.engine?.meetings, made.id); v.scenario.engine!.meetings = v.scenario.engine!.meetings!.filter(x => x !== gone); } });
  }

  function shock(old?: Shock) {
    const v0 = ctx.version(), ids = arr<Shock>(v0.scenario.engine?.shocks).map(x => x.id);
    const made: Shock = old ?? { id: nextId(ids, 'shock_'), event_id: 'E02', kind: 'deadline_compression', day: 0, tick: 8, task: null, resource: null, agent: null, amount: 4, until_tick: null };
    const tasks: Option[] = [...coreTasks(), ...arr<Extra>(v0.scenario.extra_tasks).map(x => [x.id, `${x.id} ${x.name}`] as Option)];
    open({ title: old ? t('edEdit', { name: t('edEvent') }) : `${t('edEvent')} ${t('edAdd')}`, adding: !old, values: { ...made, at: at(made) },
      fields: [pick('kind', 'edKind', Object.entries(SHOCKS).map(([v, [k]]) => [v, t(k)])), time('at', 'edWhen', at(made)),
        pick('task', 'edEventTask', tasks, none()), pick('agent', 'edEventAgent', staff(), none()), pick('resource', 'edResource', ROOMS.map(r => [r, place(r)]), none()),
        { key: 'amount', label: t('edAmount'), kind: 'number', min: Math.min(0, made.amount ?? 0), half: true, hint: t('edAmountHint') }, time('until_tick', 'edUntil', made.until_tick, none())],
      // The engine does not check these before a run; without them the run itself would stop.
      check: x => {
        const needs: Key | null = x.kind === 'resource_loss' ? (x.resource ? null : 'edResource') : x.kind === 'evaluation_announcement' || x.task ? null : 'edEventTask';
        return needs ? t('edNeeds', { field: t(needs) }) : null;
      },
      what: x => { const k = SHOCKS[String(x.kind ?? made.kind)]; return k ? t(k[0]) : made.kind; },
      change: (v, x) => {
        v.scenario.engine ??= {};
        const next = { ...timed(x), ...(x.kind ? { event_id: SHOCKS[String(x.kind)]?.[1] ?? made.event_id } : {}) };
        if (old) Object.assign(find<Shock>(v.scenario.engine.shocks, made.id), next);
        else v.scenario.engine.shocks = [...arr<Shock>(v.scenario.engine.shocks), { ...made, ...next }];
      },
      drop: v => { const gone = find<Shock>(v.scenario.engine?.shocks, made.id); v.scenario.engine!.shocks = v.scenario.engine!.shocks!.filter(x => x !== gone); } });
  }

  function block(old: Block) {
    open({ title: t('edEdit', { name: t('edBlock') }), values: { ...old, at: at(old) },
      fields: [long('text', 'edText', { required: true }), pick('kind', 'edKind', named(BLOCK_KINDS)), time('at', 'edWhen', at(old)), length('duration_ticks', 'edLength', old.duration_ticks),
        many('participants', 'edWho', staff(), { required: true })],
      what: () => t('edBlock'),
      change: (v, x) => { Object.assign(find<Block>(v.scenario.weekly_operations?.blocks, old.id), timed(x)); },
      drop: v => { const gone = find<Block>(v.scenario.weekly_operations?.blocks, old.id); v.scenario.weekly_operations!.blocks = v.scenario.weekly_operations!.blocks!.filter(x => x !== gone); } });
  }

  function experiment() {
    const now = ctx.settings(), e = now.experiment ?? {}, s = ctx.version().scenario;
    const who: Option[] = [['all', t('everyone')], ...staff(), ...staff().map(([id, name]) => [`partners_of:${id}`, t('edPartners', { name })] as Option)];
    openForm({ title: t('edExperiment'), both: ctx.both(),
      values: { title: now.title, factor: now.factor, hypothesis: e.hypothesis, measures: e.measures, behaviour_checks: e.behaviour_checks,
        research_question: s.research_question, manipulated_variable: s.manipulated_variable, fixed_variables: s.fixed_variables, manipulation_check: s.manipulation_check, max_days: s.max_days ?? 1 },
      fields: [text('title', 'edTitle', { half: true }), pick('factor', 'factor', named(FACTOR_KINDS), now.factor ? {} : { none: t('factorNone') }), long('hypothesis', 'hypothesis'),
        { key: 'measures', label: t('measures'), kind: 'rows', blank: () => ({ metric: 'stress', subject: 'all', toward: null, direction: 'up' }), columns: [
          pick('metric', 'edMetric', named(METRIC_KINDS)), pick('subject', 'edSubject', who), pick('toward', 'edToward', staff(), { none: '→ —' }),
          pick('direction', 'edDirection', [['up', `↑ ${t('goesUp')}`], ['down', `↓ ${t('goesDown')}`]])] },
        lines('behaviour_checks', 'behaviourChecks'), long('research_question', 'researchQuestion'), long('manipulated_variable', 'manipulated'),
        lines('fixed_variables', 'fixedVars'), lines('manipulation_check', 'manipulationCheck'), { key: 'max_days', label: t('edDays'), kind: 'number', min: 1, half: true }],
      apply: (x, both) => {
        const { title, factor, hypothesis, measures, behaviour_checks, ...scenario } = x;
        const settings: DraftSettings = {};
        if (title !== undefined) settings.title = String(title);
        if (factor) settings.factor = String(factor);
        const told = Object.fromEntries(Object.entries({ hypothesis, measures, behaviour_checks }).filter(([, value]) => value !== undefined));
        if (Object.keys(told).length) settings.experiment = { ...e, ...told };
        return ctx.save(t('edExperiment'), Object.keys(scenario).length ? v => { Object.assign(v.scenario, scenario); } : null, both, settings);
      } });
  }

  return { company, person, task, project, step, extra, meeting, shock, block, experiment };
}
