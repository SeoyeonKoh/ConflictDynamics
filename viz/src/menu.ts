// The menu page: live run, replay, scenario creation and settings.
// Mockups: docs/archive/feature_design/specs/2026-11-03-viz-main-menu/*.html
import { t, translate, type Key } from './i18n';
import { drawRuler, rulerKey } from './approvals';
import { startingRelations } from './happenings';
import type { ServerMessage } from './messages';
import { burst, popNumber, shake, skeleton, successCheck, swapText } from './motion';
import { applyTheme, getLang, getLiked, getPrice, getTheme, setLang, setLiked, setPrice, setTheme, type Lang, type Theme } from './prefs';
import { Replay } from './replay';
import { runName, runParts, runPath, type Summary } from './runs';
import { DAY_SPAN, duration, hm } from './time';
import { api, dialog, h, ICONS as UI_ICONS, paidTag, searchBox, segmented } from './ui';
import { World } from './world';

// Old links (`/?replay=…`, `/?ws=…`) open the viewer as they used to.
const params = new URLSearchParams(location.search);
if (params.has('replay') || params.has('ws') || params.has('live')) {
  location.replace('/view.html' + location.search);
}
applyTheme();

// ---- server ----
export interface Settings {
  provider: 'openai' | 'demo' | 'claude'; model_decide: string; model_speak: string; model_embed: string;
  max_total_tokens: number | null; openai_key: boolean;
  claude_model_decide: string; claude_model_speak: string; claude_embed: 'local' | 'openai';
  model_embed_local: string; claude_max_concurrent: number; claude_max_total_tokens: number | null;
  /** Packages installed, a login token in .env (null: unknown), and whether a run now is paid. */
  claude_sdk: boolean; local_embed: boolean; claude_login: boolean | null; paid: boolean;
}
export interface RunRow {
  run: string; scenario: string | null; status: string; model: string | null; backend: string | null;
  ticks: number; days: number; tokens: number; modified: number; resumable: boolean; paid: boolean;
  paused_tick: number | null; live: { id: string; port: number } | null; tape: boolean;
}
export interface LiveRun { id: string; run: string; port: number; scenario: string | null; tick: number | null; day: number | null; status: string }

/** Opens a dialog's frame at once while its data loads, so a click always answers; a load
 * quicker than a blink shows nothing. Returns what closes it once the real dialog is ready. */
function loading(title: string): () => void {
  let frame: HTMLDialogElement | null = null;
  const timer = setTimeout(() => {
    frame = dialog(title, [skeleton(t('loading'))], []);
  }, 120);
  return () => {
    clearTimeout(timer);
    frame?.close();
  };
}

/** A label over its control, tied to the input in it. */
let fields = 0;
function field(key: Key, control: HTMLElement) {
  const label = h('label', {}, t(key)), input = control.matches('input') ? control : control.querySelector('input');
  if (input) label.htmlFor = input.id = `field-${++fields}`;
  return h('div', { class: 'field' }, label, control);
}

/** A token cap input with a cap/unlimited switch; `value()` is null for unlimited. */
export function capInput(initial: number | null, hint?: HTMLElement) {
  const input = h('input', { inputmode: 'numeric' }) as HTMLInputElement;
  let unlimited = initial === null;
  const show = () => {
    input.disabled = unlimited;
    input.value = unlimited ? t('unlimited') : (initial ?? 2_000_000).toLocaleString();
    if (hint) {
      hint.className = unlimited ? 'hint warn' : 'hint';
      hint.textContent = unlimited ? t('unlimitedHint') : t('capHint');
    }
  };
  const seg = segmented<'cap' | 'none'>([['cap', 'capped'], ['none', 'unlimited']], unlimited ? 'none' : 'cap', v => {
    if (!unlimited) initial = Number(input.value.replace(/\D/g, '')) || initial;
    unlimited = v === 'none';
    show();
  });
  show();
  return {
    el: h('div', { class: 'keyrow' }, input, seg),
    value: (): number | null => (unlimited ? null : Number(input.value.replace(/\D/g, '')) || null),
  };
}

// ---- home ----
// Line icons in the viewer's style (24 grid, round 2px strokes); `fill` ones are solid shapes.
const ICONS = {
  play: '<path fill="currentColor" stroke="none" d="M8 5.5v13a1 1 0 0 0 1.5.86l10-6.5a1 1 0 0 0 0-1.72l-10-6.5A1 1 0 0 0 8 5.5z"/>',
  create: '<path d="M12 5v14M5 12h14"/>',
  settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  intro: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11.2v5.3M12 7.7v.01"/>',
};
function icon(name: keyof typeof ICONS): HTMLElement {
  const box = h('span', { class: 'ico', 'aria-hidden': 'true' });
  box.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
  return box;
}

/** "1일차 16:00" for a running run's row; nothing before its first tick. */
const liveClock = (r: LiveRun) => (r.tick === null ? ''
  : t('dayClock', { day: (r.day ?? 0) + 1, clock: hm(Math.max(0, r.tick - (r.day ?? 0) * DAY_SPAN)) }));

/** Tokens as money, when the viewer gave a price (settings): " · 약 $0.42". */
const money = (tokens: number | null) => {
  const price = getPrice();
  return price && tokens ? ` · ${t('money', { usd: ((tokens / 1e6) * price).toFixed(2) })}` : '';
};

const goTo = (r: RunRow) => { location.href = r.live ? `/view.html?live=${r.live.id}` : `/view.html?replay=${runPath(r.run)}`; };
const RECENT = 6;

async function home() {
  const root = document.getElementById('menu-root')!;
  let running: LiveRun[] = [];
  const button = (cls: string, name: keyof typeof ICONS | null, label: Key, hint: Key, onclick: () => void) => {
    const b = h('button', { type: 'button', class: cls, title: t(hint) }, name && icon(name), h('span', {}, t(label)));
    b.onclick = onclick;
    return b;
  };
  const live = button('primary-btn big', 'play', 'live', 'liveDesc', () => void openLiveSetup(running));
  const create = button('big', 'create', 'create', 'createDesc', () => { location.href = '/create.html'; });
  const settings = button('plain', 'settings', 'settings', 'settings', () => void openSettings());
  const ready = h('dl', { class: 'ready', 'aria-label': t('homeReady') });
  const last = h('section', { class: 'last' }), recent = h('section', { class: 'recent' });
  last.hidden = true;
  root.replaceChildren(h('div', { class: 'home' },
    h('header', { class: 'top' }, h('div', { class: 'mark' }, h('span', { class: 'seal', 'aria-hidden': 'true' }, 'CD'), t('title')),
      h('nav', {}, button('plain', 'intro', 'intro', 'introDesc', () => { location.href = '/intro/index.html'; }), // vite dev only serves it by file name
        settings)),
    h('div', { class: 'start' }, h('div', {}, h('h1', {}, t('homeAsk')), h('p', { class: 'lede' }, t('homeLede')), h('div', { class: 'acts' }, live, create)), ready),
    last, recent));

  const check = (label: Key, value: string, ok: boolean) => [h('dt', {}, t(label)), h('dd', { class: ok ? 'ok' : 'no' }, value)];
  api<{ id: string }[]>('/api/drafts')
    .then(drafts => { if (drafts.length) create.append(h('small', {}, t('draftsN', { n: drafts.length }))); })
    .catch(() => { /* an older server: no count */ });
  let runs: RunRow[], s: Settings;
  try {
    const all = await Promise.all([api<LiveRun[]>('/api/live'), api<{ runs: RunRow[] }>('/api/runs'), api<Settings>('/api/settings')]);
    [running, { runs }, s] = all;
  } catch {
    ready.append(...check('homeServer', t('homeServerOff'), false));
    recent.append(h('p', { class: 'none' }, t('homeServerHelp')));
    live.disabled = create.disabled = settings.disabled = true; // each asks the server first
    return;
  }
  if (s.paid) live.append(paidTag());
  const cap = s.provider === 'claude' ? s.claude_max_total_tokens : s.max_total_tokens;
  ready.append(...check('homeServer', t('homeServerOn'), true),
    ...(s.provider === 'openai' ? check('homeAi', s.openai_key ? s.model_decide : `OpenAI, ${t('homeKeyNo')}`, s.openai_key)
      : s.provider === 'claude' ? check('homeAi', s.claude_login === false ? `Claude, ${t('homeLoginNo')}` : s.claude_model_decide, s.claude_login !== false)
        : check('homeAi', 'Demo', true)),
    ...(s.provider === 'demo' ? [] : check('homeCap', cap === null ? t('unlimited')
      : getLang() === 'ko' ? `${Math.round(cap / 1e4).toLocaleString()}만` : `${(cap / 1e6).toFixed(1)}M`, cap !== null)));

  if (!runs.length) {
    recent.append(h('p', { class: 'none' }, t('homeNoRuns')));
    return;
  }
  const shown = runs.slice(0, RECENT);
  const sums = new Map(shown.map(r => [r.run, api<Summary>(`/api/runs/${runPath(r.run)}/summary`).catch(() => null)]));
  const all = h('button', { type: 'button', class: 'plain' }, t('homeAll', { n: runs.length }));
  all.onclick = () => void openReplayPicker();
  recent.append(h('div', { class: 'recent-head' }, h('h2', {}, t('homeRuns')), all),
    h('table', {}, h('thead', {}, h('tr', {}, ...(['colRun', 'colState', 'colDone', 'colWait', 'colDate'] as const).map(k =>
      h('th', { scope: 'col', class: `c-${k}`, title: k === 'colWait' ? t('colWaitHint') : '' }, t(k))))),
    h('tbody', {}, ...shown.map(r => recentRow(r, sums.get(r.run)!)))));
  void lastRun(last, runs.find(r => r.live) ?? runs[0], sums);
}

/** One recent run: its name opens it; done and waiting fill in when its summary arrives. */
function recentRow(r: RunRow, sum: Promise<Summary | null>): HTMLElement {
  const [label, cls] = stateLabel(r);
  const bar = (kind: string) => {
    const fill = h('i'), text = h('span', {}, '…');
    return { el: h('td', { class: `c-${kind}` }, h('span', { class: 'gauge' }, fill), text), set: (pct: number, words: string) => { fill.style.width = `${pct}%`; text.textContent = words; } };
  };
  const done = bar('colDone'), wait = bar('colWait');
  void sum.then(s => {
    done.set(s?.tasks.completion_pct ?? 0, s ? `${s.tasks.done}/${s.tasks.total}` : '–');
    wait.set(s?.idle.pct_of_work.waiting_approval ?? 0, s ? `${s.idle.pct_of_work.waiting_approval.toFixed(0)}%` : '–');
  });
  const name = h('button', { type: 'button', class: 'run-name' }, runName(r.run), h('small', {}, runParts(r.run).experiment));
  const row = h('tr', { title: r.run }, h('td', { class: 'c-colRun' }, name), h('td', { class: 'c-colState' }, h('span', { class: `st ${cls}` }, label)),
    done.el, wait.el, h('td', { class: 'c-colDate' }, shortDate(r)));
  row.onclick = () => goTo(r); // the name is the button; the row is its larger target
  return row;
}

/** The run on top: its day as a ruler, and in two sentences how it went. */
async function lastRun(box: HTMLElement, r: RunRow, sums: Map<string, Promise<Summary | null>>) {
  const ruler = h('div', { class: 'ruler' }), story = h('p', { class: 'story' }, t('loading'));
  const strip = h('div', { class: 'strip' }, rulerKey(), ruler);
  const open = h('button', { type: 'button', class: 'on-mat' }, t(r.live ? 'homeWatch' : 'homeOpen'));
  open.onclick = () => goTo(r);
  const summary = h('a', { class: 'on-mat-link', href: `/summary.html?run=${encodeURIComponent(r.run)}${r.live ? `&live=${encodeURIComponent(r.live.id)}` : ''}` }, t('homeSummary'));
  box.replaceChildren(h('div', { class: 'last-head' }, h('div', {}, h('span', { class: 'last-kind' }, t(r.live ? 'homeNow' : 'homeLast')),
    h('h2', { title: r.run }, runName(r.run))), h('div', { class: 'last-acts' }, summary, open)), story, strip);
  box.hidden = false; // at full height from the start, so the list below does not jump
  const nothing = () => { story.textContent = t('smEmpty'); strip.hidden = true; };
  const world = new World(), journal = new Replay(world, () => {});
  try {
    const response = await fetch(`/runs/${runPath(r.run)}/frames.jsonl`);
    if (!response.ok) throw new Error(String(response.status));
    const lines = (await response.text()).split('\n');
    if (r.live) lines.pop(); // the line being written
    const messages = lines.filter(Boolean).map(line => JSON.parse(line) as ServerMessage);
    if (messages[0]?.type === 'hello' && !messages[0].relations) {
      const panels = await fetch(`/runs/${runPath(r.run)}/inspect.jsonl`);
      if (panels.ok) messages[0].relations = startingRelations(await panels.text());
    }
    messages.filter((m, i) => m.type !== 'hello' || i === 0) // a resumed run says hello again
      .forEach(m => journal.record(m));
  } catch {
    return nothing();
  }
  const { ledger } = journal, s = await (sums.get(r.run) ?? api<Summary>(`/api/runs/${runPath(r.run)}/summary`).catch(() => null));
  if (journal.last < 1) return nothing();
  const wait = ledger.longest;
  story.textContent = [s && t('homeDone', { done: s.tasks.done, total: s.tasks.total }),
    !ledger.any ? null : wait ? t('homeLongest', { task: ledger.titles.get(wait.task) ?? wait.task, d: duration(wait.ticks) }) : t('homeNoWait')].filter(Boolean).join(' ');
  drawRuler(ruler, ledger, world.span, r.live ? Math.max(journal.last, world.span * r.days - 1) : journal.last);
}

// ---- settings ----
export async function openSettings() {
  const ready = loading(t('settings'));
  const s = await api<Settings>('/api/settings').finally(ready);
  const rerender = () => { translate(); void home(); };
  const lang = segmented<Lang>([['ko', 'uiLang'], ['en', 'uiLang']], getLang(), v => { setLang(v); rerender(); });
  lang.querySelectorAll('button')[0].textContent = '한국어';
  lang.querySelectorAll('button')[1].textContent = 'English';
  const theme = segmented<Theme>([['light', 'light'], ['dark', 'dark'], ['system', 'system']], getTheme(), setTheme);

  let provider = s.provider;
  const prov = (id: string, name: string, desc: Key, enabled: boolean) => {
    const b = h('button', { type: 'button', class: `prov${id === provider ? ' on' : ''}` },
      enabled ? null : h('span', { class: 'soon' }, t('soon')), h('b', {}, name), h('small', {}, t(desc)));
    if (!enabled) b.disabled = true;
    b.onclick = () => {
      provider = id as Settings['provider'];
      providers.querySelectorAll('.prov').forEach(x => x.classList.toggle('on', x === b));
      openaiFields.hidden = provider !== 'openai';
      demoFields.hidden = provider !== 'demo';
      claudeFields.hidden = provider !== 'claude';
    };
    return b;
  };
  const providers = h('div', { class: 'providers' }, prov('openai', 'OpenAI', 'realApi', true),
    prov('claude', 'Claude', 'claudeDesc', true), prov('demo', 'Demo', 'demoDesc', true), prov('anthropic', 'Anthropic', 'soon', false),
    prov('google', 'Google', 'soon', false), prov('local', t('local'), 'localDesc', false));
  const model = (key: Key, value: string) => {
    const input = h('input', { value }) as HTMLInputElement;
    return { input, el: field(key, input) };
  };
  const decide = model('modelDecide', s.model_decide), speak = model('modelSpeak', s.model_speak);
  const embed = model('modelEmbed', s.model_embed);
  const cap = capInput(s.max_total_tokens);
  const key = h('div', { class: 'keyrow' }, h('input', { type: 'password', value: s.openai_key ? 'sk-••••••••••••' : '', readonly: '' }),
    s.openai_key ? h('span', { class: 'status-ok' }, h('span', { class: 'dot' }), t('keyFromEnv'))
      : h('span', { class: 'status-bad' }, t('noKey')));
  const price = h('input', { inputmode: 'decimal', value: String(getPrice() ?? '') });
  const openaiFields = h('div', {}, field('apiKey', key),
    h('div', { class: 'two' }, decide.el, speak.el), embed.el,
    field('defaultCap', cap.el),
    field('price', price), h('div', { class: 'hint' }, t('priceHint')),
    h('div', { class: 'hint warn' }, t('costNote')));
  const demoFields = h('div', {}, h('div', { class: 'hint' }, t('demoNote')));
  const claude = claudeSection(s);
  const claudeFields = claude.el;
  openaiFields.hidden = provider !== 'openai';
  demoFields.hidden = provider !== 'demo';
  claudeFields.hidden = provider !== 'claude';
  const saveError = h('div', { class: 'hint warn' });
  saveError.hidden = true;

  const cancel = h('button', { type: 'button' }, t('cancel'));
  const saveLabel = h('span', { class: 'swap' }, t('save'));
  const save = h('button', { type: 'button', class: 'primary-btn' }, saveLabel);
  const d = dialog(t('settings'), [
    h('div', { class: 'sec' }, h('div', { class: 'label' }, t('screen')),
      h('div', { class: 'row' }, h('span', {}, t('uiLang')), lang),
      h('div', { class: 'row' }, h('span', {}, t('theme')), theme)),
    h('div', { class: 'sec' }, h('div', { class: 'label' }, t('provider')), providers, openaiFields, claudeFields,
      demoFields, saveError),
  ], [cancel, save]);
  cancel.onclick = () => d.close();
  save.onclick = async () => {
    save.disabled = true;
    try {
      await api('/api/settings', { method: 'PUT', body: {
        provider, model_decide: decide.input.value.trim(), model_speak: speak.input.value.trim(),
        model_embed: embed.input.value.trim(), max_total_tokens: cap.value(), ...claude.values(),
      } });
    } catch (error) { // e.g. the Claude packages are not installed: the server names the command
      saveError.textContent = String(error instanceof Error ? error.message : error);
      saveError.hidden = false;
      save.disabled = false;
      shake(saveError);
      return;
    }
    setPrice(Number(price.value.replace(',', '.')) || null);
    save.prepend(successCheck());
    swapText(saveLabel, t('savedTag'));
    setTimeout(() => { d.close(); void home(); }, 700); // long enough to read the answer
  };
}

/** The Claude (subscription) fields: login, models, embeddings, cap. */
function claudeSection(s: Settings) {
  const model = (key: Key, value: string) => {
    const input = h('input', { value }) as HTMLInputElement;
    return { input, el: field(key, input) };
  };
  const decide = model('modelDecide', s.claude_model_decide), speak = model('modelSpeak', s.claude_model_speak);
  const cap = capInput(s.claude_max_total_tokens);
  let embed = s.claude_embed;
  const embedWarn = h('div', { class: 'hint warn' }, t('embedNeedsPackage'));
  embedWarn.hidden = !(embed === 'local' && !s.local_embed);
  const embedChoice = segmented<'local' | 'openai'>([['local', 'embedLocal'], ['openai', 'embedOpenai']], embed, v => {
    embed = v;
    embedWarn.hidden = !(v === 'local' && !s.local_embed);
  });
  const login = h('span', {}, s.claude_login ? t('claudeLoginOk') : t('claudeLoginUnknown'));
  login.className = s.claude_login ? 'status-ok' : 'muted';
  const check = h('button', { type: 'button' }, t('claudeLoginCheck'));
  check.hidden = s.claude_login === true;
  check.onclick = async () => {
    check.disabled = true;
    try {
      const got = await api<{ ok: boolean; error: string | null }>('/api/settings/claude-check', { method: 'POST', body: {} });
      login.textContent = got.ok ? t('claudeLoginOk') : (got.error ?? '');
      login.className = got.ok ? 'status-ok' : 'status-bad';
      if (got.ok) login.prepend(successCheck()); else shake(login);
    } catch (error) {
      login.textContent = String(error instanceof Error ? error.message : error);
      login.className = 'status-bad';
      shake(login);
    } finally {
      check.disabled = false;
    }
  };
  const el = s.claude_sdk
    ? h('div', {},
      field('claudeLogin', h('div', { class: 'keyrow' }, login, check)),
      h('div', { class: 'two' }, decide.el, speak.el),
      h('div', { class: 'row' }, h('span', {}, t('embedChoice')), embedChoice), embedWarn,
      field('capForLimits', cap.el),
      h('div', { class: 'hint' }, t('claudeLimitNote')), h('div', { class: 'hint' }, t('claudeScope')))
    : h('div', {}, h('div', { class: 'hint warn' }, t('claudeNeedsSdk')), h('div', { class: 'hint' }, t('claudeScope')));
  const values = () => s.claude_sdk ? {
    claude_model_decide: decide.input.value.trim(), claude_model_speak: speak.input.value.trim(),
    claude_embed: embed, claude_max_total_tokens: cap.value(),
  } : {};
  return { el, values };
}

// ---- paid confirmation ----
/** A paid run starts only after this says yes; Demo and keyless Claude runs need no confirmation.
 *  `embedOnly`: a Claude run whose only paid calls are its OpenAI embeddings. */
export function confirmPaid(paid: boolean, estimate: string, cap: number | null, embedOnly = false): Promise<boolean> {
  if (!paid) return Promise.resolve(true);
  return new Promise(resolve => {
    const no = h('button', { type: 'button' }, t('cancel'));
    const go = h('button', { type: 'button', class: 'primary-btn' }, t('confirmGo'), paidTag());
    const d = dialog(t('confirmTitle'), [
      h('p', {}, t('confirmBody', { estimate, cap: cap === null ? t('unlimited') : cap.toLocaleString() + money(cap) })),
      embedOnly ? h('p', { class: 'hint' }, t('embedOnlyCost')) : null,
      cap === null ? h('p', { class: 'hint warn' }, t('confirmUnlimited')) : null,
    ], [no, go]);
    let answer = false;
    no.onclick = () => d.close();
    go.onclick = () => { answer = true; d.close(); };
    d.addEventListener('close', () => resolve(answer));
  });
}

// ---- replay ----
const stateLabel = (row: RunRow): [string, string] =>
  row.live ? [t('running'), 'run'] : row.status === 'completed' ? [t('done'), 'ok']
    : row.status === 'paused' ? [t('paused'), 'pause'] : row.status === 'failed' ? [t('failed'), 'bad'] : [row.status, 'pause'];

export async function openReplayPicker() {
  const ready = loading(t('replay'));
  const { runs } = await api<{ runs: RunRow[] }>('/api/runs').finally(ready);
  const liked = getLiked();
  const sizes = new Map<string, number>(); // runs per experiment
  for (const r of runs) sizes.set(runParts(r.run).experiment, (sizes.get(runParts(r.run).experiment) ?? 0) + 1);
  const sums = new Map<string, Summary | null>(); // null: the server could not summarise it
  let picked: RunRow | null = null, query = '', scenario = '', onlyLiked = false;
  let sort: SortKey = 'colDate', up = false, marked: RunRow[] = [];
  const search = searchBox(t('searchRuns'), v => { query = v; draw(); });
  const chips = h('div', { class: 'chips' });
  const scenarios = [...new Set(runs.map(r => r.scenario).filter((s): s is string => !!s))];
  for (const s of ['', ...scenarios]) {
    const b = h('button', { type: 'button', class: s === scenario ? 'on' : '' }, s || t('all'));
    b.onclick = () => { scenario = s; chips.querySelectorAll('button').forEach(x => x !== favourites && x.classList.toggle('on', x === b)); draw(); };
    chips.append(b);
  }
  const favourites = h('button', { type: 'button', 'aria-pressed': 'false' }, `♥ ${t('favourites')}`);
  favourites.onclick = () => { // narrows whichever scenario is picked
    onlyLiked = !onlyLiked;
    favourites.classList.toggle('on', onlyLiked);
    favourites.setAttribute('aria-pressed', String(onlyLiked));
    draw();
  };
  const body = h('tbody');
  const note = h('span', { class: 'note' }, t('pickHint'));
  const compare = h('button', { type: 'button', title: t('comparePick') });
  const resume = h('button', { type: 'button' }, t('resumeRun'));
  const summary = h('button', { type: 'button', title: t('summaryDesc') }, t('summary'));
  const open = h('button', { type: 'button', class: 'primary-btn' }, t('openReplay'));
  const likeButton = (r: RunRow) => {
    const b = h('button', { type: 'button', class: 'like' });
    b.innerHTML = UI_ICONS.heart;
    const paint = () => {
      b.setAttribute('aria-pressed', String(liked.has(r.run)));
      b.title = t(liked.has(r.run) ? 'unfavourite' : 'favourite');
      b.setAttribute('aria-label', b.title);
    };
    b.onclick = e => {
      e.stopPropagation(); // the row itself picks the run
      if (!liked.delete(r.run)) { liked.add(r.run); burst(b); }
      setLiked(liked);
      paint();
      if (onlyLiked) draw();
    };
    b.ondblclick = e => e.stopPropagation();
    paint();
    return b;
  };

  // One row per run, built once: sorting moves it, picking marks it, its summary fills it in.
  const rows = new Map(runs.map(r => {
    const [label, cls] = stateLabel(r);
    const box = h('input', { type: 'checkbox', title: t('compareAdd'), 'aria-label': `${t('compareAdd')}: ${runName(r.run)}` });
    box.onclick = e => e.stopPropagation();
    box.ondblclick = e => e.stopPropagation();
    box.onchange = () => { // two at most: a third takes the place of the first
      marked = box.checked ? [...marked, r].slice(-2) : marked.filter(x => x !== r);
      for (const [run, row] of rows) row.box.checked = marked.some(x => x.run === run);
      foot();
    };
    const from = h('small', {}, runParts(r.run).experiment);
    const done = h('td', { class: 'num' }, '…'), wait = h('td', { class: 'num hide-narrow' }, '…');
    const { scenario: name, replicate } = runParts(r.run);
    const tr = h('tr', { tabindex: '0', title: r.run }, h('td', { class: 'like-cell' }, box), h('td', { class: 'like-cell' }, likeButton(r)),
      h('td', {}, h('b', {}, ...breakable(r.scenario ?? name), replicate === null ? null : h('span', { class: 'rep' }, t('replicateN', { n: replicate }))), from, h('small', { class: 'when' }, shortDate(r))),
      h('td', {}, h('span', { class: `st ${cls}` }, label)), done, wait,
      h('td', { class: 'num hide-mid', title: `${r.ticks + 1} ticks` }, t('lengthDays', { days: r.days.toFixed(1).replace(/\.0$/, '') })),
      h('td', { class: 'hide-mid' }, r.model ?? '-'),
      h('td', { class: 'num hide-narrow' }, `${(r.tokens / 1e6).toFixed(2)}M`),
      h('td', { class: 'num hide-narrow' }, shortDate(r)));
    tr.onclick = () => pick(r);
    tr.ondblclick = () => goTo(r);
    tr.onkeydown = e => {
      if (e.target !== tr || (e.key !== 'Enter' && e.key !== ' ')) return;
      e.preventDefault();
      if (e.key === 'Enter' && picked === r) goTo(r); else pick(r);
    };
    return [r.run, { tr, box, from, done, wait }] as const;
  }));

  const value: Record<SortKey, (r: RunRow) => number | string> = {
    colRun: r => `${r.scenario ?? ''} ${runParts(r.run).replicate ?? 0} ${r.run}`, colState: r => stateLabel(r)[0],
    colDone: r => sums.get(r.run)?.tasks.completion_pct ?? -1, colWait: r => sums.get(r.run)?.idle.pct_of_work.waiting_approval ?? -1,
    colLength: r => r.days, colModel: r => r.model ?? '', colTokens: r => r.tokens, colDate: r => r.modified,
  };
  const heads = SORTS.map(([key, cls]) => {
    const b = h('button', { type: 'button', title: key === 'colWait' ? t('colWaitHint') : t('sortBy', { col: t(key) }) }, t(key));
    b.onclick = () => {
      up = sort === key ? !up : key === 'colRun' || key === 'colState' || key === 'colModel'; // words from A, numbers from the top
      sort = key;
      draw();
    };
    return h('th', { class: cls }, b);
  });

  const draw = () => {
    const q = query.toLowerCase();
    const shown = runs.filter(r => (!onlyLiked || liked.has(r.run)) && (!scenario || r.scenario === scenario)
      && (!q || `${r.run} ${r.scenario ?? ''} ${runName(r.run)}`.toLowerCase().includes(q)));
    const of = value[sort];
    shown.sort((a, b) => {
      const [x, y] = [of(a), of(b)];
      return (up ? 1 : -1) * (typeof x === 'string' ? x.localeCompare(String(y), undefined, { numeric: true }) : x - Number(y));
    });
    heads.forEach((th, i) => th.setAttribute('aria-sort', SORTS[i][0] !== sort ? 'none' : up ? 'ascending' : 'descending'));
    // By date, runs sit under their experiment; by any other column they are ranked against each other.
    const out: HTMLElement[] = [];
    const header = (text: string, n = 0) => out.push(h('tr', { class: 'exp' }, h('th', { colspan: '10', scope: 'rowgroup' }, text, n ? h('small', {}, t('runsN', { n })) : null)));
    if (sort === 'colDate') {
      const groups = new Map<string, RunRow[]>();
      for (const r of shown) groups.set(runParts(r.run).experiment, [...(groups.get(runParts(r.run).experiment) ?? []), r]);
      let single = false;
      for (const [experiment, members] of groups) {
        const alone = sizes.get(experiment) === 1;
        if (!alone) header(experiment, members.length); else if (!single) header(t('singleRuns'));
        single = alone;
        for (const r of members) { rows.get(r.run)!.from.hidden = !alone; out.push(rows.get(r.run)!.tr); }
      }
    } else {
      for (const r of shown) { rows.get(r.run)!.from.hidden = false; out.push(rows.get(r.run)!.tr); }
    }
    body.replaceChildren(...out);
  };
  const foot = () => {
    note.textContent = picked ? t('picked', { run: runName(picked.run) }) : t('pickHint');
    note.title = picked?.run ?? '';
    open.disabled = summary.disabled = !picked;
    compare.disabled = marked.length < 2;
    compare.textContent = `${t('compare')} ${marked.length}/2`;
    resume.hidden = !(picked && !picked.live && picked.status === 'paused' && picked.resumable);
  };
  const pick = (r: RunRow) => {
    if (picked) rows.get(picked.run)!.tr.classList.remove('sel');
    picked = r;
    rows.get(r.run)!.tr.classList.add('sel');
    foot();
  };
  open.onclick = () => picked && goTo(picked);
  compare.onclick = () => openCompare(marked, sums);
  summary.onclick = () => {
    if (picked) location.href = `/summary.html?run=${encodeURIComponent(picked.run)}${picked.live ? `&live=${encodeURIComponent(picked.live.id)}` : ''}`;
  };
  resume.onclick = () => picked && openResume(picked);
  const table = h('table', {}, h('thead', {}, h('tr', {}, h('th', { 'aria-label': t('compare') }), h('th', { 'aria-label': t('favourites') }), ...heads)), body);
  const back = h('button', { type: 'button' }, t('back'));
  const d = dialog(t('pickRun'), [h('div', { class: 'tools' }, search, chips), h('div', { class: 'list' }, table)],
    [note, h('span', { class: 'spacer' }), compare, back, resume, summary, open], true);
  d.classList.add('runs');
  d.querySelector('.d-foot')!.classList.add('split');
  back.onclick = () => d.close();
  chips.append(favourites);
  draw();
  foot();

  // Four at a time, newest first, until the list is closed.
  const queue = [...runs];
  await Promise.all([0, 1, 2, 3].map(async () => {
    for (let r = queue.shift(); r && d.open; r = queue.shift()) {
      const s = await api<Summary>(`/api/runs/${runPath(r.run)}/summary`).catch(() => null);
      sums.set(r.run, s);
      const row = rows.get(r.run)!;
      row.done.textContent = s ? `${s.tasks.done}/${s.tasks.total}` : '–';
      row.wait.textContent = s ? `${s.idle.pct_of_work.waiting_approval.toFixed(0)}%` : '–';
    }
  }));
  if (d.open && ['colDone', 'colWait'].includes(sort)) draw(); // sorted before every number was in
}

type SortKey = 'colRun' | 'colState' | 'colDone' | 'colWait' | 'colLength' | 'colModel' | 'colTokens' | 'colDate';
const SORTS: [SortKey, string][] = [['colRun', ''], ['colState', ''], ['colDone', 'num'], ['colWait', 'num hide-narrow'],
  ['colLength', 'num hide-mid'], ['colModel', 'hide-mid'], ['colTokens', 'num hide-narrow'], ['colDate', 'num hide-narrow']];
/** A run's name may wrap after an underscore, not inside a word. */
const breakable = (name: string) => name.split(/(?<=_)/).flatMap(part => [part, h('wbr')]);
const shortDate = (r: RunRow) => new Date(r.modified / 1e6).toLocaleString(getLang(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });

/** Two runs side by side, with how far the second is from the first. */
async function openCompare(pair: RunRow[], known: Map<string, Summary | null>) {
  const ready = loading(t('compareTitle'));
  const [a, b] = await Promise.all(pair.map(async r => known.get(r.run)
    ?? api<Summary>(`/api/runs/${runPath(r.run)}/summary`).catch(() => null))).finally(ready);
  const line = (label: string, x: string, y: string, diff = '') =>
    h('tr', {}, h('th', { scope: 'row' }, label), h('td', { class: 'num' }, x), h('td', { class: 'num' }, y), h('td', { class: 'num diff' }, diff));
  const signed = (v: number, size: string) => (/[1-9]/.test(size) ? (v > 0 ? '+' : '−') : '') + size; // never "−0.00"
  /** One measure: how it reads, and its difference in the same unit. */
  const measure = (label: string, of: (s: Summary) => number | null, show: (v: number) => string, unit = show) => {
    const x = a && of(a), y = b && of(b);
    const gap = x === null || y === null ? null : y - x;
    return line(label, x === null ? '–' : show(x), y === null ? '–' : show(y),
      gap === null ? '' : signed(gap, unit(Math.abs(gap))));
  };
  const whole = (v: number) => String(v), pct = (v: number) => `${v.toFixed(1)}%`, points = (v: number) => `${v.toFixed(1)}%p`, two = (v: number) => v.toFixed(2);
  const millions = (r: RunRow) => `${(r.tokens / 1e6).toFixed(2)}M`;
  const gap = (pair[1].tokens - pair[0].tokens) / 1e6;
  const head = (r: RunRow) => h('th', { class: 'num', scope: 'col' }, h('b', {}, ...breakable(runName(r.run))), h('small', {}, ...breakable(runParts(r.run).experiment)),
    h('a', { href: `/summary.html?run=${encodeURIComponent(r.run)}` }, t('summary')));
  const close = h('button', { type: 'button' }, t('close'));
  const d = dialog(t('compareTitle'), [h('div', { class: 'list compare' }, h('table', {},
    h('thead', {}, h('tr', {}, h('td'), head(pair[0]), head(pair[1]), h('th', { class: 'num', scope: 'col' }, t('compareDiff')))),
    h('tbody', {},
      line(t('colState'), stateLabel(pair[0])[0], stateLabel(pair[1])[0]), line(t('colDate'), shortDate(pair[0]), shortDate(pair[1])),
      measure(t('colDone'), s => s.tasks.done, whole), measure(t('smCompletion'), s => s.tasks.completion_pct, pct, points),
      measure(t('smOnTime'), s => s.tasks.on_time, whole), measure(t('smLate'), s => s.tasks.late + s.tasks.overdue_open, whole),
      measure(t('smIdleTotal'), s => s.idle.idle_pct, pct, points), measure(t('colWait'), s => s.idle.pct_of_work.waiting_approval, pct, points),
      measure(`${t('smStress')} · ${t('smMean')}`, s => s.stress.mean, two), measure(`${t('smStress')} · ${t('smMax')}`, s => s.stress.max, two),
      measure(t('smNegativePairs'), s => s.relations.negative_pairs, whole), measure(t('smGrievances'), s => s.relations.grievances, whole),
      line(t('colTokens'), millions(pair[0]), millions(pair[1]), signed(gap, `${Math.abs(gap).toFixed(2)}M`)))))], [close], true);
  close.onclick = () => d.close();
}

async function openResume(row: RunRow) {
  const s = await api<Settings>('/api/settings');
  const hint = h('div', { class: 'hint' });
  const cap = capInput(row.backend === 'claude' ? s.claude_max_total_tokens : s.max_total_tokens, hint);
  const cancel = h('button', { type: 'button' }, t('cancel'));
  const goLabel = h('span', { class: 'swap' }, t('resumeRun'));
  const go = h('button', { type: 'button', class: 'primary-btn' }, goLabel, row.paid ? paidTag() : null);
  const d = dialog(t('resumeRun'), [h('p', { title: row.run }, runName(row.run)),
    field('cap', cap.el), hint,
    row.tape ? null : h('p', { class: 'hint warn' }, t('resumeOld'))],
  [h('span', { class: 'cost' }, !row.paid ? '' : t(row.backend === 'claude' ? 'embedOnlyCost' : 'paidRun')), cancel, go]);
  cancel.onclick = () => d.close();
  go.onclick = async () => {
    const limit = cap.value();
    if (!(await confirmPaid(row.paid, row.scenario ?? '', limit, row.backend === 'claude'))) return;
    go.disabled = true; // one resume at a time: the server also refuses a second one
    swapText(goLabel, t('starting'));
    try {
      const started = await api<{ id: string }>(`/api/runs/${row.run}/resume`, {
        method: 'POST', body: { max_total_tokens: limit, paid_confirmed: row.paid },
      });
      location.href = `/view.html?live=${started.id}`;
    } catch (error) {
      go.disabled = false;
      hint.className = 'hint warn';
      hint.textContent = String(error);
      swapText(goLabel, t('resumeRun'));
      shake(hint);
    }
  };
}

// ---- live ----
interface Scenario { name: string; research_question: string; extends: string | null; max_days: number; estimated_calls: number; tokens_per_day: number | null }

export async function openLiveSetup(running: LiveRun[] = [], preselect?: string) {
  const ready = loading(t('live'));
  const [catalog, s] = await Promise.all([api<Scenario[]>('/api/scenarios'), api<Settings>('/api/settings')])
    .finally(ready);
  let picked = catalog.find(sc => sc.name === preselect) ?? catalog[0], days = picked?.max_days ?? 1;
  const list = h('div', { class: 'scl' });
  const empty = h('div', { class: 'empty' }, t('noScenario'));
  empty.hidden = true;
  const daysOut = h('output', {}, t('dayN', { n: days }));
  const defaultHint = h('div', { class: 'hint' });
  const estimate = h('div', { class: 'cost', role: 'status' }); // beside the button it is the price of
  const capHint = h('div', { class: 'hint' });
  const cap = capInput(s.provider === 'claude' ? s.claude_max_total_tokens : s.max_total_tokens, capHint);
  const usage = () => {
    const calls = Math.round((picked.estimated_calls / Math.max(1, picked.max_days)) * days).toLocaleString();
    return picked.tokens_per_day
      ? t('estimate', { tokens: `${((picked.tokens_per_day * days) / 1e6).toFixed(1)}M`, calls })
      : t('estimateCalls', { calls });
  };
  const refresh = () => {
    const label = t('dayN', { n: days });
    if (daysOut.textContent !== label) popNumber(daysOut, label);
    defaultHint.textContent = t('scenarioDefault', { n: picked.max_days });
    estimate.className = 'cost';
    const tokens = picked.tokens_per_day && s.provider === 'openai' ? picked.tokens_per_day * days : null;
    estimate.textContent = `${usage()}${money(tokens)}${!s.paid ? '' : ` · ${t(s.provider === 'claude' ? 'embedOnlyCost' : 'paidRun')}`}`;
  };
  const cards = catalog.map(sc => {
    const b = h('button', { type: 'button', class: `sc${sc === picked ? ' on' : ''}` }, h('b', {}, sc.name),
      h('small', {}, sc.research_question), sc.extends ? h('em', {}, `← ${sc.extends}`) : null);
    b.onclick = () => {
      picked = sc;
      days = sc.max_days;
      list.querySelectorAll('.sc').forEach(x => x.classList.toggle('on', x === b));
      refresh();
    };
    return b;
  });
  list.append(...cards, empty);
  const search = searchBox(t('searchScenario'), value => {
    const q = value.trim().toLowerCase();
    let shown = 0;
    cards.forEach((c, i) => { c.hidden = !catalog[i].name.toLowerCase().includes(q); shown += Number(!c.hidden); });
    empty.hidden = shown > 0;
  });
  const minus = h('button', { type: 'button' }, '−'), plus = h('button', { type: 'button' }, '+');
  minus.onclick = () => { days = Math.max(1, days - 1); refresh(); };
  plus.onclick = () => { days = Math.min(10, days + 1); refresh(); };
  const toSettings = h('a', { href: '#' }, t('changeInSettings'));
  const providerName = s.provider === 'openai' ? `OpenAI · ${s.model_decide}`
    : s.provider === 'claude' ? `Claude · ${s.claude_model_decide}` : 'Demo';
  const back = h('button', { type: 'button' }, t('back'));
  const startLabel = h('span', { class: 'swap' }, t('startRun'));
  const start = h('button', { type: 'button', class: 'primary-btn' }, startLabel, s.paid ? paidTag() : null);
  const runningList = running.length ? h('div', { class: 'running' }, ...running.map(r =>
    h('a', { href: `/view.html?live=${r.id}` }, h('span', { class: 'dot' }), [r.scenario ?? r.id, liveClock(r)].filter(Boolean).join(' · ')))) : null;
  const d = dialog(t('live'), [runningList,
    h('div', { class: 'prov-line' }, h('span', {}, t('providerLine', { p: providerName }), s.paid ? paidTag() : null), toSettings), h('div', { class: 'grid' },
    h('div', {}, h('div', { class: 'label' }, t('scenario')), search, list),
    h('div', {}, h('div', { class: 'label' }, t('runSetup')),
      h('div', { class: 'row' }, h('span', {}, t('days')), h('div', { class: 'stepper' }, minus, daysOut, plus)), defaultHint,
      field('cap', cap.el), capHint))],
  [estimate, back, start], true);
  toSettings.onclick = e => { e.preventDefault(); d.close(); void openSettings(); };
  back.onclick = () => d.close();
  start.onclick = async () => {
    const limit = cap.value();
    if (!(await confirmPaid(s.paid, usage(), limit, s.provider === 'claude'))) return;
    start.disabled = true;
    swapText(startLabel, t('starting'));
    try {
      const started = await api<{ id: string }>('/api/live', { method: 'POST', body: {
        scenario: picked.name, days, max_total_tokens: limit, paid_confirmed: s.paid,
      } });
      location.href = `/view.html?live=${started.id}`;
    } catch (error) {
      start.disabled = false;
      estimate.textContent = String(error);
      estimate.className = 'cost bad';
      swapText(startLabel, t('startRun'));
      shake(estimate);
    }
  };
  refresh();
  list.querySelector('.sc.on')?.scrollIntoView({ block: 'nearest' });
}

void home().then(() => {  // `#settings`, `#replay`, `#live` open that dialog: links and screenshots
  // `#live=<scenario>` (the generator's "run it live" link) opens the live dialog on that scenario.
  // A hash, not `?live=`, which old viewer links still use for a running run's id.
  if (location.hash.startsWith('#live=')) {
    const scenario = decodeURIComponent(location.hash.slice('#live='.length));
    history.replaceState(null, '', location.pathname);
    void openLiveSetup([], scenario);
    return;
  }
  const open = { '#settings': openSettings, '#replay': openReplayPicker, '#live': () => openLiveSetup() }[location.hash];
  if (open) void open();
});
