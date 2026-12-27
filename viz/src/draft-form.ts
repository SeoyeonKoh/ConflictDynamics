// The form a hand edit is made in: fields described as data, drawn in a dialog, and only the
// fields the person touched handed back, so an edit never rewrites what it did not show.
import { shake, swapText } from './motion';
import { t } from './i18n';
import { dialog, h, ICONS } from './ui';

export type Option = [value: string, label: string];
export type Row = Record<string, unknown>;
export interface Field {
  key: string; label: string; hint?: string; required?: boolean;
  /** text, long: a string. lines: strings, one per line. number: an integer. pick: one option.
   * pickNumber: one option read as a number. many: any of the options. rows: a list of objects.
   * code: text kept exactly as typed. */
  kind: 'text' | 'long' | 'lines' | 'number' | 'pick' | 'pickNumber' | 'many' | 'check' | 'rows' | 'code';
  options?: Option[];
  /** The label of the empty choice; with it, a pick may be null and an empty text is null. */
  none?: string;
  columns?: Field[]; blank?: () => Row; min?: number; half?: boolean;
}
interface Control { el: HTMLElement; read: () => unknown; focus: () => void }
export interface FormOptions {
  title: string; hint?: string; fields: Field[]; values: Row; adding?: boolean;
  /** Shown when an edit can go to both versions; its first state. */
  both?: boolean;
  /** Something the values must satisfy beyond a filled field: the message, or null. */
  check?: (values: Row) => string | null;
  /** The changed values (all of them when adding). Resolves to an error message, or null when done. */
  apply: (changed: Row, both: boolean) => Promise<string | null>;
  remove?: (both: boolean) => Promise<string | null>;
}

let serial = 0;
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function control(f: Field, value: unknown, id: string): Control {
  const attrs = { id, name: f.key };
  if (f.kind === 'long' || f.kind === 'lines') {
    const el = h('textarea', { ...attrs, rows: f.kind === 'long' ? '2' : '3' });
    el.value = f.kind === 'lines' ? (Array.isArray(value) ? value.join('\n') : '') : String(value ?? '');
    const fit = () => { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight + 2, 260)}px`; };
    el.addEventListener('input', fit);
    requestAnimationFrame(fit);
    return { el, focus: () => el.focus(), read: () => (f.kind === 'lines'
      ? el.value.split('\n').map(x => x.trim()).filter(Boolean) : el.value.trim() || (f.none !== undefined ? null : '')) };
  }
  if (f.kind === 'code') {
    const el = h('textarea', { ...attrs, class: 'ed-code', spellcheck: 'false', wrap: 'off' });
    el.value = String(value ?? '');
    return { el, focus: () => el.focus(), read: () => el.value };
  }
  if (f.kind === 'pick' || f.kind === 'pickNumber') {
    const now = value === null || value === undefined ? '' : String(value);
    const options = [...(f.none !== undefined ? [['', f.none] as Option] : []), ...(f.options ?? [])];
    if (!options.some(([v]) => v === now)) options.unshift([now, now || '—']); // a value outside the list stays as it is
    const el = h('select', attrs, ...options.map(([v, label]) => h('option', { value: v }, label)));
    el.value = now;
    return { el, focus: () => el.focus(), read: () => (el.value === '' ? (f.none !== undefined ? null : '') : f.kind === 'pickNumber' ? Number(el.value) : el.value) };
  }
  if (f.kind === 'many') {
    const now = Array.isArray(value) ? value.map(String) : [];
    const options = [...(f.options ?? []), ...now.filter(v => !f.options?.some(([o]) => o === v)).map(v => [v, v] as Option)];
    const boxes = options.map(([v, label]) => {
      const box = h('input', { type: 'checkbox', value: v });
      box.checked = now.includes(v);
      return { box, el: h('label', { class: 'ed-tick' }, box, label) };
    });
    const el = h('div', { class: 'ed-many', role: 'group', id, 'aria-label': f.label }, ...boxes.map(b => b.el),
      boxes.length ? null : h('small', {}, t('none')));
    const on = () => boxes.filter(b => b.box.checked).map(b => b.box.value);
    // The order already written is kept (it is the order people are listed in); new ones go last.
    return { el, focus: () => boxes[0]?.box.focus(), read: () => { const picked = on(); return [...now.filter(v => picked.includes(v)), ...picked.filter(v => !now.includes(v))]; } };
  }
  if (f.kind === 'check') {
    const el = h('input', { ...attrs, type: 'checkbox' });
    el.checked = Boolean(value);
    return { el, focus: () => el.focus(), read: () => el.checked };
  }
  if (f.kind === 'rows') {
    const list = h('div', { class: 'ed-rows' });
    const rows: { el: HTMLElement; read: () => Row }[] = [];
    const add = (from: Row) => {
      const cells = f.columns!.map(c => ({ c, made: control(c, from[c.key], `ed-${++serial}`) }));
      cells.forEach(({ c, made }) => made.el.setAttribute('aria-label', c.label));
      const x = h('button', { type: 'button', class: 'icon ed-x', title: t('edRemoveRow'), 'aria-label': t('edRemoveRow') }, '×');
      const row = { el: h('div', { class: 'ed-row' }, ...cells.map(({ made }) => made.el), x),
        read: () => ({ ...from, ...Object.fromEntries(cells.map(({ c, made }) => [c.key, made.read()])) }) };
      x.onclick = () => { rows.splice(rows.indexOf(row), 1); row.el.remove(); };
      rows.push(row);
      list.append(row.el);
      return cells[0].made;
    };
    (Array.isArray(value) ? value as Row[] : []).forEach(add);
    const plus = h('button', { type: 'button', class: 'ed-add' }, t('edAddRow'));
    plus.onclick = () => add(f.blank?.() ?? {}).focus();
    return { el: h('div', { id }, list, plus), focus: () => plus.focus(), read: () => rows.map(r => r.read()) };
  }
  const el = h('input', { ...attrs, type: f.kind === 'number' ? 'number' : 'text', autocomplete: 'off' });
  if (f.kind === 'number') { el.min = String(f.min ?? 0); el.step = '1'; }
  el.value = String(value ?? '');
  return { el, focus: () => el.focus(), read: () => (f.kind === 'number'
    ? (Number.isInteger(el.valueAsNumber) && el.valueAsNumber >= (f.min ?? 0) ? el.valueAsNumber : '')
    : el.value.trim() || (f.none !== undefined ? null : '')) };
}

const empty = (v: unknown) => v === '' || v === null || (Array.isArray(v) && !v.length);
/** The label of the first required field left empty, inside rows too. */
function missing(f: Field, value: unknown): string | null {
  if (f.kind === 'rows') {
    for (const row of value as Row[]) for (const c of f.columns!) if (c.required && empty(row[c.key])) return `${f.label} · ${c.label}`;
    return null;
  }
  return (f.required || f.kind === 'number') && empty(value) ? f.label : null;
}

export function openForm(o: FormOptions) {
  const parts = o.fields.map(f => ({ f, made: control(f, o.values[f.key], `ed-${++serial}`) }));
  const first = parts.map(p => p.made.read());
  const note = h('p', { class: 'hint warn ed-note', role: 'alert' });
  note.hidden = true;
  const say = (text: string) => { note.hidden = false; note.textContent = text; note.scrollIntoView({ block: 'nearest' }); shake(note); };

  const both = h('input', { type: 'checkbox' });
  both.checked = o.both ?? false;
  const bothLabel = o.both === undefined ? null : h('label', { class: 'ed-tick ed-both' }, both, t('edBoth'));
  const drop = o.remove ? h('button', { type: 'button', class: 'ed-delete' }, t('edDelete')) : null;
  const cancel = h('button', { type: 'button' }, t('cancel'));
  const ok = h('button', { type: 'button', class: 'primary-btn' }, h('span', { class: 'swap' }, t(o.adding ? 'edAdd' : 'edSave')));

  const dirty = () => parts.some((p, i) => !same(p.made.read(), first[i]));
  let warned = false, working = false;
  const mayLeave = () => {
    if (working) return false;
    if (!dirty() || warned) return true;
    warned = true;
    say(t('edDirty'));
    return false;
  };
  const d = dialog(o.title, [o.hint ? h('p', { class: 'hint' }, o.hint) : null,
    h('div', { class: 'ed-form' }, ...parts.map(({ f, made }) => h('div', { class: `field ed-field${f.half ? ' half' : ''}${f.kind === 'check' ? ' tick' : ''}` },
      h('label', { for: made.el.id }, f.label), made.el,
      f.hint || f.kind === 'lines' ? h('small', { class: 'ed-hint' }, f.hint ?? t('edLines')) : null))), note],
    [...[drop, h('span', { class: 'spacer' }), bothLabel].filter((n): n is HTMLElement => n !== null), cancel, ok], true, mayLeave);
  d.classList.add('ed-dialog');
  d.addEventListener('input', () => { warned = false; });

  const run = async (work: () => Promise<string | null>) => {
    working = true;
    note.hidden = true;
    [ok, cancel, drop].forEach(b => { if (b) b.disabled = true; });
    swapText(ok.firstElementChild as HTMLElement, t('edSaving'));
    const refused = await work();
    working = false;
    if (refused === null) { d.close(); return; }
    [ok, cancel, drop].forEach(b => { if (b) b.disabled = false; });
    swapText(ok.firstElementChild as HTMLElement, t(o.adding ? 'edAdd' : 'edSave'));
    say(refused);
  };
  cancel.onclick = () => d.close(); // said plainly, so it asks nothing
  ok.onclick = () => {
    if (working) return;
    const values = Object.fromEntries(parts.map(({ f, made }) => [f.key, made.read()]));
    for (const { f, made } of parts) {
      const gap = missing(f, values[f.key]);
      if (gap) { say(t('edRequired', { field: gap })); made.focus(); return; }
    }
    const wrong = o.check?.(values) ?? null;
    if (wrong) { say(wrong); return; }
    const changed = Object.fromEntries(parts.filter(({ f }, i) => o.adding || !same(values[f.key], first[i])).map(({ f }) => [f.key, values[f.key]]));
    if (!Object.keys(changed).length) { say(t('edNothing')); return; }
    void run(() => o.apply(changed, both.checked));
  };
  if (drop) {
    let sure = false;
    drop.onclick = () => {
      if (!sure) { sure = true; drop.textContent = t('edDeleteSure'); return; }
      void run(() => o.remove!(both.checked));
    };
  }
  if (o.adding) parts[0]?.made.focus();
}

/** The pencil beside an item. */
export function editButton(label: string, onClick: () => void): HTMLButtonElement {
  const b = h('button', { type: 'button', class: 'icon ed-edit', title: label, 'aria-label': label });
  b.innerHTML = ICONS.edit;
  b.onclick = onClick;
  return b;
}
/** `named`: says what it adds, where no heading beside it does. */
export function addButton(label: string, onClick: () => void, named = false): HTMLButtonElement {
  const b = h('button', { type: 'button', class: 'ed-add', 'aria-label': `${label} ${t('edAdd')}` }, `+ ${named ? label : t('edAdd')}`);
  b.onclick = onClick;
  return b;
}
