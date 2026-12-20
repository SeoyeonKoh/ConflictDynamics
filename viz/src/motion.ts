// The micro-interactions every page shares; their looks are in motion.css. Each one settles on
// plain content at once when the viewer asks for reduced motion.
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Plays a one-shot CSS animation class from its start, then takes the class off again. */
function once(el: Element, cls: string, ms: number) {
  el.classList.remove(cls);
  void (el as HTMLElement).offsetWidth; // restarts the animation when it is still running
  el.classList.add(cls);
  setTimeout(() => el.classList.remove(cls), ms);
}

const OUT = [{ opacity: 1, filter: 'blur(0)', transform: 'none' }, { opacity: 0, filter: 'blur(3px)', transform: 'translateY(-5px)' }];
const IN = [{ opacity: 0, filter: 'blur(3px)', transform: 'translateY(5px)' }, { opacity: 1, filter: 'blur(0)', transform: 'none' }];
const ICON_OUT = [{ opacity: 1, filter: 'blur(0)', transform: 'scale(1)' }, { opacity: 0, filter: 'blur(3px)', transform: 'scale(.4)' }];
const swapping = new WeakMap<Element, string>(); // what an element is on its way to showing

function swap(el: HTMLElement, value: string, shown: string | null, write: () => void, out: Keyframe[], back: Keyframe[]) {
  if ((swapping.get(el) ?? shown) === value) return;
  el.getAnimations().forEach(a => a.cancel());
  if (!shown || still() || !el.isConnected) {
    swapping.delete(el);
    write();
    return;
  }
  swapping.set(el, value);
  const leaving = el.animate(out, { duration: 120, easing: 'ease-in', fill: 'forwards' });
  setTimeout(() => {
    if (swapping.get(el) !== value) return; // a newer value took over
    swapping.delete(el);
    leaving.cancel();
    write();
    el.animate(back, { duration: 200, easing: 'ease-out' });
  }, 120);
}

/** Old text leaves upwards, the new one arrives. Safe to call on every repaint. */
export function swapText(el: HTMLElement, text: string) {
  swap(el, text, el.textContent, () => { el.textContent = text; }, OUT, IN);
}

/** The same for an icon: `name` says which one it is, since innerHTML does not compare. */
export function swapIcon(el: HTMLElement, name: string, html: string) {
  swap(el, name, el.dataset.icon ?? null, () => { el.dataset.icon = name; el.innerHTML = html; }, ICON_OUT, [...ICON_OUT].reverse());
}

/** Characters pop in one after another; the element holds plain text again afterwards. */
export function popNumber(el: HTMLElement, text: string) {
  el.textContent = text;
  if (still() || !text) return;
  const digits = [...text].map((c, i) => {
    const s = document.createElement('span');
    s.className = 'pop';
    s.style.animationDelay = `${i * 35}ms`;
    s.textContent = c;
    return s;
  });
  const line = document.createElement('span'); // one box, so a flex parent's gap stays out of the number
  line.append(...digits);
  el.replaceChildren(line);
  setTimeout(() => { if (line.parentNode === el) el.textContent = text; }, digits.length * 35 + 420);
}

/** A title's words rise into place. */
export function revealText(el: HTMLElement) {
  const text = el.textContent ?? '';
  if (still()) return;
  const words = text.split(' ').flatMap((word, i) => {
    const s = document.createElement('span');
    s.className = 'reveal-word';
    s.style.animationDelay = `${i * 80}ms`;
    s.textContent = word;
    return i ? [' ', s] : [s];
  });
  el.replaceChildren(...words);
}

export const shake = (el: Element) => once(el, 'shake', 450);
export const burst = (el: Element) => once(el, 'burst', 650);

/** A check mark that draws itself. */
export function successCheck(): HTMLElement {
  const box = document.createElement('span');
  box.className = 'success-check';
  box.setAttribute('aria-hidden', 'true');
  box.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18"><circle cx="12" cy="12" r="10"/><path pathLength="1" d="m7.5 12.5 3 3 6-6.5"/></svg>';
  return box;
}

const closing = new WeakMap<Element, ReturnType<typeof setTimeout>>();
export function openToast(el: HTMLElement) {
  clearTimeout(closing.get(el));
  closing.delete(el);
  el.classList.remove('toast-out');
  once(el, 'toast-in', 400);
}
export function closeToast(el: HTMLElement, done: () => void) {
  if (closing.has(el)) return;
  el.classList.add('toast-out');
  closing.set(el, setTimeout(() => {
    closing.delete(el);
    done();
    el.classList.remove('toast-out');
  }, still() ? 0 : 220));
}

/** Grey lines where content will be. `label` is what a screen reader hears meanwhile. */
export function skeleton(label: string, rows = 4, cls = ''): HTMLElement {
  const box = document.createElement('div');
  box.className = `skeleton ${cls}`;
  box.setAttribute('role', 'status');
  box.setAttribute('aria-label', label);
  for (let i = 0; i < rows; i++) box.append(document.createElement('i'));
  return box;
}

/** Paper bits from a point on screen (the middle of `from`). */
export function confetti(from: Element) {
  if (still()) return;
  const r = from.getBoundingClientRect();
  const layer = document.createElement('div');
  layer.className = 'confetti';
  layer.style.left = `${r.left + r.width / 2}px`;
  layer.style.top = `${r.top + r.height / 2}px`;
  const down = r.top < innerHeight / 3 ? 1 : -1; // from the top bar the paper can only fall
  for (let i = 0; i < 48; i++) {
    const bit = document.createElement('i');
    bit.style.background = `var(${['--signal', '--good', '--amber', '--bad', '--violet'][i % 5]})`;
    layer.append(bit);
    const x = (Math.random() - 0.5) * 420, peak = down * (60 + Math.random() * 180), turn = Math.random() * 900 - 450;
    bit.animate([
      { transform: 'translate(0, 0) rotate(0)', opacity: 1, easing: 'cubic-bezier(.1, .7, .3, 1)' },
      { transform: `translate(${x * 0.8}px, ${peak}px) rotate(${turn / 2}deg)`, opacity: 1, offset: 0.35, easing: 'cubic-bezier(.5, 0, .9, .6)' },
      { transform: `translate(${x}px, ${peak + 320}px) rotate(${turn}deg)`, opacity: 0 },
    ], { duration: 1500 + Math.random() * 700, fill: 'forwards' });
  }
  document.body.append(layer);
  setTimeout(() => layer.remove(), 2300);
}

/** The card leans toward the pointer (mouse only). */
export function tilt(el: HTMLElement) {
  el.classList.add('tilt');
  el.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse' || still()) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty('--ry', `${((e.clientX - r.left) / r.width - 0.5) * 9}deg`);
    el.style.setProperty('--rx', `${(0.5 - (e.clientY - r.top) / r.height) * 12}deg`);
  });
  el.addEventListener('pointerleave', () => { el.style.removeProperty('--rx'); el.style.removeProperty('--ry'); });
}

/** Empties a field while what was typed dissolves over it. `input` must sit in a positioned box. */
export function dissolveClear(input: HTMLInputElement) {
  if (input.value && !still()) {
    const ghost = document.createElement('span');
    ghost.className = 'dissolve';
    ghost.setAttribute('aria-hidden', 'true');
    ghost.textContent = input.value;
    input.after(ghost);
    setTimeout(() => ghost.remove(), 350);
  }
  input.value = '';
  input.dispatchEvent(new Event('input'));
  input.focus();
}
