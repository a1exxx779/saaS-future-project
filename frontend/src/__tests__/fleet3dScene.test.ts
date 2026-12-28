// The scene against a stand-in for the graphics context: what it draws can't be seen here (the E2E run draws it), but
// when it draws, what it reports and that it never gets stuck can.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createScene } from '../fleet3d/scene';
import type { FleetScene, SceneOptions } from '../fleet3d/scene';
import type { ClusterContents, MapCluster } from '../utils/fleetMap';

const TONES = { healthy: [0, 1, 0], warning: [1, 1, 0], critical: [1, 0, 0], offline: [0.2, 0.2, 0.2], line: [0, 0, 1] } as SceneOptions['tones'];
const cluster = (id: string, over: Partial<MapCluster> = {}): MapCluster => ({ id, name: id, health: 'healthy', label: 'Healthy', note: 'Healthy', nodes: 3, ready: 3, pods: 20, failing: 0, ...over });
const contents = (ready = true): ClusterContents => ({
  health: ready ? 'healthy' : 'critical', failing: [], others: [],
  nodes: [{ name: 'n1', role: 'worker', status: ready ? 'Ready' : 'NotReady', ready, cpu: '4', memory: '16Gi' }],
  namespaces: [{ name: 'shop', pods: 2, failing: 0, workloads: [{ name: 'web', pods: 2, waiting: 0, ready: 2, wanted: 2, failing: [] }] }],
});

let time = 0;
let waiting: FrameRequestCallback | null = null;
let draws = 0;
let linked = true;
let resize: () => void = () => {};

/** Runs up to `n` pictures, `ms` apart, while the scene asks for them. Answers how many ran. */
function run(n: number, ms = 16) {
  let ran = 0;
  while (waiting && ran < n) {
    const next = waiting;
    waiting = null;
    time += ms;
    next(time);
    ran++;
  }
  return ran;
}

function fakeGl() {
  const answers: Record<string, (...args: unknown[]) => unknown> = {
    getExtension: () => ({ loseContext: vi.fn() }),
    getProgramParameter: (_, what) => (what === 'LINK_STATUS' ? linked : 1),
    getActiveUniform: () => ({ name: 'uVP' }),
    getParameter: () => 8,
    getProgramInfoLog: () => 'no',
    clear: () => { draws++; },
  };
  return new Proxy({}, { get: (_, name: string) => answers[name] || (/^[A-Z]/.test(name) ? name : () => ({})) });
}

function start(options: Partial<SceneOptions> = {}, width = 800, height = 500) {
  const canvas = document.createElement('canvas');
  Object.defineProperties(canvas, { clientWidth: { value: width, configurable: true }, clientHeight: { value: height, configurable: true } });
  canvas.getContext = vi.fn(() => fakeGl()) as unknown as typeof canvas.getContext;
  const calls = { onHover: vi.fn(), onPick: vi.fn(), onDraw: vi.fn(), onLost: vi.fn() };
  const scene = createScene(canvas, { tones: TONES, calm: false, ...calls, ...options }) as FleetScene;
  const point = (type: string, x: number, y: number, { shiftKey = false, ...over }: { shiftKey?: boolean; pointerId?: number; pointerType?: string } = {}) =>
    canvas.dispatchEvent(Object.assign(new MouseEvent(type, { clientX: x, clientY: y, bubbles: true, shiftKey }), { pointerId: 1, pointerType: 'mouse', ...over }));
  /** Where something stands on the picture. */
  const spot = (x: number, y: number, z: number) => scene.project(x, y, z) as [number, number, number];
  return { canvas, scene, point, spot, ...calls };
}

beforeEach(() => {
  time = 1000;
  waiting = null;
  draws = 0;
  linked = true;
  vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => { waiting = f; return 1; });
  vi.stubGlobal('cancelAnimationFrame', () => { waiting = null; });
  vi.stubGlobal('ResizeObserver', class { constructor(f: () => void) { resize = f; } observe() {} disconnect() {} });
  vi.spyOn(performance, 'now').mockImplementation(() => time);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the 3D scene', () => {
  it('is not started where WebGL2 is missing, or its programs don’t work', () => {
    const canvas = document.createElement('canvas');
    canvas.getContext = vi.fn(() => null);
    expect(createScene(canvas, {} as SceneOptions)).toBeNull();
    linked = false;
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(start().scene).toBeNull();
    expect(warn).toHaveBeenCalled();
  });

  it('rests when nothing moves, and keeps drawing while something pulses', () => {
    const { scene } = start();
    scene.setFleet([cluster('a')]);
    expect(run(600)).toBeLessThan(600);
    scene.setFleet([cluster('a', { health: 'critical', failing: 1 })]);
    expect(run(600)).toBe(600);
  });

  it('opens a cluster and comes back to the map, with the names of each', () => {
    const { scene } = start();
    scene.setFleet([cluster('a'), cluster('b')]);
    run(300);
    expect(scene.labels.map((l) => l.text)).toEqual(['a', 'b']);
    scene.open('b', contents());
    run(20);
    expect(scene.labels).toEqual([]); // still flying
    run(300);
    expect(scene.labels.map((l) => l.text)).toEqual(['shop']);
    scene.close();
    run(20);
    expect(scene.labels).toEqual([]);
    run(300); // it used to stop here: the names of the map were read from the closing cluster
    expect(scene.labels.map((l) => l.text)).toEqual(['a', 'b']);
    scene.close(); // nothing is open
    expect(run(5)).toBe(0);
  });

  it('opens when the first picture is stamped a moment before the click, as browsers do', () => {
    const { scene } = start();
    scene.setFleet([cluster('a')]);
    run(300);
    time += 10;
    scene.open('a', contents());
    time -= 10;
    run(1, 2);
    run(300);
    expect(scene.labels.map((l) => l.text)).toEqual(['shop']);
  });

  it('jumps instead of flying with reduced motion, and then rests', () => {
    const { scene } = start({ calm: true });
    scene.setFleet([cluster('a', { health: 'critical', failing: 1 })]);
    expect(run(50)).toBeLessThan(5);
    scene.open('a', contents(false));
    expect(run(50)).toBeLessThan(5);
    expect(scene.labels.map((l) => l.text)).toEqual(['shop']);
    scene.close();
    expect(run(50)).toBeLessThan(5);
    scene.setCalm(false);
    expect(run(50)).toBe(50); // the failing pod pulses again
  });

  it('shows a newer report in place: the camera and the pointer stay', () => {
    const { scene, onHover, point, spot } = start();
    scene.setFleet([cluster('a')]);
    run(300);
    scene.open('a', contents());
    run(400);
    const at = scene.labels[0];
    const before = spot(at.x, at.y, at.z);
    const [x, y] = spot(0, 1.5, 0); // the tower in the middle
    point('pointermove', x, y);
    const found = onHover.mock.lastCall?.[0];
    expect(found).toMatchObject({ key: 'workload:shop/web' });
    scene.open('a', contents(false));
    run(5);
    spot(at.x, at.y, at.z).forEach((v, i) => expect(v).toBeCloseTo(before[i], 1));
    expect(onHover.mock.lastCall?.[0]).toMatchObject({ key: found.key });
    expect(scene.labels).toHaveLength(1);
    scene.setFleet([cluster('other'), cluster('a')]); // its place on the map changed
    run(400);
    expect(scene.labels[0].x).not.toBe(at.x);
  });

  it('draws nothing new for the same list', () => {
    const { scene } = start();
    scene.setFleet([cluster('a')]);
    run(300);
    draws = 0;
    scene.setFleet([cluster('a')]);
    expect(run(10)).toBe(0);
    expect(draws).toBe(0);
  });

  it('finds what is under the pointer; a click opens it, a drag turns the view', () => {
    const { canvas, scene, point, spot, onHover, onPick } = start();
    scene.setFleet([cluster('a'), cluster('b')]);
    run(300);
    const [x, y] = spot(27, 1, 0); // the second place
    point('pointermove', x, y);
    expect(onHover).toHaveBeenLastCalledWith(expect.objectContaining({ key: 'cluster:b' }));
    expect(canvas.style.cursor).toBe('pointer');
    point('pointerdown', x, y);
    point('pointerup', x, y);
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ key: 'cluster:b' }));
    point('pointerleave', 0, 0);
    expect(onHover).toHaveBeenLastCalledWith(null);

    onPick.mockClear();
    point('pointerdown', x, y);
    point('pointermove', x + 60, y + 20);
    point('pointerup', x + 60, y + 20);
    run(300);
    expect(onPick).not.toHaveBeenCalled();
    expect(spot(27, 1, 0)[0]).not.toBeCloseTo(x, 0);
    point('pointerdown', 5, 5);
    point('pointercancel', 5, 5);
    point('pointerup', 5, 5);
    expect(onPick).not.toHaveBeenCalled();
  });

  it('zooms with the wheel, two fingers and the buttons, moves with Shift, and goes back', () => {
    const { canvas, scene, point, spot } = start();
    scene.setFleet([cluster('a')]);
    run(300);
    const home = spot(0, 0, 0);
    const distance = () => { run(300); return spot(0, 0, 0)[2]; };
    scene.zoom(0.5);
    const near = distance();
    expect(near).toBeLessThan(home[2]);
    canvas.dispatchEvent(new WheelEvent('wheel', { deltaY: 100, cancelable: true }));
    expect(distance()).toBeGreaterThan(near);
    scene.reset();
    expect(distance()).toBeCloseTo(home[2], 1);
    point('pointerdown', 100, 100, { pointerType: 'touch' });
    point('pointerdown', 200, 100, { pointerType: 'touch', pointerId: 2 });
    point('pointermove', 210, 100, { pointerType: 'touch', pointerId: 2 });
    point('pointermove', 400, 100, { pointerType: 'touch', pointerId: 2 });
    point('pointerup', 100, 100);
    point('pointerup', 400, 100, { pointerId: 2 });
    expect(distance()).toBeLessThan(home[2]);
    scene.reset();
    run(300);
    point('pointerdown', 100, 100);
    point('pointermove', 160, 100, { shiftKey: true });
    point('pointerup', 160, 100);
    run(300);
    expect(spot(0, 0, 0)[0]).toBeGreaterThan(home[0]);
    scene.reset();
    scene.turn(1);
    run(300);
    expect(spot(10, 0, 0)).not.toEqual(home);
    expect(canvas.dispatchEvent(new MouseEvent('contextmenu', { cancelable: true }))).toBe(false);
  });

  it('fits the picture again when its size changes, unless the view was moved', () => {
    const { canvas, scene, spot } = start();
    scene.setFleet([cluster('a')]);
    run(300);
    const wide = spot(0, 0, 0)[2];
    Object.defineProperty(canvas, 'clientWidth', { value: 300 });
    resize();
    run(300);
    expect(spot(0, 0, 0)[2]).toBeGreaterThan(wide);
  });

  it('gives a slow computer a smaller picture, then one that rests', () => {
    const { canvas, scene } = start();
    scene.setFleet([cluster('a', { health: 'critical', failing: 1 })]);
    run(80, 60);
    expect(canvas.width).toBeLessThan(800);
    expect(run(1000, 60)).toBeLessThan(1000);
  });

  it('says when the browser takes the graphics away, and stops when it is closed', () => {
    const { canvas, scene, onLost } = start();
    scene.setFleet([cluster('a')]);
    canvas.dispatchEvent(new Event('webglcontextlost'));
    expect(onLost).toHaveBeenCalledTimes(1);
    scene.destroy();
    scene.reset();
    expect(run(5)).toBe(0);
    canvas.dispatchEvent(new Event('webglcontextlost'));
    expect(onLost).toHaveBeenCalledTimes(1);
  });
});
