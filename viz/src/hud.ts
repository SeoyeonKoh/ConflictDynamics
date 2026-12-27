import { closeToast, confetti, openToast, shake, skeleton, swapIcon, swapText } from './motion';
import { ApprovalTab, type Ledger } from './approvals';
import { attachThoughts, ConversationTab } from './conversations';
import { PlanTab } from './plans';
import { conflictText, happeningText } from './happenings';
import { InterviewPanel } from './interview';
import { place, t, type Key } from './i18n';
import { BUDGET_SPENT, engineStopped, type Link } from './connection';
import type { Control, Event, Status } from './messages';
import { TaskViews } from './tasks';
import { runName } from './runs';
import type { World } from './world';

const glyph = (d: string) => `<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor">${d}</svg>`;
const PAUSE_ICON = glyph('<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>');
const PLAY_ICON = glyph('<path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/>');

const $ = (id: string) => document.getElementById(id)!;

function el(tag: string, className = '', text = ''): HTMLElement {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function meter(value: number, min: number, max: number, className = ''): HTMLElement {
  const bar = el('span', `meter ${className}`);
  const fill = el('span');
  fill.style.width = `${((value - min) / (max - min)) * 100}%`;
  bar.append(fill);
  return bar;
}

const signed = (x: number) => `${x > 0 ? '+' : ''}${x.toFixed(2)}`;

function svg(tag: string, attrs: Record<string, string | number> = {}, text = ''): SVGElement {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  node.textContent = text;
  return node;
}

/** 1,234,567 → "1.23M", 240,000 → "240k": short enough for the bar, exact on hover. */
function tokens(n: number): string {
  if (n >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (n >= 1e4) return `${Math.round(n / 1e3)}k`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}k`;
  return String(n);
}

/** An event in words, people by name (`who`); task ids stay, they are what the board shows. */
function describe(e: Event, who: (id: string) => string): string {
  const p = e.payload;
  switch (e.kind) {
    case 'task': return t('dTask', { id: e.actors[0] ?? '', change: word(CHANGE_LABEL, p.change) });
    case 'rejected': return t('dRejected', { who: who(e.actors[0] ?? ''), reason: String(p.reason ?? '') });
    case 'outcome':
      return t('dOutcome', { a: who(String(p.a)), b: who(String(p.b)), v: signed(Number(p.relation_delta ?? 0)) }) + (p.grievance ? ` · ${p.grievance}` : '');
    case 'session':
      return t(p.start ? 'dOpened' : 'dClosed', { who: who(e.actors[0] ?? ''), kind: p.kind ? word(SESSION_LABEL, p.kind) : t('kSession') }) +
        (Array.isArray(p.participants) ? ` (${p.participants.map(x => who(String(x))).join(', ')})` : '');
    case 'shock': case 'intervention': return happeningText(e, who);
    default: return e.text;
  }
}

/** HTML panels over the Phaser canvas: controls, task board, inspect panel, event timeline. */
const LINK_LABEL: Record<Link, Key> = { connecting: 'lkConnecting', open: 'lkOpen', reconnecting: 'lkReconnecting', closed: 'ended', replay: 'lkReplay' };
const PHASE_LABEL: Record<string, Key> = { arrival: 'phArrival', morning: 'phMorning', lunch: 'phLunch', afternoon: 'phAfternoon', closing: 'phClosing', overtime: 'phOvertime' };
const CHANGE_LABEL: Record<string, Key> = {
  blocked: 'chBlocked', in_progress: 'chInProgress', summary: 'chSummary', ready: 'chReady', review: 'chReview', approved: 'chApproved',
  assigned: 'chAssigned', done: 'chDone', unblocked: 'chUnblocked', revision: 'chRevision', started: 'chStarted', overdue: 'chOverdue',
};
const SESSION_LABEL: Record<string, Key> = { talk: 'sesTalk', meeting: 'sesMeeting' };
/** An engine word shown in the UI language when it has a label; any other value as the engine wrote it. */
const word = (labels: Record<string, Key>, value: unknown) => (typeof value === 'string' && labels[value] ? t(labels[value]) : String(value ?? ''));
const KIND_LABEL: Record<string, Key> = { task: 'kTask', rejected: 'kRejected', says: 'kSays', '✉ says': 'kDm', outcome: 'kOutcome', session: 'kSession',
  conflict: 'mkConflict', intervention: 'mkIntervention', shock: 'mkShock' };
const STATE_LABEL: Record<string, Key> = { connecting: 'stConnecting', running: 'stRunning', paused: 'stPaused', replaying: 'stReplaying', completed: 'stCompleted', failed: 'stFailed' };

export class Hud {
  selected: string | null = null;
  private dirty = false;
  private inspected = -1;
  private tasks: TaskViews;
  private approvals: ApprovalTab;
  private conversations: ConversationTab;
  private interview: InterviewPanel;
  private plans: PlanTab;
  private toastTimer?: ReturnType<typeof setTimeout>;
  private budgetNoticed = false;
  private noticed = '';
  private lastState = '';
  /** The run under runs/ this viewer shows: a replay's path or a server run's; null for ?ws=. */
  runPath: string | null = null;
  /** The journal's ledger, for the conflicts in the event list. */
  ledger: Ledger | null = null;

  constructor(
    private world: World,
    private send: (control: Control) => void,
    private choose: (agent: string | null) => void,
  ) {
    this.tasks = new TaskViews(world, () => this.changed());
    this.approvals = new ApprovalTab(world, task => this.tasks.record(task), id => this.showTask(id));
    this.conversations = new ConversationTab(world, $('conversations'));
    this.plans = new PlanTab(world, $('plans'), agent => choose(agent));
    this.interview = new InterviewPanel(() => this.runPath, agent => this.describe(agent), () => this.changed());
    $('inspect-interview').onclick = () => {
      if (this.selected && this.runPath && this.world.frame) void this.interview.start(this.selected, this.world.frame.tick);
    };
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && this.tasks.graphOpen) {
        this.tasks.graphOpen = false;
        this.changed();
      }
    });
    $('pause').onclick = () => send({ type: 'control', cmd: this.world.status?.state === 'paused' ? 'resume' : 'pause' });
    $('step').onclick = () => send({ type: 'control', cmd: 'step' });
    const speed = $('speed') as HTMLSelectElement;
    speed.onchange = () => send({ type: 'control', cmd: 'speed', value: Number(speed.value) });
    $('inspect-close').onclick = () => choose(null);
    for (const tab of document.querySelectorAll<HTMLButtonElement>('.tabs button')) {
      tab.onclick = () => {
        for (const other of document.querySelectorAll<HTMLButtonElement>('.tabs button')) {
          other.classList.toggle('on', other === tab);
          other.setAttribute('aria-selected', String(other === tab));
          $(other.dataset.tab!).hidden = other !== tab;
        }
        this.changed();
      };
    }
  }

  openGraph() {
    this.tasks.graphOpen = true;
    this.changed();
  }

  openTab(name: string) {
    document.querySelector<HTMLButtonElement>(`.tabs button[data-tab="${name}"]`)?.click();
  }

  showTask(id: string) {
    this.tasks.show(id);
    this.openTab('tasks');
  }

  link(link: Link) {
    $('link').textContent = link === 'closed' ? t('ended') : t(LINK_LABEL[link]);
    $('link').dataset.link = link;
  }

  /** A short notice under the bar; it closes itself, or on its ×. */
  toast(text: string) {
    const box = $('toast');
    box.querySelector('span')!.textContent = text;
    box.hidden = false;
    openToast(box);
    clearTimeout(this.toastTimer);
    const close = () => closeToast(box, () => { box.hidden = true; });
    this.toastTimer = setTimeout(close, 10000);
    box.querySelector('button')!.onclick = close;
  }

  select(agent: string | null) {
    this.selected = agent;
    this.inspected = -1;
    this.plans.follow(agent);
    this.changed();
  }

  /** Coalesces a burst of messages (history replay) into one repaint. */
  changed() {
    if (this.dirty) return;
    this.dirty = true;
    requestAnimationFrame(() => {
      this.dirty = false;
      this.render();
    });
  }

  private render() {
    const { hello, frame, status } = this.world;
    $('run').textContent = this.runPath ? runName(this.runPath) : hello ? hello.run_id : '—';
    $('run').title = this.runPath ?? '';
    $('clock').title = frame ? `tick ${frame.tick}` : '';
    $('clock').textContent = frame && hello
      ? t('clockLine', { when: this.world.when(frame.tick), phase: PHASE_LABEL[frame.phase] ? t(PHASE_LABEL[frame.phase]) : frame.phase })
      : t('waiting');
    // A run the engine stopped (token cap, subscription limit) is over for now: it can be
    // resumed from the replay list. The reason is shown once; so is a running notice (a
    // subscription-limit warning, the embedding model download).
    const spent = !!status && engineStopped(status);
    if (spent && !this.budgetNoticed) this.toast(BUDGET_SPENT.test(status!.message) ? t('budgetSpent') : status!.message);
    this.budgetNoticed = spent;
    if (status?.state === 'running' && status.message && status.message !== this.noticed) this.toast(status.message);
    this.noticed = status?.state === 'running' ? status.message : this.noticed;
    swapText($('state').firstElementChild as HTMLElement, spent ? t('ended') : t(STATE_LABEL[status?.state ?? 'connecting'] ?? 'stConnecting'));
    // Only a run seen finishing: opening one that is already over stays quiet.
    if (!spent && status?.state === 'completed' && this.lastState === 'running') confetti($('state'));
    this.lastState = status?.state ?? '';
    // Resuming a run replays its record first: show how far, until the run goes live again.
    const replaying = status?.state === 'replaying';
    $('replaying').hidden = !replaying;
    if (replaying) $('replaying').firstElementChild!.textContent = t('replaying', { now: this.world.when(frame?.tick ?? 0), cut: /^\d+$/.test(status!.message) ? this.world.when(Number(status!.message)) : status!.message });
    $('state').dataset.state = spent ? 'completed' : status?.state ?? '';
    const paused = status?.state === 'paused';
    if ($('pause').dataset.paused !== String(paused)) {
      $('pause').dataset.paused = String(paused);
      swapIcon($('pause').firstElementChild as HTMLElement, paused ? 'play' : 'pause', paused ? PLAY_ICON : PAUSE_ICON);
      $('pause').title = paused ? t('resume') : t('pause');
      $('pause').setAttribute('aria-label', $('pause').title);
    }
    this.renderTokens(status);
    const error = this.world.error ?? '';
    if ($('error').textContent !== error) {
      $('error').textContent = error;
      if (error) shake($('error'));
    }
    if (!$('approvals').hidden) this.approvals.render($('approvals'));
    if (!$('tasks').hidden) this.tasks.renderBoard($('tasks'));
    this.tasks.renderGraph($('graph'));
    this.renderRelations();
    this.renderInspect();
    this.renderTimeline();
    if (!$('plans').hidden) this.plans.render();
    if (!$('conversations').hidden) {
      attachThoughts(this.world.lines, this.world.engineEvents);
      this.conversations.render();
    }
  }

  /** Tokens spent so far, against the run's cap when it has one: hidden until a paid backend
   * has spent something (demo runs and replays carry no usage). */
  private renderTokens(status: Status | null) {
    const box = $('tokens');
    const usage = (status?.llm_usage ?? {}) as Record<string, { total_tokens?: number; prompt_tokens?: number; cached_tokens?: number }>;
    const spent = (kind: string) => Number(usage[kind]?.total_tokens ?? 0);
    const used = Object.keys(usage).reduce((sum, kind) => sum + spent(kind), 0);
    box.hidden = !(used > 0);
    if (box.hidden) return;
    const cap = Number(status?.max_total_tokens ?? 0);
    const share = cap > 0 ? used / cap : 0;
    box.textContent = cap > 0 ? t('tokCap', { used: tokens(used), cap: tokens(cap) }) : t('tokUsed', { used: tokens(used) });
    box.dataset.level = share >= 0.95 ? 'bad' : share >= 0.8 ? 'warn' : '';
    const input = ['decide', 'speak'].reduce((sum, k) => sum + Number(usage[k]?.prompt_tokens ?? 0), 0);
    const cached = ['decide', 'speak'].reduce((sum, k) => sum + Number(usage[k]?.cached_tokens ?? 0), 0);
    box.title = [
      t('tokTitle', { decide: tokens(spent('decide')), speak: tokens(spent('speak')), embed: tokens(spent('embed')) }),
      input > 0 ? t('tokCached', { pct: Math.round((100 * cached) / input) }) : '',
      cap > 0 ? t('tokOfCap', { pct: (100 * share).toFixed(1), cap: tokens(cap) }) : t('tokNoCap'),
    ].filter(Boolean).join('\n');
  }

  /** Directed relations rebuilt from outcome events (they reproduce the engine's values exactly:
   * each `relation_delta` is added and clamped to [-1, 1]), so any tick, live or replayed, works. */
  private renderRelations() {
    const box = $('relations');
    if (box.hidden) return;
    const agents = this.world.hello?.agents ?? [];
    // Grouped by department around the circle, so a team's ties read as one arc.
    const departments = [...new Set(agents.map(a => a.dept ?? ''))];
    const names = [...agents].sort((x, y) => departments.indexOf(x.dept ?? '') - departments.indexOf(y.dept ?? '')).map(a => a.id);
    const dept = new Map(agents.map(a => [a.id, a.dept ?? '']));
    const relation = new Map<string, number>();
    for (const e of this.world.events) {
      if (e.kind !== 'outcome') continue;
      const key = `${e.payload.a}\t${e.payload.b}`;
      const value = (relation.get(key) ?? 0) + Number(e.payload.relation_delta ?? 0);
      relation.set(key, Math.max(-1, Math.min(1, value)));
    }
    const few = names.length <= 8;
    const [w, h, r] = [320, 320, 112];
    // Circles never touch: each gets at most 40% of its share of the circumference.
    const node = Math.min(17, (0.4 * 2 * Math.PI * r) / Math.max(names.length, 1));
    const angleOf = (i: number) => -Math.PI / 2 + (2 * Math.PI * i) / names.length;
    const point = (angle: number, radius: number) => ({ x: w / 2 + radius * Math.cos(angle), y: h / 2 + radius * Math.sin(angle) });
    const at = new Map(names.map((name, i) => [name, point(angleOf(i), r)]));
    const root = svg('svg', { viewBox: `0 0 ${w} ${h}` });
    const defs = svg('defs');
    // Theme tokens, not hex: the dark theme's lighter --good/--bad reach the arrows too.
    for (const [id, colour] of [['pos', 'var(--good)'], ['neg', 'var(--bad)']]) {
      const marker = svg('marker', { id, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 5, markerHeight: 5, orient: 'auto' });
      marker.append(svg('path', { d: 'M0,0 L10,5 L0,10 z', style: `fill: ${colour}` }));
      defs.append(marker);
    }
    root.append(defs);
    // Latin names abbreviate to initials (SE, GTM); others (한글 부서명) keep their first two letters.
    const initials = (d: string) => (/^[\x00-\x7f]*$/.test(d) ? d.split(/[\s-]+/).map(word => word[0]).join('').toUpperCase() : d.replace(/\s/g, '').slice(0, 2));
    if (departments.length > 1) {
      const step = (2 * Math.PI) / names.length, ring = r + node + 7;
      for (const d of departments) {
        const members = names.flatMap((name, i) => (dept.get(name) === d ? [i] : []));
        const [from, to] = [angleOf(members[0]) - step * 0.4, angleOf(members[members.length - 1]) + step * 0.4];
        const [p0, p1] = [point(from, ring), point(to, ring)];
        const arc = svg('path', {
          d: `M${p0.x},${p0.y} A${ring},${ring} 0 ${to - from > Math.PI ? 1 : 0} 1 ${p1.x},${p1.y}`, class: 'dept-arc',
        });
        const mid = point((from + to) / 2, ring + 11);
        const label = svg('text', { x: mid.x, y: mid.y, class: 'dept-label' }, initials(d));
        label.append(svg('title', {}, d));
        root.append(arc, label);
      }
    }
    for (const [key, value] of relation) {
      const [a, b] = key.split('\t').map(n => at.get(n));
      if (!a || !b || Math.abs(value) < 0.02) continue;
      const [from, to] = key.split('\t');
      const mine = this.selected !== null && (from === this.selected || to === this.selected);
      // Each direction bends to its own side, so A→B and B→A stay apart.
      const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy);
      const [ux, uy] = [dx / len, dy / len];
      const cx = (a.x + b.x) / 2 - uy * 22, cy = (a.y + b.y) / 2 + ux * 22;
      const [sx, sy] = [a.x + ux * node, a.y + uy * node], [ex, ey] = [b.x - ux * (node + 2), b.y - uy * (node + 2)];
      const kind = value < 0 ? 'neg' : 'pos';
      const strength = 0.35 + 0.65 * Math.abs(value);
      const edge = svg('path', {
        d: `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`, fill: 'none', style: `stroke: var(--${kind === 'neg' ? 'bad' : 'good'})`,
        'stroke-width': 1 + 3 * Math.abs(value), 'marker-end': `url(#${kind})`,
        // With someone selected, only their ties stay strong; the rest fade back.
        opacity: this.selected === null || mine ? strength : 0.08,
      });
      edge.append(svg('title', {}, `${this.world.whoTitle(from)} → ${this.world.whoTitle(to)} ${signed(value)}`));
      root.append(edge);
      if (few || mine) root.append(svg('text', { x: cx, y: cy, class: 'value' }, signed(value)));
    }
    for (const name of names) {
      const { x, y } = at.get(name)!;
      const g = svg('g', { class: `node${name === this.selected ? ' selected' : ''}` });
      // The person's name: a Korean name (three letters) fits even a small circle; a long Latin
      // one is cut to fit. The id and department are on hover.
      const shown = this.world.who(name);
      const room = /[^\x00-\x7f]/.test(shown) ? 4 : few ? 7 : 4;
      const label = shown.length > room ? shown.slice(0, room) : shown;
      g.append(svg('circle', { cx: x, cy: y, r: node }), svg('text', { x, y, style: `font-size: ${few ? 10 : Math.max(7, node * 0.62)}px` }, label));
      g.append(svg('title', {}, `${this.world.whoTitle(name)}${dept.get(name) ? ` · ${dept.get(name)}` : ''}`));
      g.addEventListener('click', () => this.choose(name));
      root.append(g);
    }
    box.replaceChildren(root, el('p', 'legend', t('relLegend')),
      ...(departments.length > 1 ? [el('p', 'legend', departments.map(d => `${initials(d)} ${place(d)}`).join(' · '))] : []));
  }

  private describe(agent: string) {
    const state = this.world.inspect.get(agent)?.state;
    return {
      name: this.world.people.get(agent)?.name ?? agent, title: this.world.people.get(agent)?.title ?? null,
      stress: state?.stress ?? 0, mood: state?.mood ?? 0,
      clock: this.world.when(this.world.frame?.tick ?? 0),
    };
  }

  private renderInspect() {
    const panel = $('inspect-panel');
    const ask = $('inspect-interview') as HTMLButtonElement;
    ask.disabled = this.runPath === null;
    ask.title = this.runPath === null ? t('interviewNoRun') : '';
    panel.hidden = this.selected === null;
    if (this.selected === null) return;
    // The server answers inspect privately; ask again whenever a new tick lands.
    const tick = this.world.frame?.tick ?? -1;
    if (tick !== this.inspected) {
      this.inspected = tick;
      this.send({ type: 'control', cmd: 'inspect', agent: this.selected });
    }
    // The name is the title; the id sits beside it, small and grey, unless it is the name.
    const shown = this.world.who(this.selected);
    $('inspect-name').replaceChildren(shown, ...(shown !== this.selected ? [el('small', 'agent-id', this.selected)] : []));
    $('inspect-name').title = this.world.whoTitle(this.selected);
    const data = this.world.inspect.get(this.selected);
    const body = $('inspect-body');
    if (!data) {
      if (!body.querySelector('.skeleton')) body.replaceChildren(skeleton(t('loading'), 5, 'lines'));
      return;
    }
    const state = el('div', 'state');
    state.append(
      el('span', '', t('stress')), meter(data.state.stress, 0, 1, 'stress'), el('span', 'num', data.state.stress.toFixed(2)),
      el('span', '', t('mood')), meter(data.state.mood, -1, 1, data.state.mood < 0 ? 'neg' : 'pos'), el('span', 'num', signed(data.state.mood)),
    );
    const relations = el('ul', 'relations');
    for (const r of [...data.relationships].sort((x, y) => x.relation - y.relation)) {
      const li = el('li');
      const to = el('b', '', this.world.who(r.to));
      to.title = this.world.whoTitle(r.to);
      li.append(to, meter(r.relation, -1, 1, r.relation < 0 ? 'neg' : 'pos'), el('span', 'num', signed(r.relation)));
      if (r.summary) li.append(el('p', 'summary', r.summary));
      relations.append(li);
    }
    const reflection = el('ul', 'reflection');
    for (const line of data.reflection) reflection.append(el('li', '', line));
    body.replaceChildren(
      el('p', 'muted', t('asOf', { when: this.world.when(data.tick), n: data.retrieved.length })),
      state, el('h3', '', t('relationships')), relations, el('h3', '', t('reflection')),
      data.reflection.length ? reflection : el('p', 'muted', t('noneYet')),
    );
  }

  private renderTimeline() {
    // Events and utterances by tick; within a tick, openings come before what was said in them.
    const rank = (e: Event) => (e.kind === 'session' && e.payload.start ? 0 : 2);
    const items = [
      ...this.world.events.map((e, i) => ({ tick: e.tick, rank: rank(e), i, kind: e.kind, text: describe(e, id => this.world.who(id)) })),
      ...this.world.lines.map((l, i) => ({
        tick: l.tick, rank: 1, i, kind: l.session.startsWith('dm:') ? '✉ says' : 'says', text: `${this.world.who(l.speaker)}: ${l.text}`,
      })),
      ...(this.ledger?.marks ?? []).filter(m => m.tick <= (this.world.frame?.tick ?? -1)).flatMap(m => m.conflicts)
        .map((c, i) => ({ tick: c.tick, rank: 3, i, kind: 'conflict', text: conflictText(c, id => this.world.who(id)) })), // after the outcome that tipped it
    ].sort((x, y) => x.tick - y.tick || x.rank - y.rank || x.i - y.i);
    const rows = items.slice(-200).reverse().map(item => {
      const row = el('li', `event ${item.kind === 'says' || item.kind === '✉ says' ? 'line' : item.kind}`);
      const when = el('span', 'tick', this.world.at(item.tick));
      when.title = `tick ${item.tick}`;
      row.append(when, el('span', 'kind', KIND_LABEL[item.kind] ? t(KIND_LABEL[item.kind]) : item.kind), el('span', '', item.text));
      return row;
    });
    $('timeline').replaceChildren(...rows);
  }
}
