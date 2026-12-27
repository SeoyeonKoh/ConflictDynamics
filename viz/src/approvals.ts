// The approval line: who waits for whose stamp. A ledger read from the journal's events, the
// day ruler drawn from it (the viewer's scrubber and the menu's last run), and the 결재 tab.
import { Conflicts, conflictText, happeningText, type Conflict } from './happenings';
import { t } from './i18n';
import type { Event, ServerMessage, Task, TaskRecord } from './messages';
import { duration, hm } from './time';
import { h } from './ui';
import type { World } from './world';

/** One recorded tick: how many approvals were pending after it, and what happened in it. */
export interface Mark { tick: number; waiting: number; approved: string[]; returned: string[]; conflicts: Conflict[]; interventions: Event[]; shocks: Event[] }

export class Ledger {
  marks: Mark[] = [];
  /** Task titles by id. */
  titles = new Map<string, string>();
  /** The approval that has waited (or did wait) longest so far. */
  longest: { task: string; ticks: number } | null = null;
  private conflicts = new Conflicts({});
  private pending = new Map<string, number>(); // task → the tick it was sent up

  get any() { return this.marks.some(m => m.waiting || m.approved.length || m.returned.length); }
  get approved() { return this.marks.reduce((n, m) => n + m.approved.length, 0); }
  get returned() { return this.marks.reduce((n, m) => n + m.returned.length, 0); }

  record(m: ServerMessage) {
    if (m.type === 'hello') {
      this.marks = [];
      this.pending = new Map();
      this.longest = null;
      this.conflicts = new Conflicts(structuredClone(m.relations ?? {}));
      this.titles = new Map(m.tasks.map(x => [x.id, x.title]));
    } else if (m.type === 'frame') {
      for (const x of m.tasks) this.titles.set(x.id, x.title);
      this.marks.push({ tick: m.tick, waiting: this.pending.size, approved: [], returned: [], conflicts: [], interventions: [], shocks: [] });
      for (const [task, since] of this.pending) this.waited(task, m.tick - since);
    } else if (m.type === 'event' && m.kind === 'task') {
      const mark = this.marks.at(-1), task = m.actors[0], change = m.payload.change;
      if (!mark || !task) return;
      if (change === 'review') this.pending.set(task, m.tick);
      else if (change === 'approved' || change === 'revision' || change === 'done') {
        this.pending.delete(task);
        if (change !== 'done') (change === 'approved' ? mark.approved : mark.returned).push(task);
      }
      mark.waiting = this.pending.size;
    } else if (m.type === 'event') {
      const mark = this.marks.at(-1);
      if (m.kind === 'intervention') mark?.interventions.push(m);
      else if (m.kind === 'shock') mark?.shocks.push(m);
      else if (m.kind === 'outcome') {
        const conflict = this.conflicts.apply(m);
        if (conflict) mark?.conflicts.push(conflict);
      }
    }
  }

  private waited(task: string, ticks: number) {
    if (ticks > (this.longest?.ticks ?? 0)) this.longest = { task, ticks };
  }

  /** "15:30 · 결재 대기 3건 · 승인 제품 브리프": one tick in words, for the pointer. */
  describe(index: number, span: number, who: (id: string) => string): string {
    const m = this.marks[index];
    if (!m) return '';
    const names = (ids: string[]) => ids.map(id => this.titles.get(id) ?? id).join(', ');
    const name = (id: string) => this.titles.get(id) ?? who(id);
    return [hm(m.tick % span), m.waiting ? t('apWaitingN', { n: m.waiting }) : '',
      m.approved.length ? `${t('apApproved')} ${names(m.approved)}` : '',
      m.returned.length ? `${t('apReturned')} ${names(m.returned)}` : '',
      ...m.conflicts.map(c => `${t('mkConflict')} ${conflictText(c, who)}`),
      ...m.interventions.map(e => `${t('mkIntervention')} ${happeningText(e, name)}`),
      ...m.shocks.map(e => `${t('mkShock')} ${happeningText(e, name)}`)].filter(Boolean).join('\n');
  }
}

/** What the marks mean; shown wherever a ruler is. */
export const rulerKey = () => h('span', { class: 'ruler-key' },
  h('span', {}, h('i', { class: 'k-seal' }), t('apApproved')), h('span', {}, h('i', { class: 'k-back' }), t('apReturned')),
  h('span', {}, h('i', { class: 'k-wait' }), t('mkWaiting')),
  h('span', { title: t('mkConflictHint') }, h('i', { class: 'k-conflict' }), t('mkConflict')),
  h('span', {}, h('i', { class: 'k-step' }), t('mkIntervention')), h('span', {}, h('i', { class: 'k-shock' }), t('mkShock')));

const NS = 'http://www.w3.org/2000/svg';
let hatches = 0;
const SHAPE = { conflict: 'M-4-4 4 4M4-4-4 4', step: 'M0-5 5 0 0 5-5 0Z', shock: 'M0-5 5 4-5 4Z' };

/**
 * The day as a ruler: red dots are approvals, blue squares are returns, the hatched area is how
 * many approvals were waiting. The lane above them holds what happened between people: plum
 * crosses are conflicts starting, green diamonds interventions, triangles shocks. `total` is the
 * index the right edge stands for: the last recorded tick of a finished run, the last expected one
 * of a live run. x is a percentage, so it resizes.
 */
export function drawRuler(box: HTMLElement, ledger: Ledger, span: number, total: number) {
  const end = Math.max(1, total), x = (i: number) => `${(i / end) * 100}%`;
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('aria-hidden', 'true');
  const add = (parent: Element, tag: string, attrs: Record<string, string | number>) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
    parent.append(node);
    return node;
  };
  const id = `hatch-${++hatches}`;
  const pattern = add(add(svg, 'defs', {}), 'pattern', { id, width: 5, height: 5, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' });
  add(pattern, 'rect', { width: 5, height: 5, class: 'hatch-bg' });
  add(pattern, 'rect', { width: 2, height: 5, class: 'hatch-line' });
  const BASE = 62, AREA = 24, most = Math.max(3, ...ledger.marks.map(m => m.waiting));
  const w = 100 / end;
  ledger.marks.forEach((m, i) => {
    if (m.waiting) {
      const height = (m.waiting / most) * AREA;
      add(svg, 'rect', { x: `${Math.max(0, i - 0.5) * w}%`, width: `${(i === 0 || i === end ? w / 2 : w) + 0.05}%`, y: BASE - height, height, fill: `url(#${id})` });
    }
    m.approved.forEach((_, k) => add(svg, 'circle', { cx: x(i), cy: 32 - Math.min(k, 2) * 6, r: 4, class: 'seal-dot' }));
    m.returned.forEach((_, k) => {
      const mark = add(svg, 'rect', { x: x(i), y: 40 + Math.min(k, 1) * 5 - 4, width: 7, height: 7, class: 'back-dot' });
      mark.setAttribute('transform', 'translate(-3.5 0)');
    });
    // One shape per kind, side by side, with a number when a tick holds several. A nested svg
    // stands at the tick's percentage and the shapes are drawn around it in pixels.
    const kinds = ([['conflict', m.conflicts.length], ['step', m.interventions.length], ['shock', m.shocks.length]] as const).filter(([, n]) => n);
    const at = add(svg, 'svg', { x: x(i), y: 7, overflow: 'visible' });
    const wide = kinds.map(([, n]) => (n > 1 ? 19 : 12));
    let left = -wide.reduce((a, b) => a + b, 0) / 2 + 6;
    kinds.forEach(([kind, n], k) => {
      add(at, 'path', { d: SHAPE[kind], class: `mk-${kind}`, transform: `translate(${left} 0)` });
      if (n > 1) add(at, 'text', { x: left + 6, y: 4, class: 'mk-n' }).textContent = String(n);
      left += wide[k];
    });
  });
  add(svg, 'line', { x1: 0, x2: '100%', y1: BASE, y2: BASE, class: 'base' });
  const first = ledger.marks[0]?.tick ?? 0, days = Math.floor((first + end) / span) + 1;
  const labels: HTMLElement[] = [];
  const step = days > 1 ? span : 4;
  for (let i = 0; i <= end; i++) {
    const tick = first + i, at = tick % span;
    if (at % 4 === 0 || at === 0) add(svg, 'line', { x1: x(i), x2: x(i), y1: BASE, y2: BASE + (at === 0 || days === 1 ? 7 : 4), class: 'base' });
    if (days > 1 ? at !== 0 : at % step !== 0) continue;
    const label = h('span', { class: `hour${i === 0 ? ' from' : i === end ? ' to' : ''}${days === 1 && at % 8 !== 0 ? ' odd' : ''}` },
      days > 1 ? t('dayOrd', { n: Math.floor(tick / span) + 1 }) : hm(at));
    label.style.left = x(i);
    labels.push(label);
  }
  box.replaceChildren(svg, ...labels);
}

/** A name stamp: up to four Hangul letters; a long Latin name goes by its initials. */
export function seal(name: string, cls = ''): HTMLElement {
  const text = /^[\x00-\x7f]*$/.test(name) && name.length > 5 ? name.split(/[\s-]+/).map(w => w[0]).join('').slice(0, 3) : name.slice(0, 4);
  return h('span', { class: `seal ${cls}`, title: name }, text);
}

/** The 결재 tab: what waits for a stamp, what came back, and what is signed off. */
export class ApprovalTab {
  private seen = ''; // the stamp pressed last: each lands once, not on every repaint

  constructor(private world: World, private record: (task: Task) => TaskRecord | null, private open: (id: string) => void) {}

  render(box: HTMLElement) {
    const now = this.world.frame?.tick ?? 0;
    const waiting: [Task, TaskRecord][] = [], back: [Task, TaskRecord][] = [], done: [Task, TaskRecord][] = [];
    for (const task of this.world.tasks.values()) {
      const r = this.record(task);
      if (!r) continue;
      const last = r.rejections.at(-1)?.tick ?? -1;
      if (r.done_tick !== null) { if (r.approved_by) done.push([task, r]); } // a step nobody signs off has no line
      else if (r.review_tick !== null && (task.lifecycle ?? 'review') === 'review' && r.review_tick > last) waiting.push([task, r]);
      else if (r.rejections.length) back.push([task, r]);
    }
    waiting.sort((a, b) => a[1].review_tick! - b[1].review_tick!);
    back.sort((a, b) => b[1].rejections.at(-1)!.tick - a[1].rejections.at(-1)!.tick);
    done.sort((a, b) => b[1].done_tick! - a[1].done_tick!);
    const section = (title: string, rows: [Task, TaskRecord][]) => (rows.length
      ? h('section', { class: 'ap-sec' }, h('h3', {}, title, h('small', {}, String(rows.length))), ...rows.map(([task, r]) => this.row(task, r, now))) : null);
    const oldest = waiting[0];
    box.replaceChildren(
      h('header', { class: 'ap-head' }, h('h2', {}, waiting.length ? t('apWaitingN', { n: waiting.length }) : t('apNoneWaiting')),
        h('p', {}, oldest ? t(now > oldest[1].review_tick! ? 'apOldest' : 'apNewest', { task: oldest[0].title, d: this.since(oldest[1].review_tick!, now) })
          : done.length || back.length ? t('apAllClear') : t('apEmpty'))),
      ...[section(t('apWaiting'), waiting), section(t('apBack'), back), section(t('apDone'), done)].filter(n => n !== null));
    this.seen = `${this.world.hello?.run_id} ${now}`;
  }

  private since(from: number, now: number) {
    return now > from ? t('apFor', { d: duration(now - from) }) : t('apJust');
  }

  private row(task: Task, r: TaskRecord, now: number): HTMLElement {
    const { world } = this, last = r.rejections.at(-1);
    const fresh = this.seen !== `${world.hello?.run_id} ${now}`;
    const asked = r.review_tick; // null: an older recording, or not sent up yet
    const cell = (role: string, mark: HTMLElement, when: string, cls = '') =>
      h('li', {}, h('span', { class: 'role' }, role), h('span', { class: 'cell' }, mark), h('span', { class: `at ${cls}` }, when));
    const press = (tick: number) => (fresh && tick === now ? 'press' : '');
    const owner = r.owner ?? task.owner;
    const approved = r.approved_by !== null && r.done_tick !== null;
    const returned = !approved && last !== undefined && (asked === null || asked <= last.tick);
    const verdict = approved ? cell(t('apSign'), seal(world.who(r.approved_by), press(r.done_tick!)), world.at(r.done_tick!))
      : returned ? cell(t('apSign'), h('span', { class: `returned ${press(last.tick)}` }, t('apReturned')), world.at(last.tick))
        : cell(t('apSign'), h('span', { class: 'seal none' }, t('apPending')), this.since(asked ?? now, now), asked !== null && now - asked >= 4 ? 'long' : '');
    const title = h('button', { type: 'button', class: 'ap-title', title: `${task.id} · ${t('apOpen')}` }, task.title);
    title.onclick = () => this.open(task.id);
    const late = r.done_tick !== null ? r.done_tick > task.due : now > task.due;
    const note = last ? h('p', { class: 'ap-note', title: last.note ?? '' },
      h('b', {}, t('apReturnedBy', { who: world.who(last.by), n: r.rejections.length })), last.note ? ` ${last.note}` : '') : null;
    return h('article', { class: 'ap-row' },
      h('div', { class: 'ap-what' }, title, h('p', { class: late ? 'late' : '' }, t(late ? 'apDueLate' : 'dueAt', { at: world.at(task.due) }))),
      h('ol', { class: 'ap-line' }, cell(t('apAsk'), owner ? seal(world.who(owner)) : h('span'), asked === null ? '' : world.at(asked)), verdict), note);
  }
}
