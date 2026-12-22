import Phaser from 'phaser';
import type { Frame, Hello } from './messages';
import type { World } from './world';
import { place } from './i18n';
import { props, Walkways, type Point, type TiledObject } from './walkways';

const ASSETS = '/assets/';
// Emoji text until the Twemoji sheet (plan §1-13); the engine sends labels, never glyphs.
const FACE: Record<string, string> = {
  neutral: '😐', pleased: '🙂', amused: '😄', surprised: '😮',
  tired: '😩', anxious: '😰', annoyed: '😒', angry: '😠',
};
// Engine action → character clip. Anything unlisted (rest, idle) stands idle.
const CLIP: Record<string, string> = {
  move: 'walk', work: 'sit', eat: 'sit',
  talk: 'talk', message: 'talk', chat: 'talk', report: 'talk',
  assign: 'talk', request: 'talk', approve: 'talk', reject: 'talk',
};
const WALK_SPEED = 120; // world px per second when ticks leave enough time
const TALK = 0xd9a12b;
const NOTE = 0x41a1cf;
// A dot over each head says what the agent is doing; walking needs none (the walk shows it).
const STATUS: Record<string, number> = {
  work: 0x41a1cf, help: 0x41a1cf,
  talk: TALK, chat: TALK, message: TALK, report: TALK, gossip: TALK, ask_help: TALK,
  approve: 0x282834, reject: 0x282834, assign: 0x282834, request: 0x282834, evaluate: 0x282834,
  eat: 0x3f7f5a, rest: 0xb4b8b4, idle: 0xb4b8b4,
};
// Calm faces are the norm in an office; only the others are worth a glyph over the head.
const CALM = new Set(['neutral', 'pleased', 'amused']);
const GATHER_MAX = 5; // larger talks keep their seats
const BUBBLES_KEPT = 3; // speech bubbles left on screen within one tick
const NAMES_FOR = 12; // a run this small shows every name once the desks are a name apart
const NAMES_FROM_ZOOM = 1.25; // closer than this every name shows; farther, only the ones in focus
interface CharacterManifest {
  animations: Record<string, { frames: string[]; durations: number[] }>;
  characters: { id: string; image: string; atlas: string; displayHeight: number;
    data: { frames: Record<string, { sourceSize: { h: number } }> } }[];
}
interface Actor {
  sprite: Phaser.GameObjects.Sprite;
  shade: Phaser.GameObjects.Image; // the patch of shadow at the feet
  face: Tag;
  name: Tag;
  bubble: HTMLDivElement;
  action: string;
  target: Point | null; // where the latest frame puts the agent
  clip: string; // what to play once there
  walk: Phaser.Tweens.Tween | null;
}

/**
 * A label pinned to a world point but drawn by the browser, not the canvas: the canvas's
 * pixel-art sampling breaks thin glyph strokes, so names stay HTML text at their CSS size and
 * stay sharp at any zoom.
 */
class Tag {
  readonly el = document.createElement('div');
  x = 0;
  y = 0;
  dx = 0; // screen-pixel nudge after placing
  dy = 0;
  fit = 0; // world pixels it may span: a room's label drops its count there, a corner's is left out; 0: any
  constructor(parent: HTMLElement, cls: string, text: string, private anchor: [number, number]) {
    this.el.className = `tag ${cls}`;
    this.el.textContent = text;
    this.el.style.visibility = 'hidden'; // until first placed: never a pile in the corner
    parent.append(this.el);
  }
  get alpha() { return Number(this.el.style.opacity || 1); }
  set alpha(v: number) { this.el.style.opacity = String(v); }
  setText(text: string) {
    if (this.el.textContent !== text) this.el.textContent = text;
    return this;
  }
  setPosition(x: number, y: number) {
    this.x = x;
    this.y = y;
    return this;
  }
  setVisible(on: boolean) {
    this.el.hidden = !on;
    return this;
  }
  place(cam: Phaser.Cameras.Scene2D.Camera) {
    if (this.el.hidden) return;
    const k = cam.zoom * cam.scene.scale.zoom; // CSS pixels per world pixel
    const sx = Math.round((this.x - cam.worldView.x) * k + this.dx);
    const sy = Math.round((this.y - cam.worldView.y) * k + this.dy);
    const [ax, ay] = this.anchor;
    this.el.style.transform = `translate(${sx}px, ${sy}px) translate(${-ax * 100}%, ${-ay * 100}%)`;
    if (this.fit) this.el.style.maxWidth = `${Math.floor(this.fit * k)}px`;
    this.el.style.visibility = this.el.classList.contains('zone') && this.el.scrollWidth > this.el.clientWidth ? 'hidden' : '';
  }
  destroy() { this.el.remove(); }
}

/** Draws the office from hello.map_data and follows World's latest frame. */
export class OfficeScene extends Phaser.Scene {
  onSelect: (agent: string) => void = () => {};
  selected: string | null = null;
  /** Every name shows, however many people there are (the presentation view). */
  allNames = false;
  /** People with something waiting for approval: a dashed ring beside their name. */
  waiting = new Set<string>();
  /** The bar's bottom edge in CSS pixels: speech bubbles stay below it. */
  top = 64;
  /** The line being said now, for the caption; null when a tick has none. */
  onLine: (who: string | null, text: string) => void = () => {};
  private built: Hello | null = null;
  private shown: Frame | null = null;
  private ready = false;
  private eventCursor = 0;
  private seenEvents: unknown[] | null = null; // World replaces its list on hello (reconnect, replay jump)
  private actors = new Map<string, Actor>();
  private rooms = new Map<string, Tag>();
  private labels: Tag[] = []; // room and zone names, kept at one screen size
  private tags: HTMLElement;
  private hovered: string | null = null;
  private mapObjects: Phaser.GameObjects.GameObject[] = [];
  private links!: Phaser.GameObjects.Graphics;
  private marks!: Phaser.GameObjects.Graphics; // on the floor, under the characters
  private notes: Phaser.GameObjects.Text[] = []; // this tick's envelopes in flight
  private lineTimers: Phaser.Time.TimerEvent[] = [];
  private areas = new Map<string, { x: number; y: number; width: number; height: number }>();
  private manifest!: CharacterManifest;
  private size = { w: 960, h: 640 };
  fitted = true; // false once the viewer zooms or pans; resize then leaves the view alone
  /** Screen margins covered by floating panels; fitting centres the map in what is left. */
  insets = () => ({ top: 0, right: 0, bottom: 0, left: 0 });
  private walkways!: Walkways;
  private tickMs = 1000; // smoothed time between consecutive live frames
  private frameAt = 0;

  constructor(private world: World, private bubbles: HTMLElement) {
    super('office');
    this.tags = document.createElement('div');
    this.tags.id = 'tags';
    bubbles.before(this.tags); // under the speech bubbles
  }

  preload() {
    this.load.json('characters', ASSETS + 'characters-v5/manifest.json');
    this.load.atlas('furniture', ASSETS + 'office-v3/furniture.png', ASSETS + 'office-v3/furniture.atlas.json');
    this.load.atlas('floors', ASSETS + 'office-v3/floors.png', ASSETS + 'office-v3/floors.atlas.json');
    // Seen from the visitor side: the worker sits behind it facing us (front-facing sprites).
    this.load.atlas('desk-rear', ASSETS + 'office-v3/desk-rear.png', ASSETS + 'office-v3/desk-rear.atlas.json');
  }

  create() {
    this.manifest = this.cache.json.get('characters');
    this.links = this.add.graphics().setDepth(1e6);
    this.marks = this.add.graphics().setDepth(1);
    this.scale.on('resize', () => this.fitted && this.fit());
    this.input.on('wheel', (pointer: Phaser.Input.Pointer, _: unknown, __: number, dy: number) => {
      this.zoomAt(pointer.x, pointer.y, dy > 0 ? 1 / 1.15 : 1.15);
    });
    this.input.on('pointermove', (pointer: Phaser.Input.Pointer) => {
      if (!pointer.isDown) return;
      const cam = this.cameras.main;
      cam.scrollX -= (pointer.x - pointer.prevPosition.x) / cam.zoom;
      cam.scrollY -= (pointer.y - pointer.prevPosition.y) / cam.zoom;
      this.fitted = false;
    });
  }

  update() {
    const hello = this.world.hello;
    if (hello && hello !== this.built) this.build(hello);
    if (!this.ready) return;
    const frame = this.world.frame;
    if (frame && frame !== this.shown) this.show(frame);
    this.floatOutcomes();
    this.follow();
  }

  private build(hello: Hello) {
    this.built = hello;
    this.ready = false;
    this.shown = null;
    for (const o of this.mapObjects) o.destroy();
    this.mapObjects = [];
    for (const actor of this.actors.values()) {
      actor.walk?.remove();
      actor.sprite.destroy(); actor.shade.destroy(); actor.face.destroy(); actor.name.destroy(); actor.bubble.remove();
    }
    this.actors.clear();
    this.rooms.clear();
    for (const label of this.labels) label.destroy();
    this.labels = [];
    this.drawMap(hello.map_data);
    this.walkways = new Walkways(hello.map_data);
    // Only the appearances this run uses are loaded.
    for (const agent of hello.agents) {
      const c = this.character(agent.sprite);
      if (!this.textures.exists(c.id)) this.load.atlas(c.id, ASSETS + 'characters-v5/' + c.image, ASSETS + 'characters-v5/' + c.atlas);
    }
    this.load.once(Phaser.Loader.Events.COMPLETE, () => {
      if (hello !== this.built) return;
      for (const agent of hello.agents) this.addActor(agent.id, agent.display_name || this.world.who(agent.id), agent.sprite);
      this.ready = true;
    });
    this.load.start();
  }

  private drawMap(map: Record<string, unknown>) {
    const tile = map.tilewidth as number;
    this.size = { w: (map.width as number) * tile, h: (map.height as number) * tile };
    const add = <T extends Phaser.GameObjects.GameObject>(o: T) => (this.mapObjects.push(o), o);
    // Floor tiles are drawn at world size and start from the map origin, not from each area's
    // corner: the corridor and the door openings cut into it then share one unbroken pattern.
    const floor = (o: TiledObject, frame: string, depth: number) =>
      this.add.tileSprite(o.x, o.y, o.width, o.height, 'floors', frame)
        .setOrigin(0).setTilePosition(o.x, o.y).setDepth(depth);
    add(this.add.rectangle(0, 0, this.size.w, this.size.h, 0xe4e6e0).setOrigin(0).setDepth(-3));
    for (const layer of map.layers as { objects?: TiledObject[] }[]) {
      for (const o of layer.objects ?? []) {
        const p = props(o);
        if (typeof p.place_id === 'string') {
          add(floor(o, (p.floor as string) ?? 'oak', -2));
          add(this.add.rectangle(o.x, o.y, o.width, o.height).setOrigin(0).setStrokeStyle(3, 0x5b5f58).setDepth(-1));
          const label = new Tag(this.tags, 'room', place(o.name), [0, 0]).setPosition(o.x + 6, o.y + 6);
          label.fit = o.width - 6;
          this.labels.push(label);
          this.rooms.set(p.place_id, label);
          this.areas.set(p.place_id, o);
        } else if (typeof p.zone === 'string') {
          // A department's corner of a room: a low partition around it and its name.
          add(this.add.rectangle(o.x, o.y, o.width, o.height).setOrigin(0)
            .setStrokeStyle(3, 0xb8bcc6, 0.9).setDepth(-1.5));
          const label = new Tag(this.tags, 'zone', place(p.zone), [0, 1]).setPosition(o.x + 4, o.y + o.height - 4);
          label.fit = o.width - 8;
          this.labels.push(label);
        } else if (p.walkway === 'corridor') {
          add(floor(o, 'stone', -2));
        } else if (p.walkway === 'door') {
          // Drawn over the walls: the opening is where the wall is missing.
          add(floor(o, 'stone', -0.5));
        } else if (typeof p.frame === 'string') {
          // Depth by bottom edge: characters sort in front of or behind furniture by foot y.
          // A frame is in the furniture sheet or is a standalone atlas of the same name.
          const sheet = this.textures.get('furniture').has(p.frame) ? 'furniture' : p.frame;
          add(this.add.image(o.x, o.y, sheet, p.frame).setOrigin(0).setDisplaySize(o.width, o.height)
            .setDepth(o.y + o.height));
          // A patch of shade where it meets the floor (a door stands in its wall, not on the floor).
          if (p.frame !== 'door') {
            add(this.add.image(o.x + o.width / 2, o.y + o.height - 2, 'furniture', 'shadow')
              .setDisplaySize(o.width + 4, Math.min(12, 5 + o.width / 10)).setDepth(0));
          }
        }
      }
    }
    this.fit();
  }

  private character(id: string) {
    const c = this.manifest.characters.find(entry => entry.id === id);
    if (!c) throw new Error(`Unknown character: ${id}`);
    return c;
  }

  private addActor(id: string, label: string, appearance: string) {
    const c = this.character(appearance);
    for (const [motion, clip] of Object.entries(this.manifest.animations)) {
      const key = `${c.id}:${motion}`;
      if (this.anims.exists(key)) continue;
      this.anims.create({
        key, repeat: -1,
        frames: clip.frames.map((frame, i) => ({ key: c.id, frame, duration: clip.durations[i] })),
      });
    }
    const sprite = this.add.sprite(-100, -100, c.id, 'idle-0').setOrigin(0.5, 1)
      .setScale(c.displayHeight / c.data.frames['idle-0'].sourceSize.h)
      .setInteractive({ useHandCursor: true });
    sprite.on('pointerdown', () => this.onSelect(id));
    sprite.on('pointerover', () => { this.hovered = id; });
    sprite.on('pointerout', () => { if (this.hovered === id) this.hovered = null; });
    const shade = this.add.image(-100, -100, 'furniture', 'shadow').setDisplaySize(24, 8).setDepth(0.5);
    const face = new Tag(this.tags, 'face', '', [0, 0.5]);
    face.dx = 5;
    const name = new Tag(this.tags, 'name', label, [0.5, 0]);
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.hidden = true;
    this.bubbles.append(bubble);
    this.actors.set(id, { sprite, shade, face, name, bubble, action: 'idle', target: null, clip: `${c.id}:idle`, walk: null });
  }

  private show(frame: Frame) {
    // Live ticks walk; a history burst, a skipped stretch or a reconnect snaps to the state.
    const live = this.shown !== null && frame.tick - this.shown.tick <= 2;
    const now = this.time.now;
    if (live && frame.tick === this.shown!.tick + 1) this.tickMs = 0.7 * this.tickMs + 0.3 * (now - this.frameAt);
    this.frameAt = now;
    this.shown = frame;
    const gather = this.gatherings(frame);
    for (const a of frame.agents) {
      const actor = this.actors.get(a.id);
      if (!actor) continue;
      actor.clip = `${actor.sprite.texture.key}:${CLIP[a.action] ?? 'idle'}`;
      actor.action = a.action;
      const spot = gather.get(a.id) ?? { x: a.x, y: a.y };
      const moved = !actor.target || actor.target.x !== spot.x || actor.target.y !== spot.y;
      actor.target = spot;
      // Gone home early: a faint figure in the lobby; otherwise visible until closing.
      if (a.action === 'leave') this.fade(actor, 0.25);
      else if (frame.phase !== 'closing') this.fade(actor, 1);
      if (moved && live) this.walk(actor);
      else if (moved) this.arrive(actor);
      else if (!actor.walk) {
        actor.sprite.play(actor.clip, true);
        if (frame.phase === 'closing') this.fade(actor, 0);
      }
      actor.face.setText(CALM.has(a.expression) ? '' : (FACE[a.expression] ?? a.expression));
      if (!frame.lines) {
        // Journals from before `lines`: each speaker's last utterance only.
        const note = a.action === 'message' || a.action === 'report';
        this.say(actor, a.bubble && note && a.target ? `✉ → ${this.world.who(a.target)}: ${a.bubble}` : a.bubble, note);
      } else {
        this.say(actor, undefined, false);
      }
    }
    this.sendNotes(frame);
    this.playLines(frame);
    for (const [room, label] of this.rooms) {
      const resource = this.world.resources.get(room);
      label.el.dataset.count = resource ? ` · ${resource.holders.length}/${resource.capacity}` : ''; // style.css writes it
      label.el.classList.toggle('full', !!resource && resource.holders.length >= resource.capacity);
    }
  }

  private say(actor: Actor, text: string | undefined, note: boolean) {
    // The text sits in its own span: line clamping on the padded bubble lets a third line peek.
    const span = document.createElement('span');
    span.className = 'text';
    span.textContent = text ?? '';
    actor.bubble.replaceChildren(span);
    actor.bubble.title = text ?? ''; // the bubble shows two lines; the whole text on hover
    actor.bubble.classList.toggle('note', note);
    actor.bubble.hidden = !text;
  }

  /** Utterances appear in the order they were said, spread over the tick; the current speaker's
   * bubble is highlighted and earlier ones dim. DM threads are `dm:<a>:<b>:<n>`. */
  private playLines(frame: Frame) {
    for (const timer of this.lineTimers) timer.remove();
    this.lineTimers = [];
    for (const actor of this.actors.values()) actor.bubble.classList.remove('speaking');
    const lines = frame.lines ?? [];
    if (!lines.length) this.onLine(null, '');
    const gap = Phaser.Math.Clamp((this.tickMs * 0.85) / Math.max(1, lines.length), 150, 2500);
    let recent: Actor[] = [];
    lines.forEach((line, i) => {
      this.lineTimers.push(this.time.delayedCall(i * gap, () => {
        const actor = this.actors.get(line.speaker);
        if (!actor) return;
        const [kind, a, b] = line.session.split(':');
        const dm = kind === 'dm', to = dm ? this.world.who(line.speaker === a ? b : a) : '';
        this.say(actor, dm ? `✉ → ${to}: ${line.text}` : line.text, dm);
        this.onLine(dm ? `${this.world.who(line.speaker)} ✉ → ${to}` : this.world.who(line.speaker), line.text);
        for (const other of this.actors.values()) other.bubble.classList.toggle('speaking', other === actor);
        // Only the last few speakers keep a bubble, so a table-wide talk does not stack a wall.
        recent = [...recent.filter(r => r !== actor), actor];
        while (recent.length > BUBBLES_KEPT) this.say(recent.shift()!, undefined, false);
      }));
    });
  }

  /** Talk members leave their seats and stand in a ring around the group's centre, in-room. A
   * table-wide conversation (more than GATHER_MAX people) stays seated: a ring of twenty is a heap. */
  private gatherings(frame: Frame) {
    const spots = new Map<string, Point>();
    const at = new Map(frame.agents.map(a => [a.id, a]));
    for (const session of frame.sessions) {
      if (session.kind !== 'talk') continue;
      const members = session.participants.map(p => at.get(p)).filter(a => a !== undefined);
      if (members.length < 2 || members.length > GATHER_MAX) continue;
      const cx = members.reduce((s, a) => s + a.x, 0) / members.length;
      const cy = members.reduce((s, a) => s + a.y, 0) / members.length;
      const room = this.areas.get(members[0].place);
      const r = 14 + 5 * members.length;
      members.forEach((a, i) => {
        const angle = (i / members.length) * Math.PI * 2 + Math.PI / 2;
        let x = cx + Math.cos(angle) * r, y = cy + Math.sin(angle) * r * 0.6;
        if (room) {
          x = Phaser.Math.Clamp(x, room.x + 12, room.x + room.width - 12);
          y = Phaser.Math.Clamp(y, room.y + 44, room.y + room.height - 4);
        }
        spots.set(a.id, { x, y });
      });
    }
    return spots;
  }

  /** An envelope flies from sender to recipient for each message or report this tick. */
  private sendNotes(frame: Frame) {
    for (const n of this.notes) n.destroy();
    this.notes = [];
    for (const a of frame.agents) {
      const from = this.actors.get(a.id), to = a.target && this.actors.get(a.target);
      if ((a.action !== 'message' && a.action !== 'report') || !from || !to) continue;
      const icon = this.add.text(from.sprite.x, from.sprite.y - 30, '✉', { fontSize: '12px' })
        .setOrigin(0.5).setResolution(4).setDepth(1e6);
      this.notes.push(icon);
      // Both ends are read every frame: sender and recipient may be walking this very tick.
      this.tweens.addCounter({
        from: 0, to: 1, duration: Math.max(400, this.tickMs * 0.7), ease: 'Sine.easeInOut',
        onUpdate: tween => {
          const t = tween.getValue() ?? 0;
          if (icon.active) icon.setPosition(
            from.sprite.x + (to.sprite.x - from.sprite.x) * t,
            from.sprite.y - 30 + (to.sprite.y - from.sprite.y) * t,
          );
        },
        onComplete: () => icon.destroy(),
      });
    }
  }

  /** Walks the route at constant speed, fast enough to arrive before the next tick is due. */
  private walk(actor: Actor) {
    actor.walk?.remove();
    const { sprite } = actor;
    const path = this.walkways.route({ x: sprite.x, y: sprite.y }, actor.target!);
    const legs = path.slice(1).map((p, i) => Math.hypot(p.x - path[i].x, p.y - path[i].y));
    const total = legs.reduce((a, b) => a + b, 0);
    if (total === 0) return this.arrive(actor);
    const duration = Math.min((total / WALK_SPEED) * 1000, Math.max(150, this.tickMs * 0.85));
    sprite.play(`${sprite.texture.key}:walk`, true);
    actor.walk = this.tweens.addCounter({
      from: 0, to: total, duration,
      onUpdate: tween => {
        let d = tween.getValue() ?? 0, i = 0;
        while (i < legs.length - 1 && d > legs[i]) d -= legs[i++];
        const t = legs[i] ? Math.min(1, d / legs[i]) : 1;
        sprite.setPosition(path[i].x + (path[i + 1].x - path[i].x) * t, path[i].y + (path[i + 1].y - path[i].y) * t);
      },
      onComplete: () => this.arrive(actor),
    });
  }

  private arrive(actor: Actor) {
    actor.walk?.remove();
    actor.walk = null;
    actor.sprite.setPosition(actor.target!.x, actor.target!.y).play(actor.clip, true);
    if (this.shown?.phase === 'closing') this.fade(actor, 0); // gone home through the lobby
  }

  /** Off duty is invisible: after the closing tick people fade out, and fade in on arrival. */
  private fade(actor: Actor, alpha: number) {
    const parts: { alpha: number }[] = [actor.sprite, actor.face, actor.name];
    if (parts.every(p => p.alpha === alpha)) return;
    this.tweens.killTweensOf(parts);
    this.tweens.add({ targets: parts, alpha, duration: 600 });
  }

  /** Relation changes float over the judging agent, only for the tick on screen. */
  private floatOutcomes() {
    const events = this.world.events;
    if (events !== this.seenEvents) {
      this.seenEvents = events;
      this.eventCursor = events.length; // a rebuilt history is not news
    }
    for (; this.eventCursor < events.length; this.eventCursor++) {
      const e = events[this.eventCursor];
      const delta = Number(e.payload.relation_delta ?? 0);
      if (e.kind !== 'outcome' || !delta || e.tick !== this.shown?.tick) continue;
      const a = this.actors.get(String(e.payload.a));
      if (!a) continue;
      const text = this.add.text(a.sprite.x, a.sprite.y - 56, `→${this.world.who(String(e.payload.b))} ${delta > 0 ? '+' : ''}${delta.toFixed(2)}`, {
        fontFamily: '"Pretendard Variable", Pretendard, system-ui, sans-serif', fontSize: '8px', fontStyle: 'bold',
        color: delta > 0 ? '#3f7f5a' : '#b5483b', stroke: '#ffffff', strokeThickness: 2,
      }).setOrigin(0.5, 1).setResolution(4).setDepth(1e6);
      this.tweens.add({ targets: text, y: text.y - 18, alpha: 0, duration: 2500, onComplete: () => text.destroy() });
    }
  }

  private follow() {
    const cam = this.cameras.main;
    const px = this.density / cam.zoom; // one CSS pixel in world units: labels and strokes keep their size
    const css = cam.zoom / this.density; // CSS pixels per world pixel
    this.links.clear();
    this.marks.clear();
    for (const label of this.labels) label.place(cam);
    // Talk: a soft floor ring under the group. Message: a dashed line to the recipient.
    for (const session of this.shown?.sessions ?? []) {
      const members = session.participants.map(p => this.actors.get(p)).filter(a => a !== undefined);
      if (members.length < 2) continue;
      // Talk, meeting and private sessions gather people; a message thread links two of them.
      if (session.kind === 'message' || session.id.startsWith('dm:')) {
        const [a, b] = members;
        this.dashed(a.sprite.x, a.sprite.y - 22, b.sprite.x, b.sprite.y - 22, NOTE);
        continue;
      }
      if (members.length > GATHER_MAX) {
        // Seated table-wide talk: a soft rounded patch under everyone taking part.
        const xs = members.map(m => m.sprite.x), ys = members.map(m => m.sprite.y);
        const [x0, y0] = [Math.min(...xs) - 18, Math.min(...ys) - 30], [x1, y1] = [Math.max(...xs) + 18, Math.max(...ys) + 10];
        this.marks.fillStyle(TALK, 0.1).fillRoundedRect(x0, y0, x1 - x0, y1 - y0, 18);
        this.marks.lineStyle(2 * px, TALK, 0.6).strokeRoundedRect(x0, y0, x1 - x0, y1 - y0, 18);
        continue;
      }
      const cx = members.reduce((s, a) => s + a.sprite.x, 0) / members.length;
      const cy = members.reduce((s, a) => s + a.sprite.y, 0) / members.length;
      const r = 20 + 5 * members.length;
      this.marks.fillStyle(TALK, 0.14).fillEllipse(cx, cy, r * 2.4, r * 1.3);
      this.marks.lineStyle(2 * px, TALK, 0.75).strokeEllipse(cx, cy, r * 2.4, r * 1.3);
    }
    for (const a of this.shown?.agents ?? []) {
      const from = this.actors.get(a.id), to = a.target && this.actors.get(a.target);
      if ((a.action !== 'message' && a.action !== 'report') || !from || !to) continue;
      this.dashed(from.sprite.x, from.sprite.y - 22, to.sprite.x, to.sprite.y - 22, NOTE);
    }
    // Neighbours' bubbles stack upward instead of overlapping: each rises above those to its left.
    const lift = new Map<number, number>();
    const free = this.scale.width / this.density - this.insets().right; // left of the panel
    const byX = [...this.actors].sort(([, a], [, b]) => a.sprite.x - b.sprite.x);
    for (const [, { sprite, bubble }] of byX) {
      if (bubble.hidden) continue;
      const row = Math.round(sprite.y);
      // Kept whole on screen: never past the sides, never under the panel or the bar.
      const half = bubble.offsetWidth / 2 + 8;
      const x = Phaser.Math.Clamp((sprite.x - cam.worldView.x) * css, half, free + 8 - half);
      const y = Math.max((sprite.y - 54 - cam.worldView.y) * css - (lift.get(row) ?? 0), this.top + bubble.offsetHeight + 4);
      bubble.style.transform = `translate(${x}px, ${y}px) translate(-50%, -100%)`;
      lift.set(row, (lift.get(row) ?? 0) + bubble.offsetHeight + 4);
    }
    // On a phone's map no name fits, whatever the view.
    const close = css >= (this.allNames ? 0.35 : this.actors.size <= NAMES_FOR ? 0.42 : NAMES_FROM_ZOOM);
    const taken: { left: number; right: number; top: number; bottom: number }[] = [];
    for (const [id, { sprite, shade, face, name, bubble, action, walk }] of byX) {
      sprite.setDepth(sprite.y);
      shade.setPosition(sprite.x, sprite.y - 1).setAlpha(sprite.alpha);
      // Labels stay above furniture so seated agents behind a desk remain identifiable.
      const head = sprite.y - 42;
      const colour = STATUS[action];
      if (colour !== undefined && sprite.alpha > 0.5) {
        this.links.fillStyle(0xffffff, 1).fillCircle(sprite.x, head, 4.5 * px);
        this.links.fillStyle(colour, 1).fillCircle(sprite.x, head, 3.2 * px);
      }
      // The feeling sits right of the status dot: one small badge over the head.
      face.setPosition(sprite.x, head).place(cam);
      face.el.style.zIndex = String(Math.round(sprite.y));
      // Far out, twenty names would bury the room: only the selected, hovered or speaking show.
      const named = close || id === this.selected || id === this.hovered || !bubble.hidden;
      name.el.style.zIndex = String(Math.round(sprite.y));
      name.el.classList.toggle('speaking', bubble.classList.contains('speaking'));
      name.el.classList.toggle('wait', this.waiting.has(id));
      name.setPosition(sprite.x, sprite.y + 2).setVisible(named);
      name.dy = 0;
      if (named && !walk) { // people side by side: a name steps down rather than cover the one to its left
        const w = name.el.offsetWidth, h = name.el.offsetHeight, left = sprite.x * css - w / 2, y = name.y * css;
        const under = () => taken.find(o => left < o.right && left + w > o.left && y + name.dy < o.bottom && y + name.dy + h > o.top);
        for (let o = under(); o; o = under()) name.dy = o.bottom - y + 1; // + 1: rounding must not leave it under the same one forever
        taken.push({ left, right: left + w, top: y + name.dy, bottom: y + name.dy + h });
      }
      name.place(cam);
      if (id === this.selected) {
        this.links.lineStyle(2.5 * px, 0x282834, 0.9).strokeEllipse(sprite.x, sprite.y, 28, 9);
      }
    }
  }

  private dashed(x1: number, y1: number, x2: number, y2: number, colour: number) {
    const length = Math.hypot(x2 - x1, y2 - y1), steps = Math.floor(length / 6);
    this.links.lineStyle(2 * this.density / this.cameras.main.zoom, colour, 0.9);
    for (let i = 0; i < steps; i += 2) {
      const a = i / steps, b = Math.min(1, (i + 1) / steps);
      this.links.lineBetween(x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b);
    }
  }

  /** Canvas pixels per CSS pixel: the canvas is drawn at the screen's own pixel density. */
  private get density() { return 1 / this.scale.zoom; }

  /** `insets` in canvas pixels. */
  private margins() {
    const { top, right, bottom, left } = this.insets(), d = this.density;
    return { top: top * d, right: right * d, bottom: bottom * d, left: left * d };
  }

  private fitZoom() {
    const { top, right, bottom, left } = this.margins();
    const w = Math.max(this.scale.width - left - right, 100), h = Math.max(this.scale.height - top - bottom, 100);
    return Math.min(w / this.size.w, h / this.size.h) * 0.96;
  }

  fit() {
    const cam = this.cameras.main;
    const zoom = this.fitZoom();
    const { top, right, bottom, left } = this.margins();
    cam.setZoom(zoom);
    // The camera centres the screen; shift so the map's centre lands in the uncovered area.
    cam.centerOn(this.size.w / 2 + (right - left) / 2 / zoom, this.size.h / 2 + (bottom - top) / 2 / zoom);
    this.fitted = true;
  }

  /**
   * The panel changed the uncovered area (its right edge was `oldRight`): ease the view along with
   * it. A fitted view re-fits; a zoomed one keeps the same spot in the middle of the free area.
   */
  reframe(oldRight: number, ms: number) {
    const cam = this.cameras.main;
    if (!cam) return;
    const { top, right, bottom, left } = this.margins();
    oldRight *= this.density;
    let zoom = cam.zoom, x: number, y: number;
    if (this.fitted) {
      zoom = this.fitZoom();
      x = this.size.w / 2 + (right - left) / 2 / zoom;
      y = this.size.h / 2 + (bottom - top) / 2 / zoom;
    } else {
      x = cam.midPoint.x + (right - oldRight) / 2 / zoom;
      y = cam.midPoint.y;
    }
    cam.zoomTo(zoom, ms, 'Sine.easeInOut', true);
    cam.pan(x, y, ms, 'Sine.easeInOut', true);
  }

  /** Zoom buttons: zoom about the centre of the part of the map the panels leave uncovered. */
  zoomBy(factor: number) {
    const { top, right, bottom, left } = this.margins();
    this.zoomAt((left + this.scale.width - right) / 2, (top + this.scale.height - bottom) / 2, factor);
  }

  /** Zooms keeping the world point under the cursor fixed (the camera zooms about its centre). */
  private zoomAt(x: number, y: number, factor: number) {
    const cam = this.cameras.main;
    const zoom = Phaser.Math.Clamp(cam.zoom * factor, this.fitZoom() * 0.5, 8 * this.density);
    const cx = cam.width / 2, cy = cam.height / 2;
    const wx = cam.scrollX + cx + (x - cx) / cam.zoom, wy = cam.scrollY + cy + (y - cy) / cam.zoom;
    cam.setZoom(zoom);
    cam.setScroll(wx - cx - (x - cx) / zoom, wy - cy - (y - cy) / zoom);
    this.fitted = false;
  }
}
