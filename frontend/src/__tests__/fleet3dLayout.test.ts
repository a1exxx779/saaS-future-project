import { describe, expect, it } from 'vitest';
import { buildCluster, buildFleet, cell, LINE_SIZE, moveDrawing, podsPerBlock, settle, SOLID_SIZE } from '../fleet3d/layout';
import type { Tones } from '../fleet3d/layout';
import type { ClusterContents, MapCluster, MapPod, MapWorkload } from '../utils/fleetMap';

const TONES: Tones = { healthy: [0, 1, 0], warning: [1, 1, 0], critical: [1, 0, 0], offline: [0.2, 0.2, 0.2], line: [0, 0, 1] };
const cluster = (id: string, over: Partial<MapCluster> = {}): MapCluster => ({ id, name: id, health: 'healthy', label: 'Healthy', note: 'Healthy', nodes: 3, ready: 3, pods: 20, failing: 0, ...over });
const pod = (name: string, node: string | null): MapPod => ({ name, namespace: 'shop', status: 'OOMKilled', restarts: 1, node });
const workload = (name: string, pods: number, over: Partial<MapWorkload> = {}): MapWorkload => ({ name, pods, waiting: 0, ready: pods, wanted: pods, failing: [], ...over });
const contents = (over: Partial<ClusterContents> = {}): ClusterContents => ({ health: 'healthy', nodes: [], namespaces: [], failing: [], others: [], ...over });
const shop = (workloads: MapWorkload[]) => ({ name: 'shop', pods: workloads.reduce((s, w) => s + w.pods, 0), failing: workloads.reduce((s, w) => s + w.failing.length, 0), workloads });
const node = (name: string, ready = true) => ({ name, role: 'worker', status: ready ? 'Ready' : 'NotReady', ready, cpu: '4', memory: '16Gi' });
/** The blocks whose edges have this colour. */
const lit = (list: number[], [r, g, b]: number[]) => {
  let n = 0;
  for (let i = 0; i < list.length; i += SOLID_SIZE) if (list[i + 12] === r && list[i + 13] === g && list[i + 14] === b) n++;
  return n;
};

describe('the map of all clusters', () => {
  it('gives each cluster its own place, by its order and not by its health', () => {
    const places = Array.from({ length: 200 }, (_, i) => cell(i, 27).map((v) => Math.round(v * 100) / 100).join());
    expect(new Set(places).size).toBe(200);
    const place = (health: MapCluster['health']) => buildFleet([cluster('a'), cluster('b', { health })], TONES).things.map((t) => [t.x, t.z]);
    expect(place('critical')).toEqual(place('healthy'));
  });

  it('lights a block for a failing pod and a tile for a node that isn’t ready, and pulses only then', () => {
    const fine = buildFleet([cluster('a')], TONES);
    expect(lit(fine.hex, TONES.critical) + lit(fine.box, TONES.critical)).toBe(0);
    expect(fine.pulsing).toBe(false);
    const ill = buildFleet([cluster('a', { health: 'critical', failing: 2, ready: 2 })], TONES);
    expect(lit(ill.box, TONES.critical)).toBe(1);
    expect(lit(ill.hex, TONES.critical)).toBe(2 + 1); // the blocks, and the platform's rim
    expect(ill.pulsing).toBe(true);
    expect(ill.labels[0]).toMatchObject({ text: 'a', tone: 'critical', marked: true, rank: 0 });
  });

  it('keeps large clusters small enough to draw, and shows a failing pod among thousands', () => {
    const big = buildFleet([cluster('big', { nodes: 900, ready: 899, pods: 9000, failing: 1, health: 'critical' })], TONES);
    expect(big.box.length / SOLID_SIZE).toBe(36);
    expect(lit(big.box, TONES.critical)).toBe(1);
    expect(big.hex.length / SOLID_SIZE).toBeLessThan(70);
    expect(lit(big.hex, TONES.critical)).toBe(2);
  });

  it('draws a cluster without nodes or pods, and one that stopped reporting without red', () => {
    const [empty] = buildFleet([cluster('none', { health: 'offline', nodes: 0, ready: 0, pods: 0 })], TONES).things;
    expect(empty.h).toBeGreaterThan(1);
    const gone = buildFleet([cluster('gone', { health: 'offline', ready: 0 })], TONES);
    expect(lit(gone.box, TONES.critical)).toBe(0);
    expect(buildFleet([], TONES).things).toEqual([]);
  });
});

describe('an opened cluster', () => {
  it('has a block for each pod, and a line only from a failing pod to its known node', () => {
    const web = workload('web', 5, { failing: [pod('w1', 'n1'), pod('w2', null)], waiting: 1 });
    const d = buildCluster(contents({ health: 'critical', nodes: [node('n1'), node('n2', false)], namespaces: [shop([web, workload('off', 0)])] }), TONES);
    const tower = d.things.findIndex((t) => t.key === 'workload:shop/web');
    let blocks = 0;
    for (let i = 0; i < d.box.length; i += SOLID_SIZE) if (d.box[i + 17] === tower) blocks++;
    expect(blocks).toBe(5);
    expect(lit(d.box, TONES.warning)).toBe(1);
    expect(d.line.length / LINE_SIZE).toBe(26); // one arc
    expect(d.things.map((t) => t.key)).toEqual(['node:n1', 'node:n2', 'namespace:shop', 'workload:shop/web']);
    expect(d.labels.map((l) => l.text)).toEqual(['w1', 'w2', 'shop']);
    expect(d.pulsing).toBe(true);
  });

  it('shows the last report of an offline cluster without light', () => {
    const web = workload('web', 2, { failing: [pod('w1', 'n1')] });
    const d = buildCluster(contents({ health: 'offline', nodes: [node('n1', false)], namespaces: [shop([web])] }), TONES);
    expect(d.pulsing).toBe(false);
    expect(d.glow.length / 12).toBe(1); // only the floor under it
  });

  it('stays drawable with very many pods, and says how many a block stands for', () => {
    const huge = contents({ namespaces: [shop([workload('web', 30000)])] });
    expect(podsPerBlock(huge)).toBe(5);
    expect(podsPerBlock(contents())).toBe(1);
    expect(buildCluster(huge, TONES).box.length / SOLID_SIZE).toBeLessThan(6100);
  });

  it.each([1, 9, 40, 200])('puts %i namespaces side by side, inside the platform', (n) => {
    const pieces = Array.from({ length: n }, (_, i) => ({ w: 3 + (i % 5) * 2, d: 3 + (i % 3) * 3, x: 0, z: 0 }));
    const far = settle(pieces, 1);
    for (const [i, a] of pieces.entries()) {
      expect(Math.hypot(Math.max(-a.x, a.x + a.w), Math.max(-a.z, a.z + a.d))).toBeLessThanOrEqual(far + 1e-9);
      for (const b of pieces.slice(i + 1)) expect(a.x + a.w <= b.x + 1e-9 || b.x + b.w <= a.x + 1e-9 || a.z + a.d <= b.z + 1e-9 || b.z + b.d <= a.z + 1e-9).toBe(true);
    }
  });

  it('puts pieces in rows when they don’t fit around the middle', () => {
    const pieces = Array.from({ length: 12 }, () => ({ w: 60, d: 60, x: 0, z: 0 }));
    settle(pieces, 1);
    expect(new Set(pieces.map((p) => `${p.x},${p.z}`)).size).toBe(12);
    expect(settle([], 1)).toBe(0);
  });

  it('moves as a whole to its place on the map', () => {
    const make = () => buildCluster(contents({ nodes: [node('n1')], namespaces: [shop([workload('web', 1, { failing: [pod('w1', 'n1')] })])] }), TONES);
    const before = make();
    const after = moveDrawing(make(), 10, -5);
    expect([after.box[0] - before.box[0], after.box[1] - before.box[1], after.box[2] - before.box[2]].map(Math.round)).toEqual([10, 0, -5]);
    expect(Math.round(after.line[4] - before.line[4])).toBe(10);
    expect(Math.round(after.things[0].z - before.things[0].z)).toBe(-5);
    expect(Math.round(after.labels[0].x - before.labels[0].x)).toBe(10);
  });
});
