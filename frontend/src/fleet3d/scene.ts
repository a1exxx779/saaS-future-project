/**
 * Draws the 3D view with WebGL2 and no library: the clusters on a dark floor, and one of them opened. It knows nothing
 * about the page: data goes in, pixels and "what is under the pointer" come out. layout.ts decides where things stand.
 */
import type { ClusterContents, MapCluster } from '../utils/fleetMap';
import { buildCluster, buildFleet, cell, GLOW_SIZE, LINE_SIZE, moveDrawing, SOLID_SIZE, STEP } from './layout';
import type { Drawing, Label, Thing, Tones } from './layout';
import * as glsl from './shaders';

export interface SceneOptions {
  tones: Tones;
  /** Nothing moves on its own, and the camera jumps instead of flying (reduced motion). */
  calm: boolean;
  /** The pointer is on something else now, or on nothing. */
  onHover: (thing: Thing | null) => void;
  onPick: (thing: Thing) => void;
  /** After each picture: the place for what stands over it, such as names. */
  onDraw: () => void;
  /** The browser took the graphics away. The scene is over; make a new one. */
  onLost: () => void;
}

export interface FleetScene {
  setFleet: (clusters: readonly MapCluster[]) => void;
  /** Flies to a cluster and opens it. For the one that is open it only shows the newer report. */
  open: (id: string, contents: ClusterContents) => void;
  close: () => void;
  zoom: (factor: number) => void;
  turn: (angle: number) => void;
  reset: () => void;
  setCalm: (calm: boolean) => void;
  /** The names to show now; none while it flies. */
  readonly labels: readonly Label[];
  /** Where a place is on the picture, and how far away; null behind the camera. */
  project: (x: number, y: number, z: number) => [number, number, number] | null;
  destroy: () => void;
}

type Vec = [number, number, number];
interface View { x: number; y: number; z: number; yaw: number; pitch: number; dist: number }
interface Program { program: WebGLProgram; uniforms: Record<string, WebGLUniformLocation | null> }
interface Instances { count: number; array: WebGLVertexArrayObject }
interface Uploaded extends Drawing { sent: Record<'hex' | 'box' | 'glow' | 'line', Instances>; buffers: WebGLBuffer[] }
interface Texture { texture: WebGLTexture; frame: WebGLFramebuffer; w: number; h: number }
interface Targets { samples: WebGLFramebuffer; stores: WebGLRenderbuffer[]; picture: Texture; blurred: [Texture, Texture][] }

const FIELD_OF_VIEW = 0.62;
const FLIGHT_MS = 1500;
const FOG = [0.0042, 0.0062, 0.0125] as const;

const clamp = (v: number, low: number, high: number) => Math.max(low, Math.min(high, v));
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const sub = (a: Vec, b: Vec): Vec => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec, b: Vec) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec, b: Vec): Vec => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a: Vec): Vec => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

/** A camera at `eye` that looks at `target`: its matrix, and its right, up and forward. */
function lookAt(eye: Vec, target: Vec, aspect: number) {
  const near = 0.5;
  const far = 900;
  const forward = unit(sub(target, eye));
  const right = unit(cross(forward, [0, 1, 0]));
  const up = cross(right, forward);
  const s = 1 / Math.tan(FIELD_OF_VIEW / 2);
  const rows = [[...right, -dot(right, eye)], [...up, -dot(up, eye)], [-forward[0], -forward[1], -forward[2], dot(forward, eye)]];
  const matrix = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    matrix[c * 4] = (rows[0][c] * s) / aspect;
    matrix[c * 4 + 1] = rows[1][c] * s;
    matrix[c * 4 + 2] = (rows[2][c] * (far + near)) / (near - far) + (c === 3 ? (2 * far * near) / (near - far) : 0);
    matrix[c * 4 + 3] = -rows[2][c];
  }
  return { eye, matrix, right, up, forward };
}

/* Both shapes are one unit large. Each corner: place, direction of its side, place on the side, kind of side. */
function boxShape(): Float32Array {
  const corners: number[] = [];
  const sides: [Vec, Vec, Vec][] = [
    [[1, 0, 0], [0, 0, 1], [0, 1, 0]], [[-1, 0, 0], [0, 0, -1], [0, 1, 0]], [[0, 1, 0], [1, 0, 0], [0, 0, 1]],
    [[0, 0, 1], [-1, 0, 0], [0, 1, 0]], [[0, 0, -1], [1, 0, 0], [0, 1, 0]],
  ];
  for (const [out, a, b] of sides) {
    for (const [s, t] of [[0, 0], [0, 1], [1, 1], [0, 0], [1, 1], [1, 0]]) {
      corners.push(...out.map((v, i) => v / 2 + a[i] * (s - 0.5) + b[i] * (t - 0.5)), ...out, s, t, 0);
    }
  }
  return new Float32Array(corners);
}

function prismShape(): Float32Array {
  const corners: number[] = [];
  const sixth = Math.PI / 3;
  const push = (angle: number | null, y: number, out: Vec, s: number, t: number, kind: number) =>
    corners.push(angle === null ? 0 : Math.cos(angle) / 2, y, angle === null ? 0 : Math.sin(angle) / 2, ...out, s, t, kind);
  for (let i = 0; i < 6; i++) {
    const a = i * sixth;
    const b = a + sixth;
    const out: Vec = [Math.cos(a + sixth / 2), 0, Math.sin(a + sixth / 2)];
    for (const [angle, y, s, t] of [[a, -0.5, 0, 0], [a, 0.5, 0, 1], [b, 0.5, 1, 1], [a, -0.5, 0, 0], [b, 0.5, 1, 1], [b, -0.5, 1, 0]]) push(angle, y, out, s, t, -1);
    push(null, 0.5, [0, 1, 0], 0.5, 0.5, 1);
    push(b, 0.5, [0, 1, 0], 0.5, 1, 1);
    push(a, 0.5, [0, 1, 0], 0.5, 1, 1);
  }
  return new Float32Array(corners);
}

/** Starts the scene on a canvas; null when the browser can't draw it, and the page shows its list instead. */
export function createScene(canvas: HTMLCanvasElement, options: SceneOptions): FleetScene | null {
  const context = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'high-performance' });
  if (!context) return null;
  const gl = context;
  const fine = Boolean(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));
  const colourFormat = fine ? gl.RGBA16F : gl.RGBA8;

  /* ---------- programs and shapes ---------- */
  function build(vertex: string, fragment: string): Program {
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
      const shader = gl.createShader(type) as WebGLShader;
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) || 'The 3D view could not start.');
    const uniforms: Program['uniforms'] = {};
    const names = gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS) as number;
    for (let i = 0; i < names; i++) {
      const name = gl.getActiveUniform(program, i)?.name || '';
      uniforms[name] = gl.getUniformLocation(program, name);
    }
    return { program, uniforms };
  }
  let programs: Record<'solid' | 'floor' | 'glow' | 'line' | 'blur' | 'final', Program>;
  try {
    programs = {
      solid: build(glsl.SOLID_VS, glsl.SOLID_FS),
      floor: build(glsl.FLOOR_VS, glsl.FLOOR_FS),
      glow: build(glsl.GLOW_VS, glsl.GLOW_FS),
      line: build(glsl.LINE_VS, glsl.LINE_FS),
      blur: build(glsl.POST_VS, glsl.BLUR_FS),
      final: build(glsl.POST_VS, glsl.FINAL_FS),
    };
  } catch (err) {
    console.warn('The 3D view could not start; the list is shown instead.', err);
    return null;
  }

  const buffer = (data: Float32Array) => {
    const b = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, b);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    return b;
  };
  const attributes = (data: WebGLBuffer, sizes: number[], first: number, perInstance: 0 | 1) => {
    gl.bindBuffer(gl.ARRAY_BUFFER, data);
    const stride = sizes.reduce((sum, n) => sum + n, 0) * 4;
    let offset = 0;
    sizes.forEach((n, i) => {
      gl.enableVertexAttribArray(first + i);
      gl.vertexAttribPointer(first + i, n, gl.FLOAT, false, stride, offset);
      gl.vertexAttribDivisor(first + i, perInstance);
      offset += n * 4;
    });
  };
  const vertexArray = (fill: () => void) => {
    const array = gl.createVertexArray();
    gl.bindVertexArray(array);
    fill();
    gl.bindVertexArray(null);
    return array;
  };
  const quad = buffer(new Float32Array([-0.5, -0.5, 0.5, -0.5, -0.5, 0.5, 0.5, 0.5]));
  const plain = vertexArray(() => attributes(quad, [2], 0, 0));
  const shapes = { box: buffer(boxShape()), hex: buffer(prismShape()) };
  const CORNERS = { box: 30, hex: 54 };

  function upload(drawing: Drawing): Uploaded {
    const buffers: WebGLBuffer[] = [];
    const send = (list: number[], size: number, sizes: number[], shape: () => void): Instances => {
      const data = buffer(new Float32Array(list));
      buffers.push(data);
      return { count: list.length / size, array: vertexArray(() => { shape(); attributes(data, sizes, 4, 1); }) };
    };
    const solid = (kind: 'hex' | 'box') => send(drawing[kind], SOLID_SIZE, [4, 4, 4, 4, 4], () => attributes(shapes[kind], [3, 3, 2, 1], 0, 0));
    const flat = (kind: 'glow' | 'line', size: number) => send(drawing[kind], size, [4, 4, 4], () => attributes(quad, [2], 0, 0));
    const sent = { hex: solid('hex'), box: solid('box'), glow: flat('glow', GLOW_SIZE), line: flat('line', LINE_SIZE) };
    return Object.assign(drawing, { sent, buffers });
  }
  function release(drawing: Uploaded | null) {
    if (!drawing) return;
    drawing.buffers.forEach((b) => gl.deleteBuffer(b));
    Object.values(drawing.sent).forEach(({ array }) => gl.deleteVertexArray(array));
  }

  /* ---------- what is drawn into: the picture, then three blurred sizes of its bright parts ---------- */
  let width = 0;
  let height = 0;
  let sharpness = Math.min(window.devicePixelRatio || 1, 2);
  let targets: Targets | null = null;

  function texture(w: number, h: number): Texture {
    const t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texStorage2D(gl.TEXTURE_2D, 1, colourFormat, w, h);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const frame = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
    return { texture: t, frame, w, h };
  }
  function dropTargets() {
    if (!targets) return;
    for (const t of [targets.picture, ...targets.blurred.flat()]) {
      gl.deleteTexture(t.texture);
      gl.deleteFramebuffer(t.frame);
    }
    gl.deleteFramebuffer(targets.samples);
    targets.stores.forEach((s) => gl.deleteRenderbuffer(s));
    targets = null;
  }
  function fitCanvas(): Targets {
    const w = Math.max(Math.round(canvas.clientWidth * sharpness), 1);
    const h = Math.max(Math.round(canvas.clientHeight * sharpness), 1);
    if (targets && w === width && h === height) return targets;
    dropTargets();
    width = canvas.width = w;
    height = canvas.height = h;
    const count = Math.min(4, gl.getParameter(gl.MAX_SAMPLES) as number);
    const samples = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, samples);
    const stores = ([[colourFormat, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]] as const).map(([format, place]) => {
      const store = gl.createRenderbuffer();
      gl.bindRenderbuffer(gl.RENDERBUFFER, store);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, count, format, w, h);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, store);
      return store;
    });
    const part = (k: number) => texture(Math.max(Math.floor(w / k), 1), Math.max(Math.floor(h / k), 1));
    targets = { samples, stores, picture: texture(w, h), blurred: [4, 8, 16].map((k) => [part(k), part(k)]) };
    return targets;
  }

  /* ---------- state ---------- */
  let calm = options.calm;
  let fleet: Uploaded | null = null;
  let clusters: readonly MapCluster[] = [];
  let shown = ''; // what the fleet's drawing was made from
  let detail: Uploaded | null = null;
  let openId = '';
  let openContents: ClusterContents | null = null;
  // From 0 (the map) to 1 (the cluster is open)
  const flight = { now: 0, from: 0, to: 0, start: 0 };
  let hover = -1;
  let camera: ReturnType<typeof lookAt> | null = null;
  const view: View = { x: 0, y: -5, z: 0, yaw: 0.62, pitch: 0.52, dist: 90 };
  const goal: View = { ...view };
  let home: View = { ...view };
  const AXES = Object.keys(view) as (keyof View)[];

  const current = () => detail || fleet;
  const place = (id: string): [number, number] => cell(Math.max(0, clusters.findIndex((c) => c.id === id)), STEP);
  /** Where the camera stands to show all of the map, or of the opened cluster. Narrow pictures look from further up. */
  function homeView(yaw: number): View {
    const aspect = canvas.clientWidth / Math.max(canvas.clientHeight, 1) || 1;
    const fit = Math.max(1, 1.25 / aspect);
    const pitch = aspect < 1 ? 0.9 : 0.52;
    if (detail && flight.to === 1) {
      const [x, z] = place(openId);
      return { x, y: 0, z, yaw, pitch: pitch + 0.05, dist: detail.radius * 2.62 * fit };
    }
    return { x: 0, y: aspect < 1 ? 0 : -5, z: 0, yaw, pitch, dist: Math.max(((fleet?.radius || 30) + 4) * 2.2 * fit, 60) };
  }
  function goHome(yaw = goal.yaw) {
    home = homeView(yaw);
    Object.assign(goal, home);
    refresh();
  }

  /* ---------- drawing ---------- */
  function draw(now: number) {
    const t = fitCanvas();
    const cos = Math.cos(view.pitch);
    const eye: Vec = [view.x + Math.sin(view.yaw) * cos * view.dist, view.y + Math.sin(view.pitch) * view.dist, view.z + Math.cos(view.yaw) * cos * view.dist];
    const c = lookAt(eye, [view.x, view.y, view.z], width / height);
    camera = c;
    const time = calm ? 0.6 : now / 1000;
    const fogThickness = 0.55 / Math.max(view.dist * 1.9, 90);
    const common = ({ program, uniforms }: Program) => {
      gl.useProgram(program);
      gl.uniformMatrix4fv(uniforms.uVP, false, c.matrix);
      return uniforms;
    };

    gl.bindFramebuffer(gl.FRAMEBUFFER, t.samples);
    gl.viewport(0, 0, width, height);
    gl.clearColor(FOG[0], FOG[1], FOG[2], 1);
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.CULL_FACE);

    // The map fades away in the first part of the flight, while the opened cluster rises.
    const groups: { drawing: Uploaded; rise: number; fade: number; skip: number; hover: number }[] = [];
    const opened = flight.now > 0 && fleet ? fleet.things.findIndex((x) => x.kind === 'cluster' && x.cluster.id === openId) : -1;
    if (fleet && flight.now < 1) groups.push({ drawing: fleet, rise: 1, fade: clamp(1 - flight.now * 2.4, 0, 1), skip: opened, hover: detail ? -1 : hover });
    if (detail && flight.now > 0) groups.push({ drawing: detail, rise: flight.now, fade: 1, skip: -1, hover });

    const solids = (flip: 1 | -1) => {
      const u = common(programs.solid);
      gl.uniform3fv(u.uEye, c.eye);
      gl.uniform3fv(u.uFog, FOG);
      gl.uniform1f(u.uFogD, fogThickness);
      gl.uniform1f(u.uFlip, flip);
      gl.uniform1f(u.uTime, time);
      gl.cullFace(flip < 0 ? gl.FRONT : gl.BACK);
      for (const g of groups) {
        gl.uniform1f(u.uRise, g.rise);
        gl.uniform1f(u.uFade, g.fade);
        gl.uniform1f(u.uSkip, g.skip);
        gl.uniform1f(u.uHover, g.hover);
        for (const kind of ['hex', 'box'] as const) {
          gl.bindVertexArray(g.drawing.sent[kind].array);
          gl.drawArraysInstanced(gl.TRIANGLES, 0, CORNERS[kind], g.drawing.sent[kind].count);
        }
      }
    };
    solids(-1); // what the floor mirrors
    gl.clear(gl.DEPTH_BUFFER_BIT);
    gl.disable(gl.CULL_FACE);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const floor = common(programs.floor);
    gl.uniform3fv(floor.uEye, c.eye);
    gl.uniform3fv(floor.uFog, FOG);
    gl.uniform3f(floor.uCenter, view.x, 0, view.z);
    gl.uniform1f(floor.uFogD, fogThickness);
    gl.bindVertexArray(plain);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

    gl.disable(gl.BLEND);
    gl.enable(gl.CULL_FACE);
    solids(1);

    gl.disable(gl.CULL_FACE);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE); // light adds up
    gl.depthMask(false);
    const glow = common(programs.glow);
    gl.uniform3fv(glow.uRight, c.right);
    gl.uniform3fv(glow.uUp, c.up);
    for (const g of groups) {
      gl.uniform1f(glow.uRise, clamp(g.rise * 2 - 1, 0, 1));
      gl.uniform1f(glow.uFade, g.fade);
      gl.uniform1f(glow.uSkip, g.skip);
      gl.bindVertexArray(g.drawing.sent.glow.array);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, g.drawing.sent.glow.count);
    }
    if (detail && flight.now > 0 && detail.sent.line.count) {
      const line = common(programs.line);
      gl.uniform2f(line.uRes, width, height);
      gl.uniform1f(line.uRise, flight.now);
      gl.uniform1f(line.uTime, time);
      gl.bindVertexArray(detail.sent.line.array);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, detail.sent.line.count);
    }
    gl.disable(gl.BLEND);
    gl.disable(gl.DEPTH_TEST);

    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, t.samples);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, t.picture.frame);
    gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.bindVertexArray(plain);
    gl.useProgram(programs.blur.program);
    gl.activeTexture(gl.TEXTURE0);
    let from = t.picture;
    t.blurred.forEach((pair, i) => pair.forEach((to, k) => {
      gl.bindFramebuffer(gl.FRAMEBUFFER, to.frame);
      gl.viewport(0, 0, to.w, to.h);
      gl.bindTexture(gl.TEXTURE_2D, from.texture);
      gl.uniform2f(programs.blur.uniforms.uDir, k === 0 ? 1 / to.w : 0, k === 0 ? 0 : 1 / to.h);
      gl.uniform1f(programs.blur.uniforms.uCut, i === 0 && k === 0 ? 0.32 : 0); // only the bright parts
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      from = to;
    }));
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, width, height);
    gl.useProgram(programs.final.program);
    [t.picture, ...t.blurred.map((pair) => pair[1])].forEach((source, i) => {
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, source.texture);
      gl.uniform1i(programs.final.uniforms[['uTex', 'uB1', 'uB2', 'uB3'][i]], i);
    });
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /* A picture is drawn while something moves or pulses, and once after each change. Otherwise the view rests. */
  let frame = 0;
  let last = 0;
  let lastDrawn = 0;
  let changed = true;
  let pace = 16; // milliseconds between two pictures, averaged
  function tick(now: number) {
    frame = 0;
    const gap = now - last;
    last = now;
    let moving = false;
    if (flight.now !== flight.to) {
      const t = calm ? 1 : clamp((now - flight.start) / FLIGHT_MS, 0, 1);
      flight.now = t >= 1 ? flight.to : mix(flight.from, flight.to, ease(t));
      moving = true;
      if (flight.now === 0 && flight.to === 0) {
        release(detail);
        detail = null;
        openId = '';
        openContents = null;
      }
    }
    const k = calm ? 1 : 1 - Math.exp(-Math.min(gap / 1000, 0.1) * 4.2);
    for (const axis of AXES) {
      const left = goal[axis] - view[axis];
      if (Math.abs(left) > 1e-3) {
        view[axis] += left * k;
        moving = true;
      } else view[axis] = goal[axis];
    }
    const pulsing = !calm && Boolean(current()?.pulsing);
    if (moving || changed || now - lastDrawn > 30) { // pulses alone don't need every picture
      changed = false;
      lastDrawn = now;
      draw(now);
      options.onDraw();
    }
    if (!calm && gap < 1500) {
      pace = mix(pace, Math.min(gap, 400), 0.05);
      if (pace > 45) { // a slow computer gets a smaller picture, then one that rests
        if (pace > 110 || sharpness <= 0.8) calm = true;
        else sharpness = Math.max(0.8, sharpness * 0.8);
        pace = 16;
        changed = true;
      }
    }
    if ((moving || pulsing || changed) && !document.hidden) ask();
  }
  const ask = () => { if (!frame) frame = requestAnimationFrame(tick); };
  function refresh() {
    changed = true;
    if (!frame) last = performance.now(); // it rested: that wasn't a slow picture
    ask();
  }

  /* ---------- pointing, turning, zooming ---------- */
  function under([px, py]: [number, number]): number {
    if (!camera) return -1;
    const reach = Math.tan(FIELD_OF_VIEW / 2);
    const nx = (((px / canvas.clientWidth) * 2 - 1) * reach * width) / height;
    const ny = (1 - (py / canvas.clientHeight) * 2) * reach;
    const { eye, forward, right, up } = camera;
    const ray = unit([0, 1, 2].map((i) => forward[i] + right[i] * nx + up[i] * ny) as Vec);
    let best = -1;
    let nearest = Infinity;
    (current()?.things || []).forEach((t, i) => {
      let enter = 0;
      let leave = Infinity;
      for (const [o, d, low, high] of [[eye[0], ray[0], t.x - t.w, t.x + t.w], [eye[1], ray[1], t.y, t.y + t.h], [eye[2], ray[2], t.z - t.d, t.z + t.d]]) {
        enter = Math.max(enter, Math.min((low - o) / d, (high - o) / d));
        leave = Math.min(leave, Math.max((low - o) / d, (high - o) / d));
      }
      if (enter <= leave && enter < nearest) {
        nearest = enter;
        best = i;
      }
    });
    return best;
  }
  function setHover(index: number) {
    if (index === hover) return;
    hover = index;
    canvas.style.cursor = index >= 0 ? 'pointer' : '';
    options.onHover(current()?.things[index] || null);
    refresh();
  }
  function limit() {
    const reach = current()?.radius || 0;
    goal.pitch = clamp(goal.pitch, 0.12, 1.35);
    goal.dist = clamp(goal.dist, 14, home.dist * 1.7);
    goal.x = clamp(goal.x, home.x - reach, home.x + reach);
    goal.z = clamp(goal.z, home.z - reach, home.z + reach);
    refresh();
  }
  const pointers = new Map<number, [number, number]>();
  let moved = 0;
  let spread = 0;
  const at = (e: PointerEvent): [number, number] => {
    const r = canvas.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  function pointerMove(e: PointerEvent) {
    const now = at(e);
    const before = pointers.get(e.pointerId);
    if (!before) {
      if (e.pointerType !== 'touch') setHover(under(now));
      return;
    }
    const dx = now[0] - before[0];
    const dy = now[1] - before[1];
    pointers.set(e.pointerId, now);
    moved += Math.abs(dx) + Math.abs(dy);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const apart = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1;
      if (spread) goal.dist *= spread / apart;
      spread = apart;
    }
    if (pointers.size === 2 || e.shiftKey || e.buttons === 2) {
      const step = (view.dist * 0.0011) / pointers.size;
      goal.x -= (Math.cos(view.yaw) * dx + Math.sin(view.yaw) * dy) * step;
      goal.z -= (-Math.sin(view.yaw) * dx + Math.cos(view.yaw) * dy) * step;
    } else if (moved > 5) {
      goal.yaw -= dx * 0.006;
      goal.pitch += dy * 0.004;
    }
    limit();
  }
  const stop = new AbortController();
  const listen = { signal: stop.signal };
  canvas.addEventListener('pointerdown', (e) => {
    canvas.setPointerCapture?.(e.pointerId);
    pointers.set(e.pointerId, at(e));
    moved = 0;
    spread = 0;
  }, listen);
  canvas.addEventListener('pointermove', pointerMove, listen);
  canvas.addEventListener('pointerup', (e) => {
    const down = pointers.delete(e.pointerId);
    if (!down || moved >= 8 || e.button !== 0) return;
    const index = under(at(e));
    setHover(index);
    const thing = current()?.things[index];
    if (thing) options.onPick(thing);
  }, listen);
  canvas.addEventListener('pointercancel', (e) => { pointers.delete(e.pointerId); }, listen);
  canvas.addEventListener('pointerleave', (e) => { if (!pointers.size && e.pointerType !== 'touch') setHover(-1); }, listen);
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    goal.dist *= Math.exp(clamp(e.deltaY, -120, 120) * 0.0014);
    limit();
  }, { ...listen, passive: false });
  canvas.addEventListener('contextmenu', (e) => e.preventDefault(), listen);
  canvas.addEventListener('webglcontextlost', () => options.onLost(), listen);
  document.addEventListener('visibilitychange', refresh, listen);
  const resized = new ResizeObserver(() => {
    const untouched = AXES.every((axis) => goal[axis] === home[axis]);
    home = homeView(home.yaw);
    if (untouched) Object.assign(goal, home);
    refresh();
  });
  resized.observe(canvas);

  /** After a newer report the pointer is still on the same thing, if it is still there. */
  function replace(make: () => void) {
    const key = current()?.things[hover]?.key;
    make();
    const index = key ? current()?.things.findIndex((t) => t.key === key) ?? -1 : -1;
    hover = index;
    if (key) options.onHover(current()?.things[index] || null);
  }
  function showDetail(contents: ClusterContents) {
    release(detail);
    openContents = contents;
    detail = upload(moveDrawing(buildCluster(contents, options.tones), ...place(openId)));
  }

  return {
    setFleet(next) {
      const made = JSON.stringify(next);
      if (made === shown) return;
      const first = shown === '';
      const before = openId ? place(openId) : null;
      shown = made;
      clusters = next;
      replace(() => {
        const size = fleet?.radius;
        release(fleet);
        fleet = upload(buildFleet(next, options.tones));
        const after = openId ? place(openId) : null;
        if (before && after && openContents && String(before) !== String(after)) { // the opened cluster's place changed
          showDetail(openContents);
          goHome();
        } else if (!detail && size !== fleet.radius) goHome();
      });
      if (first) Object.assign(view, goal);
      refresh();
    },
    open(id, contents) {
      if (id === openId && detail && flight.to === 1) {
        replace(() => showDetail(contents));
        refresh();
        return;
      }
      setHover(-1);
      openId = id;
      showDetail(contents);
      Object.assign(flight, { from: 0, now: 1e-4, to: 1, start: performance.now() });
      goHome(goal.yaw + 0.5);
    },
    close() {
      if (!detail || flight.to === 0) return;
      setHover(-1);
      Object.assign(flight, { from: flight.now, to: 0, start: performance.now() });
      goHome(goal.yaw - 0.5);
    },
    zoom(factor) { goal.dist *= factor; limit(); },
    turn(angle) { goal.yaw += angle; limit(); },
    reset() { goHome(home.yaw); },
    setCalm(next) { calm = next; refresh(); },
    get labels() {
      if (detail) return flight.to === 1 && flight.now > 0.75 ? detail.labels : [];
      return fleet?.labels || [];
    },
    project(x, y, z) {
      if (!camera) return null;
      const m = camera.matrix;
      const w = m[3] * x + m[7] * y + m[11] * z + m[15];
      if (w <= 0) return null;
      return [((m[0] * x + m[4] * y + m[8] * z + m[12]) / w / 2 + 0.5) * canvas.clientWidth, (0.5 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / w / 2) * canvas.clientHeight, w];
    },
    destroy() {
      stop.abort();
      resized.disconnect();
      cancelAnimationFrame(frame);
      frame = -1; // nothing asks for another picture
      release(fleet);
      release(detail);
      dropTargets();
      gl.getExtension('WEBGL_lose_context')?.loseContext(); // browsers allow only a few at a time
    },
  };
}
