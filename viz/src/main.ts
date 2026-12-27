import Phaser from 'phaser';
import { drawRuler, rulerKey } from './approvals';
import { connect } from './connection';
import { t, translate } from './i18n';
import { applyTheme, getSideHidden, getSideWidth, setSideHidden, setSideWidth } from './prefs';
import { Hud } from './hud';
import type { Control } from './messages';
import { Replay } from './replay';
import { runName } from './runs';
import { OfficeScene } from './scene';
import { notice } from './ui';
import { World } from './world';

// Live: `?ws=ws://127.0.0.1:<port>` for a run on another stream_port (default 8765).
// Replay: `?replay=<dir under runs/>`; a bare `?replay` opens the menu's list of runs.
const params = new URLSearchParams(location.search);
// The menu (index.html) picks what to view; without a choice there is nothing to show here.
if (!params.has('ws') && !params.has('live') && !params.has('replay')) location.replace('/');
if (params.get('replay') === '') location.replace('/#replay');
applyTheme();
translate();
const run = params.get('replay');
if (run) document.title = `${runName(run)} · Conflict Dynamics`;
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const scrub = $<HTMLInputElement>('scrub');
/** The bar's chart button: this run's summary page, which links back here. */
const toSummary = (path: string, live?: string) => {
  const link = $<HTMLAnchorElement>('to-summary');
  link.href = `/summary.html?run=${encodeURIComponent(path)}${live ? `&live=${encodeURIComponent(live)}` : ''}`;
  link.hidden = false;
};

const world = new World();
const scene = new OfficeScene(world, $('bubbles'));
scene.insets = () => {
  const bar = $('bar').getBoundingClientRect(), side = $('side')?.getBoundingClientRect();
  // From the panel's resting width, not its live box: while it slides, the map already eases
  // toward where it will end up.
  const css = getComputedStyle(document.documentElement);
  const gap = parseFloat(css.getPropertyValue('--gap')) || 16;
  const foot = innerHeight - $('day').getBoundingClientRect().top; // the day ruler along the bottom
  const present = document.body.classList.contains('present');
  if (present || narrow.matches) { // the panel is away, or a sheet along the bottom
    return { top: bar.bottom + 8, right: 16, bottom: !present && !sideHidden() && !phone.matches ? foot + innerHeight * 0.4 + gap * 2 : foot + (present ? 190 : 12), left: 16 };
  }
  const width = parseFloat(css.getPropertyValue(sideHidden() ? '--side-rail' : '--side-w')) || 360;
  return { top: bar.bottom + 8, right: side ? width + gap + 8 : 16, bottom: foot + 44, left: 16 };
};
const narrow = matchMedia('(max-width: 1100px)'), phone = matchMedia('(max-width: 640px)'); // as in style.css
const sideHidden = () => document.body.classList.contains('side-hidden');
function showSide(show: boolean, slide = true) {
  if (show === !sideHidden() && slide) return;
  const before = scene.insets().right;
  document.body.classList.toggle('side-hidden', !show);
  if (!phone.matches) setSideHidden(!show); // on a phone it is a page switch, not a preference
  [...$('panes').children].forEach((b, i) => b.classList.toggle('on', (i === 1) === show));
  const toggle = $('side-toggle');
  toggle.title = t(show ? 'hidePanel' : 'showPanel');
  toggle.setAttribute('aria-label', toggle.title);
  if (slide) scene.reframe(before, 250); // the map moves with the panel, on the same curve
}
showSide(!getSideHidden() && !phone.matches, false); // a phone starts on the map
phone.onchange = () => showSide(!phone.matches && !getSideHidden());
[...$('panes').children].forEach((b, i) => { (b as HTMLElement).onclick = () => showSide(i === 1); });
// Everything below the bar starts where the bar ends, however many rows it wraps to.
new ResizeObserver(() => {
  scene.top = $('bar').getBoundingClientRect().bottom;
  document.documentElement.style.setProperty('--bar-b', `${scene.top}px`);
  if (scene.fitted && scene.cameras?.main) scene.fit();
}).observe($('bar'));
$('day-key').append(rulerKey());
// The presentation view: the map, every name, and the line being said as a caption.
function present(on: boolean) {
  document.body.classList.toggle('present', on);
  scene.allNames = on;
  const button = $('present');
  button.setAttribute('aria-pressed', String(on));
  button.title = t(on ? 'presentOff' : 'present');
  button.setAttribute('aria-label', button.title);
  if (scene.cameras?.main) scene.fit();
}
$('present').onclick = () => present(!scene.allNames);
document.addEventListener('keydown', e => {
  if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest('input:not([type=range]), textarea, select')) return;
  if (e.code === 'KeyP') present(!scene.allNames); // the key, not its letter: a Korean layout types ㅔ
});
scene.onLine = (who, text) => {
  const box = $('caption');
  box.hidden = who === null;
  box.firstElementChild!.textContent = who;
  box.lastElementChild!.textContent = text;
};
if (params.get('present')) present(true); // `&present=1` opens in it
$('side-toggle').onclick = () => showSide(sideHidden());
// Drag the panel's left edge to widen or narrow it; the map refits as it goes when fitted.
const sideWidth = (px: number) => {
  const width = Math.max(300, Math.min(px, Math.min(900, innerWidth * 0.6)));
  document.documentElement.style.setProperty('--side-w', `${width}px`);
  return width;
};
const savedWidth = getSideWidth();
if (savedWidth) sideWidth(savedWidth);
$('side-resize').onpointerdown = down => {
  down.preventDefault();
  const handle = $('side-resize');
  handle.setPointerCapture(down.pointerId);
  document.body.classList.add('side-resizing');
  const right = $('side').getBoundingClientRect().right;
  let width = 0;
  handle.onpointermove = move => {
    width = sideWidth(right - move.clientX);
    if (scene.fitted) scene.fit();
  };
  handle.onpointerup = () => {
    handle.onpointermove = handle.onpointerup = null;
    document.body.classList.remove('side-resizing');
    if (width) setSideWidth(width);
  };
};
$('zoom-in').onclick = () => scene.zoomBy(1.25);
$('zoom-out').onclick = () => scene.zoomBy(1 / 1.25);
$('zoom-fit').onclick = () => scene.fit();
/** No such run: say so over an empty stage, with the way back to the list. */
let missing = run === ''; // on its way to the list
function gone(detail: string) {
  missing = true;
  document.body.classList.add('gone');
  document.querySelector('main')!.append(notice(t('smNoRun'), detail));
}
let send: (control: Control) => void = () => {};
const hud = new Hud(world, control => send(control), agent => select(agent));
// `&graph` opens the dependency graph, `&task=<id>` that task's evidence.
if (params.has('graph')) hud.openGraph();
if (params.get('task')) hud.showTask(params.get('task')!);
// `&tab=conversations` (or tasks, relations, timeline) opens that side tab.
if (params.get('tab')) document.querySelector<HTMLButtonElement>(`.tabs button[data-tab="${params.get('tab')}"]`)?.click();
let journal: Replay | null = null;
/** How far the ruler reaches: a finished run's last tick, or a live run's last expected one. */
const reach = (j: Replay) => (run === null ? Math.max(j.last, world.span * (world.hello?.config.max_days ?? 1) - 1) : j.last);
function ruler() {
  if (!journal || journal.last < 0) return;
  const total = reach(journal);
  drawRuler($('ruler'), journal.ledger, world.span, total);
  scrub.style.width = `${(journal.last / Math.max(1, total)) * 100}%`; // only what is recorded can be picked
  now();
}
/** The marker at the tick on screen, its clock flagged in highlighter. */
function now() {
  if (!journal || journal.last < 0) return;
  const at = Number(scrub.value) / Math.max(1, reach(journal)), mark = $('now');
  mark.hidden = false;
  mark.style.left = `${at * 100}%`;
  mark.dataset.side = at < 0.06 ? 'first' : at > 0.94 ? 'last' : '';
  mark.dataset.t = world.frame ? world.at(world.frame.tick) : '';
  // An hour the flag would half cover gives way to it.
  const reachPx = 18 + 4 * mark.dataset.t.length, width = $('day-line').clientWidth;
  for (const hour of $('ruler').querySelectorAll<HTMLElement>('.hour')) {
    hour.style.visibility = Math.abs(parseFloat(hour.style.left) / 100 - at) * width < reachPx ? 'hidden' : '';
  }
  scene.waiting = new Set([...world.tasks.values()].filter(x => x.lifecycle === 'review' && x.owner).map(x => x.owner!));
  scrub.setAttribute('aria-valuetext', world.frame ? world.when(world.frame.tick) : '');
}
scrub.onpointermove = e => {
  if (!journal) return;
  const box = $('day-line').getBoundingClientRect(), tip = $('day-tip');
  const index = Math.round(((e.clientX - box.left) / box.width) * Math.max(1, reach(journal)));
  tip.textContent = journal.ledger.describe(index, world.span, id => world.who(id));
  tip.hidden = !tip.textContent;
  tip.style.left = `${Math.max(90, Math.min(box.width - 90, e.clientX - box.left))}px`;
};
scrub.onpointerleave = () => { $('day-tip').hidden = true; };
const shown = (tick: number) => {
  scrub.value = String(tick);
  now();
  hud.changed();
};

// `?live=<id>` is a run conflict-server started: ask it where the run streams. A run that has
// ended opens as a replay instead.
const liveId = params.get('live');
let wsUrl = params.get('ws') ?? 'ws://127.0.0.1:8765';
if (liveId !== null) {
  // A run that is just starting is listed before it streams (port null): wait for its port.
  let found: { id: string; run: string; port: number | null } | undefined;
  for (let i = 0; i < 60; i++) {
    const runs: { id: string; run: string; port: number | null }[] = await (await fetch('/api/live')).json();
    found = runs.find(r => r.id === liveId);
    if (!found || found.port !== null) break;
    await new Promise(r => setTimeout(r, 500));
  }
  if (found) {
    wsUrl = `ws://127.0.0.1:${found.port}`;
    hud.runPath = found.run;
    toSummary(found.run, liveId);
    const stop = $('stop-run');
    stop.hidden = false;
    stop.onclick = async () => {
      if (confirm(t('stopConfirm'))) await fetch(`/api/live/${encodeURIComponent(liveId)}/stop`, { method: 'POST' });
    };
  } else {
    const { runs: rows }: { runs: { run: string }[] } = await (await fetch('/api/runs')).json();
    const done = rows.find(r => r.run.startsWith(`${liveId}/`));
    missing = true;
    if (done) location.replace(`/view.html?replay=${done.run}`); else gone(t('runGone'));
  }
}

if (missing) {
  // Nothing to connect to: the notice is the page, or the list is on its way.
} else if (run === null) {
  // Live: every message is journaled; World follows the newest tick until the viewer looks back.
  const timeline = journal = new Replay(world, shown);
  hud.ledger = timeline.ledger;
  let following = true;
  let drawing = false; // a burst of messages (the history on connecting) is one redraw
  const redraw = () => {
    if (drawing) return;
    drawing = true;
    requestAnimationFrame(() => { drawing = false; ruler(); });
  };
  const follow = (on: boolean) => {
    following = on;
    $('live').classList.toggle('on', on);
  };
  const socket = connect(wsUrl, message => {
    timeline.record(message);
    if (message.type === 'hello') {
      follow(true);
      select(null);
    }
    if (following || message.type === 'status' || message.type === 'error') world.apply(message);
    if (following) timeline.followed();
    scrub.max = String(Math.max(0, timeline.last));
    if (following) scrub.value = scrub.max;
    redraw();
    hud.changed();
  }, link => hud.link(link));
  // Engine controls stay with the engine; while looking back, inspect reads recorded replies.
  send = control => (!following && control.cmd === 'inspect' ? timeline.handle(control) : socket(control));
  const review = (index: number) => {
    if (index >= timeline.last) return goLive();
    follow(false);
    timeline.seek(index);
  };
  const goLive = () => {
    follow(true);
    timeline.seek(timeline.last);
  };
  scrub.oninput = () => review(Number(scrub.value));
  $('back').onclick = () => review((following ? timeline.last : timeline.tick) - 1);
  $('fwd').onclick = () => !following && review(timeline.tick + 1);
  $('live').onclick = goLive;
  $('live').hidden = false;
  scrub.hidden = $('back').hidden = $('fwd').hidden = false;
  follow(true);
} else {
  hud.link('replay');
  hud.runPath = run;
  const replay = await Replay.load(world, run, shown).catch((error: unknown) => {
    console.error(error);
    gone(t('runGone'));
  });
  if (replay) await play(run, replay);
}

async function play(run: string, replay: Replay) {
  toSummary(run);
  if (!world.people.size) {  // journals before 2026-11 name people only by id
    const found: { id: string; name: string; title: string | null }[] = await fetch(`/api/runs/${run}/people`)
      .then(r => (r.ok ? r.json() : [])).catch(() => []);
    for (const p of found) world.people.set(p.id, { name: p.name, title: p.title });
  }
  const seek = (index: number) => {
    replay.handle({ type: 'control', cmd: 'pause' }); // pausing repaints the slider: read it first
    replay.seek(index);
  };
  journal = replay;
  hud.ledger = replay.ledger;
  scrub.max = String(replay.last);
  ruler();
  if (!replay.ledger.any && !params.get('tab')) hud.openTab('tasks'); // nobody signs anything here
  scrub.oninput = () => seek(Number(scrub.value));
  $('back').onclick = () => seek(replay.tick - 1);
  $('fwd').onclick = () => seek(replay.tick + 1);
  scrub.hidden = $('back').hidden = $('fwd').hidden = false;
  send = control => replay.handle(control);
  select(null);
  if (params.get('tick')) seek(Number(params.get('tick'))); // `&tick=<n>` starts there
  if (params.get('interview')) { // `&interview=<agent>` opens an interview with them at that tick
    select(params.get('interview'));
    send({ type: 'control', cmd: 'inspect', agent: params.get('interview')! }); // their state first: the interview quotes it
    document.getElementById('inspect-interview')?.click();
  }
}

function select(agent: string | null) {
  scene.selected = agent;
  if (agent) showSide(true); // the inspect sheet lives in the panel
  hud.select(agent);
}
scene.onSelect = select;
if (!missing) {
  // Canvas labels measure their font once: wait for Pretendard so they are not sized by a fallback.
  await Promise.all(['500 11px', '600 11px', '400 10px', 'bold 8px'].map(f =>
    document.fonts.load(`${f} "Pretendard Variable"`).catch(() => []))); // offline: system font
  $('game').ondblclick = () => scene.fit();
  // The canvas is drawn at the screen's own pixel density and shown at 1/density. Drawn at CSS
  // size instead, a fitted map gives each art pixel less than one canvas pixel and one-pixel
  // outlines drop out in places.
  const holder = $('game'), density = Math.min(window.devicePixelRatio || 1, 3);
  const size = () => [Math.max(1, Math.round(holder.clientWidth * density)),
    Math.max(1, Math.round(holder.clientHeight * density))] as const;
  const game = new Phaser.Game({
    type: Phaser.AUTO,
    parent: 'game',
    transparent: true, // the page's soft wash shows around the map and through the glass
    // Keep the square pixel clusters crisp when the viewer zooms.
    pixelArt: true,
    antialias: false,
    scale: { mode: Phaser.Scale.NONE, width: size()[0], height: size()[1], zoom: 1 / density },
    scene,
  });
  new ResizeObserver(() => game.scale.resize(...size())).observe(holder);
}
