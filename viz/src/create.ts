// The scenario generator's work screen: the conversation on the left, the draft's preview on the
// right (spec docs/archive/feature_design/specs/2026-11-10-scenario-generator-design.md §5.1, mockup option B).
// `create.html?draft=<id>` opens that draft; without it the start screen lists drafts to continue.
import { t, translate, type Key } from './i18n';
import { applyTheme, getLang } from './prefs';
import { closeToast, confetti, openToast, revealText, shake, skeleton, successCheck, swapIcon, swapText } from './motion';
import { draftEditor, FACTOR_KINDS, isNotThere, type DraftSettings } from './draft-edit';
import { addButton, editButton, openForm } from './draft-form';
import { duration, hm, OVERTIME, shortClock } from './time';
import { api, ApiError, dialog, h, ICONS, navPill, paidTag, searchBox, segmented } from './ui';

applyTheme();
translate();
document.title = `${t('create')} · Conflict Dynamics`;

// ---- server shapes (src/conflict_sim/generator.py view(), scenario_draft.Version) ----
type Mode = 'scratch' | 'variant';
type Role = 'baseline' | 'variant';
interface Settings {
  provider: string; openai_key: boolean; model_decide?: string; generation_token_cap?: number;
  claude_sdk?: boolean; claude_model_decide?: string;
}
interface Scenario { name: string; research_question: string; extends: string | null }
interface Listed { id: string; title: string; mode: Mode; updated: string; saved: string[] }
interface Message { role: 'user' | 'ai' | 'check'; text: string; tokens?: number }
interface Change { path: string; factor: string; a: unknown; b: unknown }
export interface Person {
  id: string; name: string; department?: string; role?: string; position?: string; reports_to?: string | null;
  disc?: string; communication_style?: string; pressure_response?: string; conflict_engagement_style?: string;
  authorities?: { kind: string; scope: string }[]; main_dependencies?: string[];
}
export interface Task {
  id: string; name: string; owner?: string | null; contributors?: string[]; reviewers?: string[];
  predecessors?: string[]; handoff_to?: string[]; authority_scope?: string | null;
}
export interface Step { key: string; name: string; effort_ticks: number; department?: string | null; after?: string[] }
export interface Project { id: string; name: string; department: string; lead: string; due: number; start_after?: string[]; steps?: Step[] }
export interface Extra {
  id: string; name: string; effort_ticks: number; due: number; owner?: string | null; assign_scope?: string | null;
  reviewers?: string[]; depends_on?: string[]; arrives?: number | null;
}
export interface Meeting { id: string; day: number; tick: number; duration_ticks: number; organizer: string; participants: string[]; agenda: string; place?: string; public?: boolean; rule?: string }
export interface Shock { id: string; day: number; tick: number; kind: string; task?: string | null; agent?: string | null; until_tick?: number | null;
  event_id?: string; resource?: string | null; amount?: number }
export interface Block { id: string; day: number; tick: number; duration_ticks: number; participants: string[]; kind: string; text: string }
interface ScenarioPart {
  task_runtime?: { id: string; effort_ticks: number; due: number }[]; projects?: Project[]; extra_tasks?: Extra[];
  engine?: { meetings?: Meeting[]; shocks?: Shock[] };
  weekly_operations?: { lunch_start_tick?: number; blocks?: Block[] } | null;
  materials?: Record<string, string>; deliverables?: Record<string, unknown>;
  unassigned?: string[]; ticks_per_day?: number | null; overtime_ticks?: number; max_days?: number;
  research_question?: string; manipulated_variable?: string; fixed_variables?: string[]; manipulation_check?: string[];
}
export interface Version {
  company: { organization?: string; project?: string; departments?: { id: string; name: string }[]; people?: Person[]; tasks?: Task[] };
  scenario: ScenarioPart;
}
interface Measure { metric: string; subject: string; toward?: string | null; direction: string }
export interface Experiment { id?: string; factor?: string | null; hypothesis?: string; measures?: Measure[]; behaviour_checks?: string[] }
interface Draft {
  id: string; updated: string; mode: Mode; source: string | null; title: string; pair: boolean; factor: string | null;
  experiment: Experiment | null; materials: { name: string; text: string }[];
  versions: Record<Role, Version | null>; messages: Message[]; saved: string[];
  checks: Record<Role, string[] | null>; diff: Change[]; outside: Change[];
  files: Partial<Record<Role, Record<string, string>>>;
}
interface Attachment { name: string; text: string }

const root = document.getElementById('create-root')!;
const ROLES: Role[] = ['baseline', 'variant'];
const EACH_LIMIT = 200_000, ALL_LIMIT = 1_000_000; // the server's attachment limits (server.py)

// ---- small helpers ----
const list = <T>(x: unknown): T[] => (Array.isArray(x) ? (x as T[]) : []);
const bytes = (text: string) => new Blob([text]).size;
const when = (iso: string) => (iso ? new Date(iso).toLocaleString(getLang(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '');
const short = (value: unknown, limit = 80) => {
  const text = value === undefined ? '—' : typeof value === 'string' ? value : JSON.stringify(value);
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
};

const SERVER_ERRORS: Record<string, Key> = {
  'the draft is busy': 'errBusy',
  'attachments are limited to 200 KB each, 1 MB in all': 'errAttachLimit',
  'fix the errors first': 'errFixFirst',
  'the variant differs outside its factor': 'errOutside',
  'write the variant first': 'errVariantFirst',
  'nothing to save yet': 'errNothing',
  'scenario generation needs a real model provider (the OpenAI provider or Claude)': 'needOpenai',
  'the Claude Agent SDK is not installed. Install the Claude extra: uv sync --extra claude': 'claudeNeedsSdk',
  "no OpenAI key in the server's .env": 'needKey',
  'no such draft': 'errNoDraft',
  'the draft has changed': 'edStale',
  'a version is a company and a scenario': 'edYamlShape',
};
const errorText = (error: unknown) => {
  const message = error instanceof Error ? error.message : String(error);
  const yaml = /^the YAML cannot be read: ([\s\S]*)/.exec(message);
  return yaml ? t('edYamlBad', { why: yaml[1] }) : SERVER_ERRORS[message] ? t(SERVER_ERRORS[message]) : message;
};

/** The top of every generator screen: the page nav capsule. */
function topNav(withList: boolean): HTMLElement {
  return h('div', { class: 'cg-nav' }, navPill([{ href: '/', icon: ICONS.home, label: t('menu') },
    ...(withList ? [{ href: '/create.html', icon: ICONS.list, label: t('draftList') }] : [])]));
}

function toast(children: (Node | string)[], kind = '') {
  document.querySelector('.cg-toast')?.remove();
  const el = h('div', { class: `cg-toast ${kind}`, role: 'status' }, kind === 'ok' ? successCheck() : null, ...children);
  document.body.append(el);
  openToast(el);
  if (kind === 'bad') setTimeout(() => shake(el), 380); // after it has arrived
  setTimeout(() => closeToast(el, () => el.remove()), 8000);
}

/** A check line that reports a failure: a generation that failed or a check that did not pass. */
const failedCheck = (text: string) => text.startsWith('생성 실패') || text.includes('통과하지 못함');

const liveLink = (name: string) => h('a', { class: 'cg-live', href: `/#live=${encodeURIComponent(name)}` }, `▶ ${name}`);

const FACTORS: Record<string, Key> = { structure: 'factorStructure', work: 'factorWork', disposition: 'factorDisposition', event: 'factorEvent', other: 'factorOther' };
const factorName = (f: string | null | undefined) => (f ? (FACTORS[f] ? t(FACTORS[f]) : f) : t('factorNone'));

// Department dots: a calm set that reads on both themes.
const DEPT_COLORS = ['#41a1cf', '#e2604f', '#3f7f5a', '#c08a2b', '#8a6fc7', '#d07aa6', '#4f8f9f', '#8d8f8a'];

async function newScratch() {
  try {
    const d = await api<Draft>('/api/drafts', { method: 'POST', body: { mode: 'scratch' } });
    location.href = `/create.html?draft=${d.id}`;
  } catch (error) { toast([errorText(error)], 'bad'); }
}

/** The + beside the work screen's nav: start another draft without going back to the list. */
function gooeyPlus(): HTMLElement {
  const blobs = h('span', { class: 'goo-blobs', 'aria-hidden': 'true' }, h('i'), h('i'), h('i'));
  const plus = h('button', { type: 'button', class: 'goo-plus', title: t('newDraft'), 'aria-label': t('newDraft'), 'aria-expanded': 'false' });
  plus.innerHTML = ICONS.plus;
  const item = (label: Key, run: () => Promise<void>) => {
    const b = h('button', { type: 'button', class: 'goo-item' }, t(label));
    b.onclick = () => { open(false); void run(); };
    return b;
  };
  const goo = h('div', { class: 'goo' }, blobs, plus, item('newScratch', newScratch), item('fromScenario', pickSource));
  // The blur melts the blobs together; the steep alpha ramp gives them a hard edge again.
  goo.insertAdjacentHTML('beforeend', '<svg width="0" height="0" aria-hidden="true" style="position:absolute"><filter id="goo"><feGaussianBlur stdDeviation="7"/><feColorMatrix values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 20 -9"/></filter></svg>');
  const open = (on: boolean) => {
    goo.classList.toggle('open', on);
    plus.setAttribute('aria-expanded', String(on));
  };
  plus.onclick = () => open(!goo.classList.contains('open'));
  document.addEventListener('click', e => { if (!goo.contains(e.target as Node)) open(false); });
  goo.addEventListener('keydown', e => { if (e.key === 'Escape') { open(false); plus.focus(); } });
  return goo;
}

// ---- start screen ----
async function start() {
  const loading = skeleton(t('loading'), 5);
  root.replaceChildren(h('div', { class: 'cg-start' }, topNav(false), loading));
  const [drafts, settings] = await Promise.all([
    api<Listed[]>('/api/drafts').catch(() => null),
    api<Settings>('/api/settings').catch(() => null),
  ]);
  const choice = (icon: string, title: Key, desc: Key, onClick: () => void) => {
    const b = h('button', { type: 'button', class: 'cg-new' }, h('span', { class: 'cg-new-icon', 'aria-hidden': 'true' }),
      h('span', {}, h('b', {}, t(title)), h('small', {}, t(desc))));
    b.firstElementChild!.innerHTML = icon;
    b.onclick = onClick;
    return b;
  };
  const scratch = choice(ICONS.plus, 'fromScratch', 'fromScratchDesc', () => void newScratch());
  const variant = choice(ICONS.copy, 'fromScenario', 'fromScenarioDesc', () => void pickSource());
  const rows = drafts === null ? [h('p', { class: 'hint warn' }, t('serverDown'))]
    : drafts.length === 0 ? [h('p', { class: 'hint' }, t('noDrafts'))]
      : drafts.map(d => h('a', { class: 'cg-draft', href: `/create.html?draft=${d.id}` },
        h('span', { class: 'cg-draft-main' }, h('b', {}, d.title || t('untitled')),
          h('small', {}, `${t(d.mode === 'variant' ? 'modeVariant' : 'modeScratch')} · ${when(d.updated)}`)),
        d.saved.length ? h('span', { class: 'st ok' }, t('savedTag')) : h('span', { class: 'st pause' }, t('draftTag'))));
  root.replaceChildren(h('div', { class: 'cg-start' },
    topNav(false),
    h('header', {}, h('h1', {}, t('create')),
      h('p', { class: 'cg-lede' }, t('createFlow'))),
    h('section', { class: 'cg-card' }, h('div', { class: 'label' }, t('newDraft')), h('div', { class: 'cg-news' }, scratch, variant),
      providerNote(settings)),
    h('section', { class: 'cg-card' }, h('div', { class: 'label' }, t('continueDraft')), h('div', { class: 'cg-drafts loaded' }, ...rows))));
  revealText(root.querySelector('h1')!);
}

/** One line saying why sending is off, or null when it is on. */
function sendBlocked(settings: Settings | null): Key | null {
  if (!settings) return 'settingsUnread'; // fail closed: the page cannot tell whether a call would cost
  if (settings.provider === 'claude') return settings.claude_sdk ? null : 'claudeNeedsSdk';
  if (settings.provider !== 'openai') return 'needOpenai';
  if (!settings.openai_key) return 'needKey';
  return null;
}

function providerNote(settings: Settings | null): HTMLElement | null {
  const blocked = sendBlocked(settings);
  return blocked ? h('p', { class: 'hint warn' }, `${t(blocked)} `, h('a', { href: '/#settings' }, t('openSettings'))) : null;
}

async function pickSource() {
  let catalog: Scenario[];
  try { catalog = await api<Scenario[]>('/api/scenarios'); } catch (error) { toast([errorText(error)], 'bad'); return; }
  let picked = catalog[0];
  const scl = h('div', { class: 'scl' });
  const cards = catalog.map(sc => {
    const b = h('button', { type: 'button', class: `sc${sc === picked ? ' on' : ''}` }, h('b', {}, sc.name),
      h('small', {}, sc.research_question), sc.extends ? h('em', {}, `← ${sc.extends}`) : null);
    b.onclick = () => { picked = sc; scl.querySelectorAll('.sc').forEach(x => x.classList.toggle('on', x === b)); };
    b.ondblclick = () => void go();
    return b;
  });
  scl.append(...cards);
  const search = searchBox(t('searchScenario'), value => {
    const q = value.trim().toLowerCase();
    cards.forEach((c, i) => { c.hidden = !catalog[i].name.toLowerCase().includes(q); });
  });
  const back = h('button', { type: 'button' }, t('back'));
  const ok = h('button', { type: 'button', class: 'primary-btn' }, t('startVariant'));
  const note = h('p', { class: 'hint' }, t('variantNote'));
  const d = dialog(t('pickSource'), [search, scl, note], [back, ok]);
  scl.style.marginTop = '8px';
  back.onclick = () => d.close();
  const go = async () => {
    if (!picked) return;
    ok.disabled = true;
    try {
      const made = await api<Draft>('/api/drafts', { method: 'POST', body: { mode: 'variant', source: picked.name } });
      location.href = `/create.html?draft=${made.id}`;
    } catch (error) {
      ok.disabled = false;
      note.className = 'hint warn';
      note.textContent = errorText(error);
      shake(note);
    }
  };
  ok.onclick = () => void go();
}

// ---- work screen ----
type Tab = 'org' | 'people' | 'work' | 'schedule' | 'experiment' | 'yaml';
const TABS: [Tab, Key][] = [['org', 'tabOrg'], ['people', 'tabPeople'], ['work', 'tabWork'], ['schedule', 'tabSchedule'],
  ['experiment', 'tabExperiment'], ['yaml', 'tabYaml']];

async function work(id: string) {
  root.replaceChildren(h('div', { class: 'cg-start' }, topNav(true), skeleton(t('loading'), 2, 'cards')));
  let draft: Draft;
  try {
    draft = await api<Draft>(`/api/drafts/${encodeURIComponent(id)}`);
  } catch (error) {
    root.replaceChildren(h('div', { class: 'cg-start' }, topNav(true),
      h('section', { class: 'cg-card' }, h('p', { class: 'hint warn' }, errorText(error)))));
    return;
  }
  const settings = await api<Settings>('/api/settings').catch(() => null);
  const blocked = sendBlocked(settings);
  let role: Role = 'baseline', tab: Tab = 'org', busy = false, saving = false; // one request at a time: a turn or a save
  let pending: { text: string; files: string[] } | null = null;
  let undo: Record<string, unknown>[] = []; // what puts back each hand edit since the AI last wrote
  let attached: Attachment[] = [];

  // frame
  const title = h('b', {});
  const mode = h('span', { class: 'cg-mode' });
  const bar = h('header', { class: 'cg-bar' }, navPill([{ href: '/', icon: ICONS.home, label: t('menu') },
    { href: '/create.html', icon: ICONS.list, label: t('draftList') }]),
  gooeyPlus(), h('div', { class: 'cg-title' }, title, mode));

  const log = h('div', { class: 'cg-log', 'aria-live': 'polite' });
  const chips = h('div', { class: 'cg-chips' });
  const input = h('textarea', { rows: '3', placeholder: t('askPlaceholder') }) as HTMLTextAreaElement;
  const picker = h('input', { type: 'file', accept: '.md,text/markdown', multiple: '', hidden: '' }) as HTMLInputElement;
  const attach = h('button', { type: 'button', class: 'cg-attach', title: t('attachHint') }, `📎 ${t('attachMd')}`);
  const send = h('button', { type: 'button', class: 'primary-btn cg-send' }, h('span', { class: 'swap' }, t('send')), settings?.provider === 'openai' ? paidTag() : null);
  const reason = h('div', { class: 'cg-reason' });
  // Sending is a paid call: say so by the Send button (model and per-message cap from the server).
  const cost = settings?.provider === 'openai' && settings.model_decide && settings.generation_token_cap
    ? h('div', { class: 'cg-cost' }, t('paidCall', { model: settings.model_decide, cap: settings.generation_token_cap.toLocaleString() }))
    : settings?.provider === 'claude' && settings.claude_model_decide && settings.generation_token_cap
    ? h('div', { class: 'cg-cost' }, t('claudeCall', { model: settings.claude_model_decide, cap: settings.generation_token_cap.toLocaleString() }))
    : null;
  const chat = h('section', { class: 'cg-panel cg-chat' }, log,
    h('div', { class: 'cg-compose' }, chips, input, reason, h('div', { class: 'cg-compose-foot' }, attach, picker,
      h('span', { class: 'cg-keys' }, t('enterHint')), send), cost));

  const versions = h('div', { class: 'cg-versions' });
  const tabs = h('nav', { class: 'cg-tabs', role: 'tablist' });
  const body = h('div', { class: 'cg-pbody' });
  const status = h('div', { class: 'cg-status' });
  const savedLine = h('div', { class: 'cg-saved' });
  const save = h('button', { type: 'button', class: 'primary-btn cg-savebtn' }, h('span', { class: 'swap' }, t('saveDraft')));
  const saveWhy = h('span', { class: 'cg-why' });
  const back = h('button', { type: 'button', class: 'cg-undo' }, h('span', { class: 'nav-ico', 'aria-hidden': 'true' }), t('edUndo'));
  back.firstElementChild!.innerHTML = ICONS.undo;
  const preview = h('section', { class: 'cg-panel cg-preview' }, h('div', { class: 'cg-phead' }, versions, tabs), body,
    h('div', { class: 'cg-pfoot' }, status, h('div', { class: 'cg-saverow' }, savedLine, h('span', { class: 'spacer' }), saveWhy, back, save)));

  root.replaceChildren(h('div', { class: 'cg-work' }, bar, h('div', { class: 'cg-split' }, chat, preview)));

  for (const [key, label] of TABS) {
    const b = h('button', { type: 'button', role: 'tab', 'data-tab': key }, t(label));
    b.onclick = () => { tab = key; drawPreview(); };
    tabs.append(b);
  }

  // ---- chat ----
  const drawLog = () => {
    const lines = draft.messages.map(m => m.role === 'check'
      ? h('div', { class: `cg-msg check${failedCheck(m.text) ? ' bad' : ''}` }, `⚙ ${m.text}`)
      : h('div', { class: `cg-msg ${m.role}` }, h('div', { class: 'cg-bubble' }, m.text),
        m.role === 'ai' && m.tokens ? h('small', { class: 'cg-tokens' }, t('tokensN', { n: m.tokens.toLocaleString() })) : null));
    if (!lines.length && !pending) {
      lines.push(h('div', { class: 'cg-msg ai intro' }, h('div', { class: 'cg-bubble' },
        draft.mode === 'variant' ? t('introVariant', { source: draft.source ?? '' }) : t('introScratch'))));
    }
    if (pending) {
      lines.push(h('div', { class: 'cg-msg user' }, h('div', { class: 'cg-bubble' }, pending.text,
        ...pending.files.map(name => h('span', { class: 'cg-filetag' }, `📄 ${name}`)))));
      lines.push(h('div', { class: 'cg-msg ai' }, h('div', { class: 'cg-bubble cg-busy organic' }, h('span', { class: 'shimmer' }, t('generating')), h('span', { class: 'cg-dots' }))));
    }
    log.replaceChildren(...lines);
    log.scrollTop = log.scrollHeight;
  };

  const drawCompose = () => {
    chips.replaceChildren(...attached.map(f => {
      const x = h('button', { type: 'button', title: t('removeFile') }, '×');
      x.onclick = () => { attached = attached.filter(a => a !== f); drawCompose(); };
      x.disabled = busy;
      return h('span', { class: 'cg-chip' }, `📄 ${f.name}`, h('small', {}, `${Math.ceil(bytes(f.text) / 1000)} KB`), x);
    }));
    chips.hidden = !attached.length;
    input.disabled = busy;
    attach.disabled = busy;
    send.disabled = busy || saving || blocked !== null;
    swapText(send.firstElementChild as HTMLElement, t(busy ? 'sending' : 'send'));
    reason.replaceChildren(...(blocked ? [`${t(blocked)} `, h('a', { href: '/#settings' }, t('openSettings'))] : []));
    reason.hidden = !blocked;
  };

  attach.onclick = () => picker.click();
  picker.onchange = async () => {
    for (const file of Array.from(picker.files ?? [])) {
      if (!/\.(md|markdown)$/i.test(file.name) && file.type !== 'text/markdown') {
        toast([t('onlyMd', { name: file.name })], 'bad');
        continue;
      }
      const text = await file.text();
      const others = attached.filter(a => a.name !== file.name);
      if (bytes(text) > EACH_LIMIT || others.reduce((n, a) => n + bytes(a.text), bytes(text)) > ALL_LIMIT) {
        toast([t('errAttachLimit')], 'bad');
        continue;
      }
      attached = [...others, { name: file.name, text }];
    }
    picker.value = '';
    drawCompose();
  };

  const submit = async () => {
    const text = input.value.trim();
    if (busy || saving || blocked || (!text && !attached.length)) return;
    busy = true;
    pending = { text, files: attached.map(f => f.name) };
    drawLog();
    drawCompose();
    drawFoot();
    try {
      const next = await api<Draft>(`/api/drafts/${draft.id}/messages`, { method: 'POST', body: { text, files: attached } });
      input.value = '';
      attached = [];
      undo = [];
      show(next);
    } catch (error) {
      // The text and the files stay in the composer for a retry; they clear only on success.
      if (error instanceof ApiError && error.status === 502) {
        // The server kept the message, its files and a "생성 실패" line: show the stored draft.
        // Resending a file under the same name replaces it there rather than doubling it.
        try { show(await api<Draft>(`/api/drafts/${draft.id}`)); } catch { /* keep what is on screen */ }
      }
      toast([errorText(error)], 'bad');
      shake(input);
    } finally {
      busy = false;
      pending = null;
      drawLog();
      drawCompose();
      drawFoot();
      input.focus();
    }
  };
  send.onclick = () => void submit();
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { // 229: a Korean IME still composing
      e.preventDefault();
      void submit();
    }
  });

  // ---- preview ----
  const current = () => draft.versions[role];
  const other = () => draft.versions[role === 'baseline' ? 'variant' : 'baseline'];

  // ---- editing by hand (draft-edit.ts): free, no model call ----
  /** A variant draft's baseline is an existing scenario, which stays as it is. */
  const editable = () => draft.mode === 'scratch' || role === 'variant';
  const store = async (body: Record<string, unknown>): Promise<string | null> => {
    if (busy || saving) return t('errBusy');
    saving = true;
    drawFoot();
    drawCompose();
    try {
      const top = body.start ? 0 : preview.querySelector('.cg-pbody')!.scrollTop;
      const next = await api<Draft>(`/api/drafts/${draft.id}/edit`, { method: 'POST', body: { ...body, updated: draft.updated } });
      show(next);
      preview.querySelector('.cg-pbody')!.scrollTop = top;
      return null;
    } catch (error) {
      return errorText(error);
    } finally {
      saving = false;
      drawFoot();
      drawCompose();
    }
  };
  /** Stores an edit and remembers what puts it back. */
  const edit = async (what: string, versionsNow: Partial<Record<Role, unknown>>, settingsNow: DraftSettings = {}) => {
    const before = {
      versions: Object.fromEntries(Object.keys(versionsNow).map(r => [r, draft.versions[r as Role]])),
      settings: Object.fromEntries(Object.keys(settingsNow).map(k => [k, draft[k as keyof DraftSettings]])),
    };
    const refused = await store({ versions: versionsNow, settings: settingsNow, note: what });
    if (refused !== null) return refused;
    undo.push(before);
    drawFoot();
    toast([t('edApplied', { what })], 'ok');
    return null;
  };
  back.onclick = async () => {
    const before = undo[undo.length - 1];
    if (!before) return;
    const refused = await store({ ...before, note: t('edUndo') });
    if (refused !== null) { toast([refused], 'bad'); return; }
    undo.pop();
    drawFoot();
    toast([t('edUndone')]);
  };
  const forms = draftEditor({
    version: () => current()!,
    // A shared premise goes to both versions of a pair; what the variant changes is its own.
    both: () => (draft.mode === 'scratch' && draft.versions.baseline && draft.versions.variant ? role === 'baseline' : undefined),
    settings: () => ({ title: draft.title, factor: draft.factor, experiment: draft.experiment }),
    save: async (what, change, both, settingsNow) => {
      const made: Partial<Record<Role, Version>> = {};
      try {
        if (change) for (const r of both ? ROLES : [role]) { made[r] = structuredClone(draft.versions[r]!); change(made[r]!); }
      } catch (error) {
        if (!isNotThere(error)) throw error;
        return t('edNotInBoth');
      }
      return edit(what, made, settingsNow);
    },
  });
  const pencil = (name: string, open: () => void) => (editable() ? editButton(t('edEdit', { name }), open) : null);
  const adder = (label: string, open: () => void, named = false) => (editable() ? addButton(label, open, named) : null);

  const startVariant = () => openForm({ title: t('edStart'), hint: t('edStartNote'), adding: true, values: { factor: draft.factor ?? 'disposition' },
    fields: [{ key: 'factor', label: t('factor'), kind: 'pick', options: FACTOR_KINDS.map(([v, k]) => [v, t(k)]) }],
    apply: x => edit(t('edStartWhat'), { variant: draft.versions.baseline }, { factor: String(x.factor) }) });
  const lockedNote = () => {
    const start = draft.versions.variant ? null : h('button', { type: 'button', class: 'primary' }, t('edStart'));
    if (start) start.onclick = startVariant;
    return h('div', { class: 'cg-locked' }, h('span', {}, t(start ? 'edLocked' : 'edLockedHas')), start);
  };

  const editYaml = async () => {
    const at = role;
    let text: string;
    try { ({ text } = await api<{ text: string }>(`/api/drafts/${draft.id}/yaml?role=${at}`)); } catch (error) { toast([errorText(error)], 'bad'); return; }
    openForm({ title: t('edYaml'), hint: t('edYamlHint'), values: { text }, fields: [{ key: 'text', label: 'YAML', kind: 'code', required: true }],
      apply: x => edit('YAML', { [at]: x.text }) });
  };

  const drawPreview = () => {
    const hasVariant = draft.versions.variant !== null;
    if (!hasVariant) role = 'baseline';
    versions.replaceChildren(...(hasVariant ? [segmented<Role>([['baseline', 'baseline'], ['variant', 'variantLabel']], role,
      v => { role = v; drawPreview(); })] : []));
    versions.hidden = !hasVariant;
    tabs.querySelectorAll<HTMLButtonElement>('button').forEach(b => {
      const on = b.dataset.tab === tab;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', String(on));
    });
    const v = current();
    if (!v) {
      body.replaceChildren(h('div', { class: 'cg-empty' }, t(draft.mode === 'variant' ? 'noVersion' : 'noDraftYet')));
      return;
    }
    let content: Node[];
    try {
      content = { org: orgTab, people: peopleTab, work: workTab, schedule: scheduleTab, experiment: experimentTab, yaml: yamlTab }[tab](v);
    } catch {
      content = [h('div', { class: 'cg-empty' }, t('cannotDraw'))];
    }
    const errors = draft.checks[role];
    body.replaceChildren(...(editable() ? [] : [lockedNote()]), ...(errors?.length && tab !== 'yaml' ? [h('p', { class: 'hint warn cg-inline' }, t('drawnWithErrors'))] : []), ...content);
    body.scrollTop = 0;
  };

  const people = (v: Version) => list<Person>(v.company?.people);
  const nameOf = (v: Version) => {
    const names = new Map(people(v).map(p => [p.id, p.name || p.id] as const));
    return (id: string | null | undefined) => (id ? names.get(id) ?? id : '—');
  };
  const deptOf = (v: Version) => {
    const depts = list<{ id: string; name: string }>(v.company?.departments);
    return (id: string | null | undefined) => {
      const i = depts.findIndex(d => d.id === id);
      return { name: i >= 0 ? depts[i].name : id ?? '—', color: DEPT_COLORS[(i >= 0 ? i : depts.length) % DEPT_COLORS.length] };
    };
  };
  const dot = (color: string) => h('span', { class: 'cg-dot', style: `background:${color}` });
  /** `add` sits on the heading's line. */
  const section = (label: string, add: Node | null, ...children: (Node | null)[]) => h('section', { class: 'cg-sec' }, h('div', { class: 'cg-sec-head' }, h('h3', {}, label), add), ...children);

  function orgTab(v: Version): Node[] {
    const all = people(v), ids = new Set(all.map(p => p.id)), dept = deptOf(v);
    const kids = new Map<string | null, Person[]>();
    for (const p of all) {
      const boss = p.reports_to && ids.has(p.reports_to) && p.reports_to !== p.id ? p.reports_to : null;
      kids.set(boss, [...(kids.get(boss) ?? []), p]);
    }
    const seen = new Set<string>();
    const tree = (boss: string | null): HTMLElement | null => {
      const under = (kids.get(boss) ?? []).filter(p => !seen.has(p.id));
      if (!under.length) return null;
      under.forEach(p => seen.add(p.id));
      return h('ul', { class: 'cg-tree' }, ...under.map(p => {
        const d = dept(p.department);
        return h('li', {}, h('div', { class: 'cg-node' }, dot(d.color), h('b', {}, p.name || p.id),
          h('span', {}, p.role ?? ''), h('small', {}, `${d.name}${p.position ? ` · ${p.position}` : ''} · ${p.id}`), pencil(p.name || p.id, () => forms.person(p))), tree(p.id));
      }));
    };
    const top = tree(null);
    const loose = all.filter(p => !seen.has(p.id)); // a reports_to loop: shown flat rather than lost
    const legend = h('div', { class: 'cg-legend' }, ...list<{ id: string; name: string }>(v.company?.departments)
      .map(d => h('span', {}, dot(dept(d.id).color), d.name)));
    return [h('div', { class: 'cg-org-head' }, h('b', {}, v.company?.organization ?? ''), h('span', {}, v.company?.project ?? ''), pencil(t('edCompany'), forms.company), adder(t('edPerson'), () => forms.person(), true)),
      legend, top ?? h('div', { class: 'cg-empty' }, t('noPeople')),
      loose.length ? section(t('orgLoop'), null, h('ul', { class: 'cg-tree' }, ...loose.map(p => h('li', {}, h('div', { class: 'cg-node' },
        dot(dept(p.department).color), h('b', {}, p.name || p.id), h('small', {}, `→ ${p.reports_to ?? ''}`), pencil(p.name || p.id, () => forms.person(p))))))) : null]
      .filter((n): n is HTMLElement => n !== null);
  }

  function peopleTab(v: Version): Node[] {
    const dept = deptOf(v);
    const before = new Map(people(other() ?? v).map(p => [p.id, p] as const));
    const compare = role === 'variant' && draft.versions.baseline !== null;
    const trait = (p: Person, key: 'communication_style' | 'pressure_response' | 'conflict_engagement_style', label: Key) => {
      const changed = compare && (before.get(p.id)?.[key] ?? '') !== (p[key] ?? '');
      return [h('dt', {}, t(label)), h('dd', { class: changed ? 'cg-changed' : '' }, p[key] || '—',
        changed ? h('span', { class: 'cg-changed-tag' }, t('changed')) : null)];
    };
    const plus = adder(t('edPerson'), () => forms.person(), true);
    return [...(plus ? [h('div', { class: 'cg-over' }, plus)] : []), h('div', { class: 'cg-people' }, ...people(v).map(p => {
      const d = dept(p.department);
      return h('article', { class: 'cg-person' },
        h('div', { class: 'cg-person-head' }, dot(d.color), h('b', {}, p.name || p.id), p.disc ? h('span', { class: 'cg-disc', title: 'DISC' }, p.disc) : null, pencil(p.name || p.id, () => forms.person(p))),
        h('div', { class: 'cg-person-sub' }, `${d.name} · ${p.role ?? ''}`),
        h('dl', {}, ...trait(p, 'communication_style', 'commStyle'), ...trait(p, 'pressure_response', 'pressureStyle'),
          ...trait(p, 'conflict_engagement_style', 'conflictStyle')));
    }))];
  }

  const dueAt = (v: Version, tick: number) => {
    const s = v.scenario;
    return shortClock(tick, (s.ticks_per_day || 32) + (s.overtime_ticks ?? OVERTIME), s.max_days || 1);
  };
  const meta = (...parts: (string | Node | null | false)[]) =>
    h('div', { class: 'cg-meta' }, ...parts.filter((p): p is string | Node => !!p).flatMap((p, i) => (i ? [' · ', p] : [p])));

  function workTab(v: Version): Node[] {
    const s = v.scenario, name = nameOf(v), dept = deptOf(v);
    const runtime = new Map(list<{ id: string; effort_ticks: number; due: number }>(s.task_runtime).map(r => [r.id, r] as const));
    const unowned = new Set(list<string>(s.unassigned));
    const names = (ids: unknown) => list<string>(ids).map(name).join(', ');
    const core = list<Task>(v.company?.tasks).map(task => {
      const r = runtime.get(task.id);
      return h('li', { class: 'cg-item' }, h('div', { class: 'cg-item-head' }, h('span', { class: 'cg-id' }, task.id), h('b', {}, task.name),
        unowned.has(task.id) ? h('span', { class: 'st pause' }, t('unowned')) : null, pencil(task.name, () => forms.task(task))),
      meta(unowned.has(task.id) ? false : t('ownerIs', { name: name(task.owner) }), r ? duration(r.effort_ticks) : false,
        r ? t('dueAt', { at: dueAt(v, r.due) }) : false,
        list(task.reviewers).length ? t('signOff', { names: names(task.reviewers) }) : t('noSignOff'),
        task.authority_scope ? h('span', { class: 'cg-tag' }, task.authority_scope) : null,
        list(task.predecessors).length ? t('after', { ids: list<string>(task.predecessors).join(', ') }) : false));
    });
    const projects = list<Project>(s.projects).map(p => h('li', { class: 'cg-item' },
      h('div', { class: 'cg-item-head' }, dot(dept(p.department).color), h('b', {}, p.name || p.id), h('span', { class: 'cg-id' }, p.id), pencil(p.name || p.id, () => forms.project(p))),
      meta(dept(p.department).name, t('leadSigns', { name: name(p.lead) }), t('dueAt', { at: dueAt(v, p.due) }),
        list(p.start_after).length ? t('startsAfter', { ids: list<string>(p.start_after).join(', ') }) : false),
      h('ol', { class: 'cg-steps' }, ...list<Step>(p.steps).map(st => h('li', {}, h('span', {}, st.name),
        meta(duration(st.effort_ticks), st.department ? t('crossPoint', { dept: dept(st.department).name }) : false,
          list(st.after).length ? t('after', { ids: list<string>(st.after).join(', ') }) : false), pencil(st.name, () => forms.step(p, st))))),
      adder(`${p.name} ${t('edStep')}`, () => forms.step(p))));
    const extras = list<Extra>(s.extra_tasks);
    const arriving = extras.filter(x => x.arrives !== null && x.arrives !== undefined).sort((a, b) => (a.arrives ?? 0) - (b.arrives ?? 0));
    const routine = extras.filter(x => x.arrives === null || x.arrives === undefined);
    const extraRow = (x: Extra, arrives: boolean) => h('li', { class: 'cg-item' },
      h('div', { class: 'cg-item-head' }, arrives ? h('span', { class: 'cg-time' }, dueAt(v, x.arrives ?? 0)) : null, h('b', {}, x.name), h('span', { class: 'cg-id' }, x.id), pencil(x.name, () => forms.extra(arrives, x))),
      meta(arrives ? (x.assign_scope ? t('assignedBy', { scope: x.assign_scope }) : false) : t('ownerIs', { name: name(x.owner) }),
        duration(x.effort_ticks), t('dueAt', { at: dueAt(v, x.due) }),
        list(x.reviewers).length ? t('signOff', { names: names(x.reviewers) }) : false));
    return [
      section(t('coreTasks', { n: core.length }), adder(t('edTask'), () => forms.task()), core.length ? h('ul', { class: 'cg-items' }, ...core) : h('div', { class: 'cg-empty' }, t('none'))),
      section(t('projectsN', { n: projects.length }), adder(t('edProject'), () => forms.project()), projects.length ? h('ul', { class: 'cg-items' }, ...projects) : h('div', { class: 'cg-empty' }, t('none'))),
      section(t('arrivingN', { n: arriving.length }), adder(t('edArriving'), () => forms.extra(true)), arriving.length ? h('ul', { class: 'cg-items' }, ...arriving.map(x => extraRow(x, true))) : h('div', { class: 'cg-empty' }, t('none'))),
      ...(routine.length || editable() ? [section(t('routineN', { n: routine.length }), adder(t('edRoutine'), () => forms.extra(false)),
        routine.length ? h('ul', { class: 'cg-items' }, ...routine.map(x => extraRow(x, false))) : h('div', { class: 'cg-empty' }, t('none')))] : []),
    ];
  }

  function scheduleTab(v: Version): Node[] {
    const s = v.scenario, name = nameOf(v);
    const who = (ids: unknown) => list<string>(ids).map(name).join(', ');
    interface Row { day: number; tick: number; ticks: number; kind: string; label: string; text: string; who: string; open?: () => void }
    const rows: Row[] = [
      ...list<Meeting>(s.engine?.meetings).map(m => ({ day: m.day, tick: m.tick, ticks: m.duration_ticks, kind: 'meeting', label: t('meeting'),
        text: m.agenda, who: `${t('organizer', { name: name(m.organizer) })} · ${who(m.participants)}`, open: () => forms.meeting(m) })),
      ...list<Shock>(s.engine?.shocks).map(x => ({ day: x.day, tick: x.tick, ticks: 0, kind: 'shock', label: t('shock'),
        text: `${x.kind.replace(/_/g, ' ')}${x.task ? ` · ${x.task}` : ''}`, who: x.agent ? name(x.agent) : '', open: () => forms.shock(x) })),
      ...list<Block>(s.weekly_operations?.blocks).map(b => ({ day: b.day, tick: b.tick, ticks: b.duration_ticks, kind: 'block',
        label: BLOCKS[b.kind] ? t(BLOCKS[b.kind]) : b.kind, text: b.text, who: who(b.participants), open: () => forms.block(b) })),
    ];
    if (s.weekly_operations) {
      const days = new Set([0, ...rows.map(r => r.day)]);
      for (const day of days) rows.push({ day, tick: s.weekly_operations.lunch_start_tick ?? 16, ticks: 4, kind: 'lunch', label: t('lunch'), text: '', who: '' });
    }
    rows.sort((a, b) => a.day - b.day || a.tick - b.tick);
    const adds = editable() ? [h('div', { class: 'cg-over' }, ...([['meeting', () => forms.meeting()], ['edEvent', () => forms.shock()]] as [Key, () => void][])
      .map(([label, open]) => addButton(t(label), open, true)))] : [];
    if (!rows.length) return [...adds, h('div', { class: 'cg-empty' }, t('noSchedule'))];
    const multi = new Set(rows.map(r => r.day)).size > 1 || (s.max_days ?? 1) > 1;
    const out: Node[] = [];
    let day = -1;
    for (const r of rows) {
      if (multi && r.day !== day) { day = r.day; out.push(h('h3', { class: 'cg-day' }, t('dayN', { n: day + 1 }))); }
      out.push(h('div', { class: `cg-slot ${r.kind}` },
        h('div', { class: 'cg-time' }, r.ticks ? `${hm(r.tick)}–${hm(r.tick + r.ticks)}` : hm(r.tick)),
        h('div', { class: 'cg-slot-body' }, h('span', { class: `cg-kind ${r.kind}` }, r.label), r.open ? pencil(r.label, r.open) : null, r.text ? h('span', { class: 'cg-slot-text' }, r.text) : null,
          r.who ? h('small', {}, r.who) : null)));
    }
    return [...adds, h('p', { class: 'hint cg-inline' }, t('clockRule')), ...out];
  }

  function experimentTab(v: Version): Node[] {
    const e = draft.experiment, s = v.scenario, name = nameOf(v);
    const subject = (x: string) => (x === 'all' ? t('everyone') : x.startsWith('partners_of:') ? t('partnersOf', { name: name(x.slice(12)) }) : name(x));
    const measure = (m: Measure) => h('li', {}, h('b', {}, METRICS[m.metric] ? t(METRICS[m.metric]) : m.metric), ` · ${subject(m.subject)}`,
      m.toward ? ` → ${name(m.toward)}` : '', h('span', { class: `cg-dir ${m.direction}` }, m.direction === 'up' ? ` ↑ ${t('goesUp')}` : ` ↓ ${t('goesDown')}`));
    const field = (label: Key, value: Node | string | null) => h('div', { class: 'cg-field' }, h('dt', {}, t(label)), h('dd', {}, value ?? '—'));
    const ul = (items: string[]) => (items.length ? h('ul', { class: 'cg-bullets' }, ...items.map(x => h('li', {}, x))) : '—');
    return [
      e ? section(t('experiment'), pencil(t('edExperiment'), forms.experiment), h('dl', { class: 'cg-fields' },
        field('experimentId', e.id || t('idOnSave')), field('thisRole', t(role === 'baseline' ? 'baseline' : 'variantLabel')),
        field('factor', factorName(e.factor ?? draft.factor)), field('hypothesis', e.hypothesis || null),
        field('measures', list<Measure>(e.measures).length ? h('ul', { class: 'cg-bullets' }, ...list<Measure>(e.measures).map(measure)) : null),
        field('behaviourChecks', ul(list<string>(e.behaviour_checks)))))
        : section(t('experiment'), pencil(t('edExperiment'), forms.experiment), h('div', { class: 'cg-empty' }, t('noExperiment'))),
      section(t('inScenario'), null, h('dl', { class: 'cg-fields' },
        field('researchQuestion', s.research_question || null), field('manipulated', s.manipulated_variable || null),
        field('fixedVars', list<string>(s.fixed_variables).length ? h('div', { class: 'cg-tags' }, ...list<string>(s.fixed_variables).map(x => h('span', { class: 'cg-tag' }, x))) : null),
        field('manipulationCheck', ul(list<string>(s.manipulation_check))))),
      section(t('materialsN', { n: draft.materials.length }), null, draft.materials.length
        ? h('ul', { class: 'cg-bullets' }, ...draft.materials.map(m => h('li', {}, `📄 ${m.name}`, h('small', {}, ` ${Math.ceil(bytes(m.text) / 1000)} KB`))))
        : h('div', { class: 'cg-empty' }, t('noMaterials'))),
    ];
  }

  function yamlTab(_v: Version): Node[] {
    const files = draft.files[role];
    const open = editable() ? h('button', { type: 'button', class: 'primary' }, t('edYaml')) : null;
    if (open) open.onclick = () => void editYaml();
    const top = open ? [h('div', { class: 'cg-over' }, open)] : [];
    if (!files) return [...top, h('div', { class: 'cg-empty' }, t('yamlAfterPass'))];
    return [...top, h('p', { class: 'hint cg-inline' }, t('yamlNote')), ...Object.entries(files).map(([path, text]) => {
      const icon = h('span', { class: 'nav-ico', 'aria-hidden': 'true' }), label = h('span', { class: 'swap' }, t('copy'));
      swapIcon(icon, 'copy', ICONS.copy);
      const copy = h('button', { type: 'button', class: 'cg-copy' }, icon, label);
      copy.onclick = async () => {
        try {
          await navigator.clipboard.writeText(text);
          swapIcon(icon, 'check', ICONS.check);
          swapText(label, t('copied'));
        } catch { swapText(label, t('copyFailed')); shake(copy); }
        setTimeout(() => { swapIcon(icon, 'copy', ICONS.copy); swapText(label, t('copy')); }, 1600);
      };
      return h('div', { class: 'cg-file' }, h('div', { class: 'cg-file-head' }, h('code', {}, path), copy), h('pre', {}, text));
    })];
  }

  // ---- checks, the pair's differences, save ----
  const saveBlock = (): Key | null => {
    const present = ROLES.filter(r => draft.versions[r] !== null);
    if (draft.mode === 'variant' && !draft.versions.variant) return 'errVariantFirst';
    if (!present.length) return 'errNothing';
    if (present.some(r => draft.checks[r]?.length !== 0)) return 'errFixFirst';
    return null;
  };

  const drawFoot = () => {
    const checks: Node[] = [];
    for (const r of ROLES) {
      const errors = draft.checks[r];
      if (errors === null || draft.versions[r] === null) continue;
      const label = t(r === 'baseline' ? 'baseline' : 'variantLabel');
      checks.push(errors.length
        ? h('details', { class: 'cg-check bad' }, h('summary', {}, `⚠ ${label} · ${t('errorsN', { n: errors.length })}`),
          h('ul', {}, ...errors.map(x => h('li', {}, x))))
        : h('div', { class: 'cg-check ok' }, `✓ ${label} · ${t('checkPass')}`));
    }
    if (!checks.length) checks.push(h('div', { class: 'cg-check' }, t('noChecksYet')));
    status.replaceChildren(h('div', { class: 'cg-checks' }, ...checks), ...(draft.versions.variant ? [diffLine()] : []));

    savedLine.replaceChildren(...(draft.saved.length ? [h('span', {}, t('savedAs')), ...draft.saved.map(liveLink)] : []));
    const why = saveBlock();
    save.disabled = why !== null || busy || saving;
    back.hidden = !undo.length;
    back.disabled = busy || saving;
    swapText(save.firstElementChild as HTMLElement, t(saving ? 'saving' : 'saveDraft'));
    save.title = why ? t(why) : '';
    saveWhy.textContent = why ? t(why) : '';
  };

  const counts = (rows: Change[]) => {
    const by = new Map<string, number>();
    rows.forEach(r => by.set(r.factor, (by.get(r.factor) ?? 0) + 1));
    return [...by].map(([f, n]) => t('factorCount', { factor: factorName(f), n })).join(', ');
  };
  const changeList = (rows: Change[]) => h('ul', { class: 'cg-changes' }, ...rows.map(r => h('li', {},
    h('code', {}, r.path), h('span', { class: 'cg-factor' }, factorName(r.factor)),
    h('div', { class: 'cg-ab' }, h('span', { class: 'a' }, short(r.a)), ' → ', h('span', { class: 'b' }, short(r.b))))));

  function diffLine(): Node {
    const label = h('b', {}, t('diffTitle'));
    if (draft.checks.baseline?.length !== 0 || draft.checks.variant?.length !== 0) {
      return h('div', { class: 'cg-diff' }, label, ' ', t('diffNeedsPass'));
    }
    if (!draft.diff.length) return h('div', { class: 'cg-diff warn' }, label, ' ', t('diffNone'));
    const intended = t('intendedFactor', { factor: factorName(draft.factor) });
    if (!draft.outside.length) {
      return h('details', { class: 'cg-diff ok' }, h('summary', {}, label, ` ✓ ${counts(draft.diff)} · ${t('diffOnlyFactor')}`),
        h('div', { class: 'hint' }, intended), changeList(draft.diff));
    }
    const outsidePaths = new Set(draft.outside.map(r => r.path));
    const inside = draft.diff.filter(r => !outsidePaths.has(r.path));
    return h('details', { class: 'cg-diff warn', open: '' },
      h('summary', {}, label, ` ⚠ ${t('outsideN', { n: draft.outside.length })}${inside.length ? ` · ${t('insideAre', { list: counts(inside) })}` : ''}`),
      h('div', { class: 'hint' }, intended), changeList(draft.outside),
      inside.length ? h('details', {}, h('summary', {}, t('showInside', { n: inside.length })), changeList(inside)) : null);
  }

  const confirmOutside = () => new Promise<boolean>(resolve => {
    const no = h('button', { type: 'button' }, t('cancel'));
    const yes = h('button', { type: 'button', class: 'primary-btn' }, t('saveAnyway'));
    const d = dialog(t('outsideTitle'), [h('p', {}, t('outsideBody', { factor: factorName(draft.factor) })),
      h('div', { class: 'cg-dialog-list' }, changeList(draft.outside))], [no, yes]);
    let answer = false;
    no.onclick = () => d.close();
    yes.onclick = () => { answer = true; d.close(); };
    d.addEventListener('close', () => resolve(answer));
  });

  save.onclick = async () => {
    const accept = draft.outside.length ? await confirmOutside() : false;
    if ((draft.outside.length && !accept) || busy || saving) return;
    saving = true;
    drawFoot();
    drawCompose();
    try {
      const next = await api<Draft>(`/api/drafts/${draft.id}/save`, { method: 'POST', body: { accept_outside: accept } });
      show(next);
      const names = next.saved;
      toast([t('savedToast', { names: names.join(', ') }), ' ', ...(names.length ? [liveLink(names[names.length - 1])] : [])], 'ok');
      confetti(save);
    } catch (error) {
      toast([errorText(error)], 'bad');
    } finally {
      saving = false;
      drawFoot();
      drawCompose();
    }
  };

  // ---- one draft on screen ----
  function show(next: Draft) {
    const hadVariant = draft.versions.variant !== null;
    draft = next;
    if (!hadVariant && draft.versions.variant) role = 'variant'; // a new variant: show what just arrived
    title.textContent = draft.title || t('untitled');
    mode.textContent = draft.mode === 'variant' ? `${t('modeVariant')} · ${draft.source ?? ''}` : t('modeScratch');
    drawLog();
    drawPreview();
    drawFoot();
  }

  if (draft.versions.variant) role = 'variant'; // the pair's newer half, where the differences show
  show(draft);
  drawCompose();
  if (!blocked) input.focus();
}

const BLOCKS: Record<string, Key> = { preparation: 'blockPrep', external_meeting: 'blockExternal', transition: 'blockTransition', briefing: 'blockBriefing' };
const METRICS: Record<string, Key> = { stress: 'metricStress', mood: 'metricMood', relation: 'metricRelation', task_completion: 'metricTasks', rest_ratio: 'metricRest' };

const draftId = new URLSearchParams(location.search).get('draft');
void (draftId ? work(draftId) : start());
