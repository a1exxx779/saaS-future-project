/**
 * Where everything stands in the 3D view, as plain numbers: no drawing, no page. `buildFleet` is the map of all
 * clusters, `buildCluster` one of them opened. scene.ts draws what they answer.
 */
import type { ClusterHealth } from '../utils/clusterHealth';
import type { ClusterContents, MapCluster, MapNamespace, MapNode, MapWorkload } from '../utils/fleetMap';

export type Colour = [number, number, number];
/** The colours, from the design tokens: one for each health, and one for everything that has none. */
export type Tones = Record<ClusterHealth | 'line', Colour>;

/** What can be pointed at. */
export type ThingInfo =
  | { kind: 'cluster'; cluster: MapCluster }
  | { kind: 'node'; node: MapNode }
  | { kind: 'namespace'; namespace: MapNamespace }
  | { kind: 'workload'; workload: MapWorkload; namespace: string };
/** Its box: x and z are the middle, y the bottom; w and d are half the width and depth. */
export type Thing = ThingInfo & { key: string; x: number; y: number; z: number; w: number; h: number; d: number };

export interface Label {
  text: string;
  note: string;
  /** Its frame's colour; empty for a neutral one. */
  tone: ClusterHealth | '';
  /** With the mark of its health in front. */
  marked: boolean;
  x: number;
  y: number;
  z: number;
  /** 0 is shown first where there isn't room for all. */
  rank: number;
}

/** What to draw. The lists hold one entry after the other, each with this many numbers. */
export interface Drawing {
  hex: number[];
  box: number[];
  glow: number[];
  line: number[];
  things: Thing[];
  labels: Label[];
  /** How far the furthest piece is from the middle. */
  radius: number;
  /** Something in it needs a look, so it pulses. */
  pulsing: boolean;
}
export const SOLID_SIZE = 20;
export const GLOW_SIZE = 12;
export const LINE_SIZE = 12;

const TURN = Math.PI * 2;
/** How far apart the clusters stand on the map. */
export const STEP = 27;
/** How many columns of blocks and how many node tiles a cluster shows there at most. */
const COLUMNS = 61;
const NODES_SHOWN = 36;
/** Blocks drawn for one opened cluster at most. */
const MOST_BLOCKS = 6000;
const STEEL: Colour = [0.0065, 0.0105, 0.02];
const STEEL_LIGHT: Colour = [0.022, 0.034, 0.06];
const DARK: Colour = [0.004, 0.006, 0.012];

const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const scaled = (c: Colour, by: number): Colour => [c[0] * by, c[1] * by, c[2] * by];
const sumOf = <T>(items: readonly T[], value: (item: T) => number) => items.reduce((sum, item) => sum + value(item), 0);
/** A number from 0 to 1 that is always the same for the same text. */
const hash = (text: string | number) => {
  let h = 7;
  for (const c of String(text)) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return h / 4294967296;
};

/** Six-sided cells from the middle outwards. The place depends only on the order of the list, never on health. */
export function cell(index: number, step: number): [number, number] {
  if (index === 0) return [0, 0];
  let ring = 1;
  while (index > 3 * ring * (ring + 1)) ring++;
  const along = index - 3 * ring * (ring - 1) - 1;
  const side = Math.floor(along / ring);
  const k = along - side * ring;
  const corners = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]];
  const from = corners[side];
  const to = corners[(side + 1) % 6];
  const q = from[0] * (ring - k) + to[0] * k;
  const r = from[1] * (ring - k) + to[1] * k;
  return [step * (q + r / 2), (step * r * Math.sqrt(3)) / 2];
}

interface SolidOptions {
  turn?: number;
  colour?: Colour;
  /** The light of its edges, its faces, and its window slits. */
  light?: Colour;
  edge?: number;
  fill?: number;
  windows?: number;
  pulse?: boolean;
  /** From 0 to 1: when it rises while its cluster opens. */
  delay?: number;
  thing?: number;
}

class Builder implements Drawing {
  hex: number[] = [];
  box: number[] = [];
  glow: number[] = [];
  line: number[] = [];
  things: Thing[] = [];
  labels: Label[] = [];
  radius = 0;
  pulsing = false;

  constructor(private readonly tones: Tones) {}

  solid(shape: 'hex' | 'box', [x, y, z]: Colour, [w, h, d]: Colour, options: SolidOptions = {}) {
    const { turn = 0, colour = STEEL, light = this.tones.line, edge = 0, fill = 0, windows = 0, pulse = false, delay = 0, thing = -1 } = options;
    this[shape].push(x, y, z, turn, w, h, d, delay, ...colour, edge, ...light, fill, windows, thing, pulse ? 1 : 0, hash(x + z) * 6);
    this.pulsing ||= pulse;
  }

  private shine(kind: 0 | 1 | 2, [x, y, z]: Colour, w: number, h: number, colour: Colour, strength: number, thing: number) {
    this.glow.push(x, y, z, kind, w, h, 0, thing, ...colour, strength);
  }

  spark(at: Colour, size: number, colour: Colour, strength: number, thing = -1) { this.shine(0, at, size, 0, colour, strength, thing); }

  beam(at: Colour, width: number, height: number, colour: Colour, strength: number, thing = -1) { this.shine(1, at, width, height, colour, strength, thing); }

  floorLight(at: Colour, size: number, colour: Colour, strength: number, thing = -1) { this.shine(2, at, size, size, colour, strength, thing); }

  /** An arc from one place to another. */
  arc(from: Colour, to: Colour, colour: Colour) {
    const parts = 26;
    const lift = 3.5 + Math.hypot(to[0] - from[0], to[2] - from[2]) * 0.28;
    let last: number[] | null = null;
    for (let i = 0; i <= parts; i++) {
      const t = i / parts;
      const point = [mix(from[0], to[0], t), mix(from[1], to[1], t) + 4 * lift * t * (1 - t), mix(from[2], to[2], t), t];
      if (last) this.line.push(...last, ...point, ...scaled(colour, 1.4), 7);
      last = point;
    }
  }

  thing(info: ThingInfo, key: string, [x, y, z]: Colour, [w, h, d]: Colour): number {
    return this.things.push({ ...info, key: `${info.kind}:${key}`, x, y, z, w, h, d }) - 1;
  }
}

const FIRST: Record<ClusterHealth, number> = { critical: 0, warning: 1, offline: 2, healthy: 3 };

/** How many blocks stand on each column of the map's little city: higher in the middle, the same every time. */
function columnHeights(name: string, blocks: number): number[] {
  const columns = Math.min(COLUMNS, Math.max(7, Math.ceil(blocks / 2.4)));
  const weights = Array.from({ length: columns }, (_, k) => Math.exp(-(Math.hypot(...cell(k, 1)) ** 2) / 9) * (0.55 + 0.9 * hash(name + k)));
  const all = sumOf(weights, (w) => w);
  let left = blocks;
  const heights = weights.map((w) => {
    const n = Math.min(left, Math.round((w / all) * blocks));
    left -= n;
    return n;
  });
  for (let k = 0; left > 0; k = (k + 1) % columns, left--) heights[k]++;
  return heights;
}

/** The map: a platform for each cluster, tiles around it for its nodes and blocks on it for its pods. */
export function buildFleet(clusters: readonly MapCluster[], tones: Tones): Drawing {
  const b = new Builder(tones);
  const mostBlocks = clusters.length > 60 ? 60 : 260;
  clusters.forEach((c, i) => {
    const [x, z] = cell(i, STEP);
    const live = c.health !== 'offline';
    const tone = tones[c.health];
    const thing = b.thing({ kind: 'cluster', cluster: c }, c.id, [x, 0, z], [9.6, 7, 9.6]);
    b.solid('hex', [x, 0, z], [17, 0.5, 17], { thing, colour: DARK, edge: 0.05, turn: TURN / 12 });
    b.solid('hex', [x, 0.5, z], [15.2, 0.55, 15.2], { thing, light: tone, edge: live ? 1.5 : 0.35, turn: TURN / 12 });
    b.floorLight([x, 0, z], 46, tone, { healthy: 0.026, warning: 0.06, critical: 0.06, offline: 0.006 }[c.health], thing);

    const tiles = Math.min(c.nodes, NODES_SHOWN);
    const down = tiles ? Math.ceil(Math.max(0, c.nodes - c.ready) / (c.nodes / tiles)) : 0;
    for (let k = 0; k < tiles; k++) {
      const angle = ((k + 0.5) / tiles) * TURN;
      const bad = live && k < down;
      b.solid('box', [x + Math.cos(angle) * 9.3, 0, z + Math.sin(angle) * 9.3], [0.95, bad ? 0.5 : 1.1, Math.min((TURN * 9.3 * 0.8) / tiles, 3.4)], {
        thing, turn: -angle, colour: STEEL_LIGHT, light: bad ? tones.critical : tones.line, edge: bad ? 1.2 : live ? 0.22 : 0.04, fill: bad ? 0.5 : 0,
      });
    }

    let top = 1.05;
    const blocks = Math.min(c.pods, mostBlocks);
    if (blocks > 0) {
      const heights = columnHeights(c.name, blocks);
      const failing = c.failing ? Math.max(1, Math.round(c.failing / (c.pods / blocks))) : 0;
      const sick = new Set([...heights.keys()].filter((k) => heights[k]).sort((p, q) => hash(`${c.name}x${p}`) - hash(`${c.name}x${q}`)).slice(0, failing));
      heights.forEach((n, k) => {
        if (!n) return;
        const [px, pz] = cell(k, 1.55);
        const h = n * 0.62;
        top = Math.max(top, 1.05 + h);
        b.solid('hex', [x + px, 1.05, z + pz], [1.55, h, 1.55], { thing, colour: STEEL_LIGHT, edge: live ? 0.17 : 0.03, windows: live ? 0.34 : 0 });
        if (!sick.has(k)) return;
        b.solid('hex', [x + px, 1.05 + h, z + pz], [1.55, 0.62, 1.55], { thing, colour: scaled(tones.critical, 0.2), light: tones.critical, edge: 1.4, fill: 0.9, pulse: true });
        b.spark([x + px, 1.5 + h, z + pz], 5.5, tones.critical, 0.24, thing);
      });
    }
    b.things[thing].h = top + 0.8;
    if (c.health === 'critical') b.beam([x, 1, z], 7, 46, tone, 0.2, thing);
    if (c.health === 'warning') b.beam([x, 1, z], 7, 30, tone, 0.11, thing);
    b.labels.push({ text: c.name, note: c.note, tone: c.health, marked: true, x, y: top + 3.4, z, rank: FIRST[c.health] });
    b.radius = Math.max(b.radius, Math.hypot(x, z));
  });
  b.radius += 12;
  return b;
}

interface Piece { w: number; d: number; x: number; z: number }

/** Boxes in rows, close to a square. Answers how much room they take. */
export function pack(items: readonly Piece[], gap: number): { w: number; d: number } {
  const area = sumOf(items, (i) => (i.w + gap) * (i.d + gap));
  const width = Math.max(Math.sqrt(area) * 1.18, ...items.map((i) => i.w));
  let x = 0;
  let z = 0;
  let row = 0;
  let w = 0;
  for (const item of items) {
    if (x > 0 && x + item.w > width) {
      x = 0;
      z += row + gap;
      row = 0;
    }
    item.x = x;
    item.z = z;
    x += item.w + gap;
    row = Math.max(row, item.d);
    w = Math.max(w, x - gap);
  }
  return { w, d: z + row };
}

/**
 * Places each piece as near to the middle as it fits, the first ones first, and answers how far the furthest corner is.
 * With many pieces, or no room left near the middle, they stand in rows instead.
 */
export function settle(items: readonly Piece[], gap: number): number {
  const half = 40;
  const placed: Piece[] = [];
  if (items.length <= 40) {
    const spots: [number, number][] = [];
    for (let x = -half; x <= half; x++) for (let z = -half; z <= half; z++) spots.push([x, z]);
    spots.sort((a, b) => Math.hypot(a[0], a[1] * 1.12) - Math.hypot(b[0], b[1] * 1.12));
    for (const item of items) {
      const free = spots.find(([x, z]) => placed.every((o) =>
        Math.abs(o.x + o.w / 2 - x) >= (o.w + item.w) / 2 + gap || Math.abs(o.z + o.d / 2 - z) >= (o.d + item.d) / 2 + gap));
      if (!free) break;
      item.x = free[0] - item.w / 2;
      item.z = free[1] - item.d / 2;
      placed.push(item);
    }
  }
  if (placed.length < items.length) pack(items, gap);
  // The middle of what they cover becomes the middle of the platform.
  const span = (from: (i: Piece) => number, size: (i: Piece) => number) =>
    (items.reduce((m, i) => Math.min(m, from(i)), Infinity) + items.reduce((m, i) => Math.max(m, from(i) + size(i)), -Infinity)) / 2;
  if (items.length === 0) return 0;
  const middleX = span((i) => i.x, (i) => i.w);
  const middleZ = span((i) => i.z, (i) => i.d);
  let far = 0;
  for (const item of items) {
    item.x -= middleX;
    item.z -= middleZ;
    far = Math.max(far, Math.hypot(Math.max(-item.x, item.x + item.w), Math.max(-item.z, item.z + item.d)));
  }
  return far;
}

/** Blocks along one side of a tower. */
const towerSide = (blocks: number) => (blocks <= 4 ? 1 : blocks <= 24 ? 2 : blocks <= 72 ? 3 : Math.max(4, Math.ceil(Math.sqrt(blocks / 10))));

/** How many pods a block of an opened cluster stands for: more than one only in very large clusters. */
export const podsPerBlock = (contents: ClusterContents) =>
  Math.max(1, Math.ceil(sumOf(contents.namespaces, (n) => sumOf(n.workloads, (w) => w.pods)) / MOST_BLOCKS));

/**
 * One cluster opened: a district for each namespace, a tower for each workload with a block for each pod, and the nodes
 * around them. The only lines go from a failing pod to its node: which node a healthy pod runs on isn't reported.
 */
export function buildCluster(contents: ClusterContents, tones: Tones): Drawing {
  const b = new Builder(tones);
  const live = contents.health !== 'offline';
  const dim = live ? 1 : 0.2; // an offline cluster shows its last report, without light
  const block = 0.98;
  const perBlock = podsPerBlock(contents);

  const districts = contents.namespaces.map((namespace) => {
    const towers = namespace.workloads.filter((w) => w.pods > 0).sort((p, q) => q.pods - p.pods).map((workload) => {
      const failing = workload.failing.length;
      const waiting = Math.ceil(workload.waiting / perBlock);
      const good = Math.ceil(Math.max(0, workload.pods - failing - workload.waiting) / perBlock);
      const side = towerSide(good + waiting + failing);
      return { workload, good, waiting, blocks: good + waiting + failing, side, w: side + 0.5, d: side + 0.5, x: 0, z: 0 };
    });
    const room = pack(towers, 0.55);
    return { namespace, towers, w: Math.max(room.w + 1.7, 3), d: Math.max(room.d + 1.7, 3), x: 0, z: 0 };
  }).sort((p, q) => q.w * q.d - p.w * p.d);
  const reach = settle(districts, 1.1) + 1.2;
  const size = Math.max(reach * 2, 17);
  const edge = size / 2 + 2.4;

  b.solid('hex', [0, 0, 0], [size * 1.155 + 3.4, 0.45, size * 1.155 + 3.4], { colour: DARK, edge: 0.06, turn: TURN / 12 });
  b.solid('hex', [0, 0.45, 0], [size * 1.155 + 1, 0.45, size * 1.155 + 1], { light: tones[contents.health], edge: live ? 1.3 : 0.35, turn: TURN / 12, delay: 0.05 });
  b.floorLight([0, 0, 0], size * 3.2, tones[contents.health], live ? 0.014 : 0.003);

  const nodeTops = new Map<string, Colour>();
  const nodes = contents.nodes;
  const rings = Math.max(1, Math.ceil((nodes.length * 2.5) / (TURN * (edge + 1))));
  const perRing = Math.ceil(nodes.length / rings);
  nodes.forEach((node, i) => {
    const ring = Math.floor(i / perRing);
    const inRing = Math.min(perRing, nodes.length - ring * perRing);
    const angle = (((i % perRing) + 0.5) / inRing) * TURN - TURN / 4;
    const r = edge + ring * 2.6 + 1.2;
    const at: [number, number] = [Math.cos(angle) * r, Math.sin(angle) * r];
    const width = Math.min(((TURN * r) / inRing) * 0.78, 4.2);
    const height = node.role === 'control-plane' ? 2.1 : 1.5;
    const bad = live && !node.ready;
    const thing = b.thing({ kind: 'node', node }, node.name, [at[0], 0, at[1]], [1.3, height, 1.3]);
    b.solid('box', [at[0], 0, at[1]], [1.5, 0.3, width + 0.35], { thing, turn: -angle, colour: DARK, edge: 0.1 * dim, delay: 0.3 });
    b.solid('box', [at[0], 0.3, at[1]], [1.15, height, width], {
      thing, turn: -angle, colour: STEEL_LIGHT, light: bad ? tones.critical : tones.line, edge: bad ? 1.5 : 0.34 * dim, windows: bad ? 0 : 0.55 * dim, fill: bad ? 0.35 : 0, delay: 0.35 + (0.3 * i) / nodes.length,
    });
    if (bad) b.spark([at[0], 1.4, at[1]], 8, tones.critical, 0.3);
    nodeTops.set(node.name, [at[0], height + 0.3, at[1]]);
  });

  for (const { namespace, towers, x: left, z: back, w, d } of districts) {
    const floor = b.thing({ kind: 'namespace', namespace }, namespace.name, [left + w / 2, 0.9, back + d / 2], [w / 2, 0.28, d / 2]);
    b.solid('box', [left + w / 2, 0.9, back + d / 2], [w, 0.28, d], { thing: floor, edge: 0.3 * dim, delay: 0.25 });
    for (const tower of towers) {
      const { workload, side, good, waiting, blocks } = tower;
      const x = left + 0.85 + tower.x + tower.w / 2;
      const z = back + 0.85 + tower.z + tower.d / 2;
      const perFloor = side ** 2;
      const height = Math.ceil(blocks / perFloor) * block;
      const thing = b.thing({ kind: 'workload', workload, namespace: namespace.name }, `${namespace.name}/${workload.name}`, [x, 1.18, z], [tower.w / 2, height + 0.2, tower.d / 2]);
      for (let k = 0; k < blocks; k++) {
        const level = Math.floor(k / perFloor);
        const spot = k % perFloor;
        const px = x + (spot % side) - (side - 1) / 2;
        const pz = z + Math.floor(spot / side) - (side - 1) / 2;
        const y = 1.18 + level * block;
        const delay = 0.35 + 0.5 * Math.min(1, Math.hypot(x, z) / reach) + Math.min(0.15, 0.02 * level);
        const pod = k >= good + waiting ? workload.failing[k - good - waiting] : null;
        if (!pod) {
          const starting = k >= good;
          b.solid('box', [px, y, pz], [0.86, block * 0.9, 0.86], {
            thing, delay, colour: workload.name ? STEEL_LIGHT : STEEL, light: starting ? tones.warning : tones.line, edge: (starting ? 0.9 : workload.name ? 0.34 : 0.1) * dim,
          });
          continue;
        }
        b.solid('box', [px, y, pz], [0.86, block * 0.9, 0.86], { thing, delay, colour: scaled(tones.critical, 0.25), light: tones.critical, edge: 1.6 * dim, fill: 0.95 * dim, pulse: live });
        if (live) {
          b.spark([px, y + 0.4, pz], 5, tones.critical, 0.34);
          b.beam([px, y, pz], 1.6, 11, tones.critical, 0.22);
        }
        const node = pod.node ? nodeTops.get(pod.node) : undefined;
        if (node) b.arc([px, y + block, pz], node, scaled(tones.critical, dim));
        b.labels.push({ text: pod.name, note: pod.status, tone: 'critical', marked: false, x: px, y: y + 1.7, z: pz, rank: 0 });
      }
    }
    b.labels.push({
      text: namespace.name, note: `${namespace.pods} ${namespace.pods === 1 ? 'pod' : 'pods'}`, tone: namespace.failing ? 'critical' : '', marked: false,
      x: left + w / 2, y: 1.2, z: back + d + 0.2, rank: 1,
    });
  }
  b.radius = edge + rings * 2.6 + 1.5;
  return b;
}

/** Moves a whole drawing, so an opened cluster stands where it stood on the map. */
export function moveDrawing(drawing: Drawing, x: number, z: number): Drawing {
  const shift = (list: number[], size: number, at: number[]) => {
    for (let i = 0; i < list.length; i += size) {
      for (const k of at) {
        list[i + k] += x;
        list[i + k + 2] += z;
      }
    }
  };
  shift(drawing.box, SOLID_SIZE, [0]);
  shift(drawing.hex, SOLID_SIZE, [0]);
  shift(drawing.glow, GLOW_SIZE, [0]);
  shift(drawing.line, LINE_SIZE, [0, 4]);
  for (const item of [...drawing.things, ...drawing.labels]) {
    item.x += x;
    item.z += z;
  }
  return drawing;
}
