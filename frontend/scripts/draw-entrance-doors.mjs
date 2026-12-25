#!/usr/bin/env node
// Draws the doors of the sign-in screen (src/assets/entrance/*.webp).
//
// The door and its lock are described as relief: a function gives the height of the metal at every point. That relief
// is then lit: bevels, bolts, shadows, reflections, wear. Each part becomes two pictures: the metal under the lamp
// above it, and the cyan light alone (from the seam, the lock's slot and the strips), which the page fades up and down.
// There is one door: the page mirrors it for the other half.
//
// Only needed to change the look. From the repository's root (it uses the Chromium that Playwright installed):
//   node frontend/scripts/draw-entrance-doors.mjs           # about a minute
//   node frontend/scripts/draw-entrance-doors.mjs --draft   # a small, quick version, to try something out
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const self = fileURLToPath(import.meta.url);
const outDir = join(dirname(self), '..', 'src', 'assets', 'entrance');

const LY = 0.265; // height of the lock's centre, in door heights
const clamp = (x, a = 0, b = 1) => (x < a ? a : x > b ? b : x);
const mix = (a, b, t) => a + (b - a) * t;
const ss = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

// --- noise
const hash = (x, y) => { let n = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263); n = Math.imul(n ^ (n >>> 13), 1274126177); return ((n ^ (n >>> 16)) >>> 0) / 4294967295; };
const vn = (x, y) => {
  const i = Math.floor(x), j = Math.floor(y); let f = x - i, g = y - j; f = f * f * (3 - 2 * f); g = g * g * (3 - 2 * g);
  return mix(mix(hash(i, j), hash(i + 1, j), f), mix(hash(i, j + 1), hash(i + 1, j + 1), f), g);
};
const fbm = (x, y, o = 4) => { let s = 0, a = 0.5, n = 0; for (let i = 0; i < o; i++) { s += a * vn(x, y); n += a; x = x * 2.03 + 17.1; y = y * 2.03 + 9.7; a *= 0.5; } return s / n; };

// --- shapes (signed distance, negative inside)
const box = (x, y, cx, cy, hx, hy) => { const a = Math.abs(x - cx) - hx, b = Math.abs(y - cy) - hy; return Math.max(a, b) <= 0 ? Math.max(a, b) : Math.hypot(Math.max(a, 0), Math.max(b, 0)); };
const cut = (x, y, x0, y0, x1, y1, c) => { // box with cut corners
  const px = Math.abs(x - (x0 + x1) / 2), py = Math.abs(y - (y0 + y1) / 2), hx = (x1 - x0) / 2, hy = (y1 - y0) / 2;
  return Math.max(px - hx, py - hy, (px + py - (hx + hy - c)) * Math.SQRT1_2);
};
const seg = (x, y, ax, ay, bx, by) => { const dx = bx - ax, dy = by - ay, t = clamp(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)); return Math.hypot(x - ax - dx * t, y - ay - dy * t); };
const hex = (x, y, r) => { x = Math.abs(x); y = Math.abs(y); return Math.max(x * 0.8660254 + y * 0.5, y) - r; };
const up = (d, h) => clamp(-d, 0, h);

const bolts = [];
const addBolt = (x, y, r = 0.0078) => bolts.push([x, y, r]);
for (let i = 0; i < 16; i++) { const a = ((i + 0.5) / 16) * Math.PI * 2; const x = Math.cos(a) * 0.181; if (x > 0.01) addBolt(x, LY + Math.sin(a) * 0.181, 0.0082); }
for (const y of [0.06, 0.53, 0.6, 0.94]) for (const x of [0.128, 0.612]) addBolt(x, y);
for (const y of [0.075, 0.46, 0.54, 0.925]) for (const x of [0.79, 0.975, 1.035, 1.24]) addBolt(x, y);
for (const x of [0.345, 0.575]) for (const s of [-1, 1]) addBolt(x, LY + s * 0.047, 0.006);

/** Height of the door at u (distance from the seam) and v (from the top); door height = 1. Also writes the material. */
const M = { paint: 1, glow: 0, dark: 0 }; // painted or bare metal, gives light, how dark
function door(u, v) {
  M.paint = 1; M.glow = 0; M.dark = 0;
  const r = Math.hypot(u, v - LY), dv = v - LY;
  let h = 0;
  // the big inner plate, round the lock
  let d = Math.max(cut(u, v, 0.098, 0.03, 0.645, 0.97, 0.05), 0.236 - r);
  h += up(d, 0.013);
  // split line between its upper and lower half, with a step
  const line = Math.min(seg(u, v, 0.09, 0.565, 0.3, 0.565), seg(u, v, 0.3, 0.565, 0.335, 0.53), seg(u, v, 0.335, 0.53, 0.66, 0.53)) - 0.0032;
  h -= up(line, 0.011);
  // upper inset panel
  d = cut(u, v, 0.3, 0.075, 0.6, 0.165, 0.022);
  h -= up(d, 0.006);
  d = cut(u, v, 0.315, 0.09, 0.585, 0.15, 0.014);
  h += up(d, 0.0045);
  if (d < -0.004 && u > 0.44) { const s = ((u + v) / 0.019) % 1; h -= 0.003 * ss(0.5, 0.62, s) * ss(1, 0.9, s); }
  // panel under the bar
  d = cut(u, v, 0.3, 0.355, 0.6, 0.485, 0.026);
  h -= up(d, 0.005);
  for (let i = 0; i < 6; i++) h -= up(box(u, v, 0.345 + i * 0.026, 0.42, 0.006, 0.03) - 0.002, 0.007);
  d = cut(u, v, 0.51, 0.385, 0.575, 0.455, 0.012); h += up(d, 0.007);
  // the locking bar: a round bar in a channel, held by two clamps
  d = cut(u, v, 0.215, LY - 0.043, 0.668, LY + 0.043, 0.012);
  if (r > 0.232) {
    h -= up(d, 0.017);
    if (u > 0.2 && u < 0.66 && Math.abs(dv) < 0.0265) { h = Math.max(h, -0.006 + Math.sqrt(0.0265 * 0.0265 - dv * dv)); if (Math.abs(dv) < 0.0262) M.paint = 0; const s = Math.abs(u - 0.46); if (s < 0.05) h -= 0.0022 * ss(0.35, 0.5, Math.abs((((u - 0.46) / 0.0115) % 1 + 1) % 1 - 0.5) * 2); }
    for (const cx of [0.345, 0.575]) { const c = cut(u, v, cx - 0.026, LY - 0.06, cx + 0.026, LY + 0.06, 0.01); if (c < 0) { h = Math.max(h, 0.013 + up(c, 0.017)); M.paint = 1; } }
  }
  // the louvres
  d = cut(u, v, 0.235, 0.64, 0.565, 0.905, 0.03);
  if (d < 0) { h -= up(d, 0.013); if (d < -0.012) { const s = (((v - 0.64) / 0.0265) % 1 + 1) % 1; h += 0.0125 * ss(0, 0.8, s) * ss(1, 0.93, s); M.dark = 0.25 * (1 - s); } }
  // raised rim round them
  h += up(Math.abs(d - 0.007) - 0.005, 0.0035);
  // the block along the seam
  d = Math.max(cut(u, v, -0.08, 0.012, 0.074, 0.988, 0.02), 0.238 - r);
  h += up(d, 0.021);
  if (u < 0.074 && r > 0.25) {
    const k = (((v - 0.02) / 0.0885) % 1 + 1) % 1 * 0.0885;
    h -= up(cut(u, k, 0.02, 0.012, 0.054, 0.0765, 0.008), 0.0075);
    if (u > 0.026 && u < 0.048 && k > 0.02 && k < 0.069) { const s = (((u + k) / 0.0145) % 1 + 1) % 1; h += 0.0036 * ss(0.42, 0.55, s) * ss(1, 0.88, s); }
  }
  // the collar of the lock
  if (r < 0.236) {
    h = 0;
    h += up(r - 0.23, 0.007);
    h += up(Math.abs(r - 0.181) - 0.032, 0.022);
    // cut-outs in the collar on the diagonals
    for (const a of [-Math.PI / 4, Math.PI / 4]) { const ca = Math.cos(a), sa = Math.sin(a), x = u * ca + dv * sa, y = -u * sa + dv * ca; h -= up(Math.max(Math.abs(y) - 0.021, Math.abs(x - 0.215) - 0.018), 0.013); }
    h -= up(Math.abs(r - 0.163) - 0.0016, 0.004);
    h += up(Math.abs(r - 0.1435) - 0.004, 0.006);
    if (r < 0.139) { h = -0.02; M.dark = 0.75; }
    if (r > 0.15 && r < 0.213) M.paint = 0.82;
  }
  // rubber lip on the seam itself
  if (u < 0.0055) { h -= 0.007 * ss(0.0055, 0.002, u); M.dark = 0.6; }
  // outer groove with a lamp in it
  d = box(u, v, 0.706, 0.5, 0.026, 0.6); h -= up(d, 0.016);
  for (const [a, b] of [[0.1, 0.43], [0.57, 0.9]]) {
    const c = box(u, v, 0.706, (a + b) / 2, 0.011, (b - a) / 2) - 0.004; h += up(c, 0.009);
    const g = box(u, v, 0.706, (a + b) / 2, 0.0035, (b - a) / 2 - 0.012); h -= up(g - 0.001, 0.004); if (g < 0.0004) M.glow = 1;
  }
  // outer plates
  for (const [x0, x1] of [[0.757, 1.004], [1.01, 1.3]]) for (const [y0, y1] of [[0.045, 0.494], [0.506, 0.955]]) {
    d = cut(u, v, x0, y0, x1, y1, 0.03); h += up(d, 0.013);
    d = cut(u, v, x0 + 0.055, y0 + 0.07, x1 - 0.055, y1 - 0.07, 0.025); h -= up(d, 0.0045);
  }
  for (const [x, y, br] of bolts) {
    if (Math.abs(u - x) > 0.02 || Math.abs(v - y) > 0.02) continue;
    const q = Math.hypot(u - x, v - y);
    h -= up(q - br * 1.65, 0.0026);
    const c = hex(u - x, v - y, br); if (c < 0) { h += up(c, 0.0052); h -= up(hex(v - y, u - x, br * 0.48), 0.004); M.paint = 0; }
  }
  return h;
}

/** The lock's turning disc, centre 0,0, radius 0.136. Its slot is a line through the middle. */
const LR = 0.136;
function lock(x, y) {
  M.paint = 0.15; M.glow = 0; M.dark = 0;
  const r = Math.hypot(x, y), a = Math.atan2(y, x);
  let h = up(r - LR, 0.012);
  if (r > 0.118) { const s = (((a / (Math.PI * 2)) * 72) % 1 + 1) % 1; h -= 0.003 * ss(0.3, 0.45, s) * ss(1, 0.85, s) * ss(0.12, 0.124, r); }
  h -= up(Math.abs(r - 0.112) - 0.004, 0.007);
  // six pockets between spokes
  const k = Math.PI / 3, b = ((a % k) + k) % k - k / 2; // slot on 0: spokes at 0, 60, 120
  const px = r * Math.cos(b), py = r * Math.sin(b);
  let d = Math.max(r - 0.1, 0.056 - r, Math.abs(py) - (px * 0.5774 - 0.0135)); h -= up(d, 0.013);
  if (d < -0.002) { M.dark = 0.35; M.paint = 1; }
  // hub
  d = r - 0.047; if (d < 0) { h = 0.012 + up(d, 0.013); h -= up(Math.abs(r - 0.036) - 0.0016, 0.004); M.paint = 0; }
  // the two jaws along the slot
  d = cut(Math.abs(x), Math.abs(y), 0.03, -0.03, 0.105, 0.0155, 0.006); if (d < 0) { h = Math.max(h, 0.012 + up(d, 0.009)); M.paint = 0; }
  for (const s of [-1, 1]) for (const t of [-1, 1]) { const q = hex(x - s * 0.094, y - t * 0.0095, 0.003); if (q < 0) h += up(q, 0.0022); }
  // the slot
  const g = Math.max(Math.abs(y) - 0.0036, r - 0.1255); h -= up(g, 0.013); if (g < -0.0006) M.glow = 1;
  return h;
}

// --- light
const norm = (v) => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
/** The room the metal reflects: a long lamp above, a dim one lower, dark floor. */
function room(x, y, z, rough) {
  const w = 0.05 + rough * 0.5;
  const strip = Math.exp(-(((y + 0.30 + x * 0.14) / w) ** 2)) * 1.25 * (0.35 + 0.65 * Math.exp(-((x / 0.75) ** 2)));
  const low = Math.exp(-(((y - 0.42 - x * 0.1) / (w * 0.8)) ** 2)) * 0.28;
  const side = Math.exp(-(((Math.abs(x) - 0.7) / w) ** 2)) * 0.32;
  return 0.03 + strip + low + side + 0.32 * ss(0.15, -0.9, y);
}

function shade(w, h, y0, y1, kind) {
  const isDoor = kind === 'door', S = isDoor ? h : h / (2 * 0.139);
  const f = isDoor ? door : lock, eps = 1 / S, m = Math.ceil(0.037 * S), gw = w + 2 * m, gh = y1 - y0 + 2 * m;
  const G = new Float32Array(gw * gh), P0 = new Float32Array(gw * gh), GL = new Uint8Array(gw * gh), DK = new Float32Array(gw * gh);
  const pos = (i, j) => (isDoor ? [(w - i - 0.5) / S, (j + 0.5) / S] : [(i + 0.5) / S - 0.139, (j + 0.5) / S - 0.139]);
  const A = new Float32Array(w * (y1 - y0) * 4), B = new Float32Array(w * (y1 - y0) * 4);
  for (let j = 0; j < gh; j++) for (let i = 0; i < gw; i++) { const [u, v] = pos(i - m, j - m + y0), o = j * gw + i; G[o] = f(isDoor ? Math.abs(u) : u, v); P0[o] = M.paint; GL[o] = M.glow; DK[o] = M.dark; }
  // Occlusion and curvature need a neighbourhood: a coarse grid of samples round each point.
  const ring = []; for (const R of [0.0035, 0.009, 0.02]) for (let i = 0; i < 8; i++) { const a = ((i + (R > 0.004 ? 0.5 : 0)) / 8) * Math.PI * 2; ring.push([Math.round(Math.sin(a) * R * S) * gw + Math.round(Math.cos(a) * R * S), 0, R]); }
  for (let j = y0; j < y1; j++) for (let i = 0; i < w; i++) {
    const [u, v] = pos(i, j);
    if (!isDoor && Math.hypot(u, v) > LR + 0.001) continue;
    const o0 = (j - y0 + m) * gw + i + m, H = G[o0], paint0 = P0[o0], glow = GL[o0], dark = DK[o0];
    let nx = -(G[o0 + 1] - G[o0 - 1]) / (2 * eps), ny = -(G[o0 + gw] - G[o0 - gw]) / (2 * eps);
    let ao = 0, curv = 0;
    for (const [dx, , R] of ring) { const q = G[o0 + dx] - H; ao += clamp(q / R, 0, 1.4); if (R < 0.004) curv += clamp(-q / R, -1, 1); }
    ao = Math.exp(-ao * 0.105); curv = curv / 8;
    const wx = (isDoor ? -u : u), wy = isDoor ? v : v + LY; // place in the room
    // wear and dirt
    const n1 = fbm(u * 9 + 3, v * 9, 5), n2 = fbm(u * 60, v * 60 + 7, 3), streak = fbm(u * 70, v * 3.2, 4);
    let wear = ss(0.1, 0.42, curv * (0.45 + n2 * 1.1)) * ss(0.25, 0.6, n1 + 0.12);
    // scratches: long thin lines, seldom
    let scr = 0; for (let k = 0; k < 3; k++) { const an = 0.35 + k * 1.15, c = Math.cos(an), s = Math.sin(an), p = (u * c + v * s) * 95 + k * 31, q = (-u * s + v * c) * 5, id = Math.floor(p); const on = hash(id, Math.floor(q) + k * 77); if (on > 0.988) { const m = Math.abs(p - id - 0.5 - (vn(q * 3, id) - 0.5) * 0.4); scr = Math.max(scr, ss(0.05, 0.012, m) * ss(0, 0.25, q - Math.floor(q)) * ss(1, 0.7, q - Math.floor(q))); } }
    const bare = clamp(Math.max(1 - paint0, wear, scr * 0.3));
    const grain = (hash(i, j) - 0.5), brushed = (vn(u * 26, v * 900) - 0.5);
    nx += grain * 0.03 + (n2 - 0.5) * 0.05; ny += grain * 0.02 + (n2 - 0.5) * 0.05 + (paint0 < 0.5 ? brushed * 0.12 : brushed * 0.025);
    if (!isDoor && paint0 < 0.5) { const r = Math.hypot(u, v) || 1, b = (vn(r * 900, 3) - 0.5) * 0.16; nx += (u / r) * b; ny += (v / r) * b; }
    const N = norm([nx, ny, 1]);
    const V = norm([-wx, 0.46 - wy, 1.55]);
    const nv = clamp(N[0] * V[0] + N[1] * V[1] + N[2] * V[2]);
    const R = [2 * nv * N[0] - V[0], 2 * nv * N[1] - V[1], 2 * nv * N[2] - V[2]];
    const rough = mix(0.42, 0.24, bare) + (n1 - 0.5) * 0.18;
    // the lamp over the door; its shadow is walked through the relief
    const L = [-wx * 0.75 + (isDoor ? -0.12 : 0), -0.5 - wy * 0.62, 0.85], Ln = norm(L);
    let sh = 1; { const st = 0.0026, kx = Ln[0] / Ln[2], ky = Ln[1] / Ln[2], l = Math.hypot(kx, ky) || 1; for (let s = 1; s <= 13; s++) { const t = st * s; const q = G[o0 + Math.round((ky / l) * t * S) * gw + Math.round((kx / l) * t * S)] - (H + t / l); if (q > 0) sh = Math.min(sh, 1 - clamp(q / 0.0022)); } }
    const dl = clamp(N[0] * Ln[0] + N[1] * Ln[1] + N[2] * Ln[2]);
    const Hf = norm([Ln[0] + V[0], Ln[1] + V[1], Ln[2] + V[2]]), nh = clamp(N[0] * Hf[0] + N[1] * Hf[1] + N[2] * Hf[2]);
    const sp = Math.pow(nh, mix(26, 90, bare)) * mix(0.5, 1.5, bare);
    const pool = 0.1 + 1.0 * Math.exp(-((wx / 0.62) ** 2) - (((wy - 0.12) / 0.5) ** 2));
    const dirt = 1 - 0.5 * clamp((1 - ao) * 1.5 * (0.5 + streak)) - 0.22 * ss(0.5, 0.75, streak) * paint0;
    const base = [mix(0.020, 0.115, bare), mix(0.028, 0.135, bare), mix(0.046, 0.175, bare)];
    const f0 = mix(0.05, 0.34, bare), fres = f0 + (1 - f0) * Math.pow(1 - nv, 5);
    const env = room(R[0], R[1], R[2], rough);
    const tone = (0.8 + 0.4 * n1);
    const tint = [0.74, 0.92, 1.2];
    const off = (j - y0) * w + i;
    for (let c = 0; c < 3; c++) {
      const diff = base[c] * (dl * sh * pool * 2.5 + 0.34 * ao) * (1 - 0.55 * bare) * tone;
      const spec = (env * fres * mix(1, 1.15, bare) * ao * ao * (0.16 + 0.62 * pool) + sp * sh * pool * mix(0.16, 0.6, bare)) * tint[c];
      A[off * 4 + c] = (diff + spec) * dirt * (1 - dark * 0.75);
    }
    A[off * 4 + 3] = 1;
    // second picture: only the light that comes through the seam and out of the lamps
    let e = 0;
    const lit = (lx, ly, lz, pw, soft) => { const D = Math.hypot(lx, ly, lz), l = [lx / D, ly / D, lz / D]; const nd = clamp(N[0] * l[0] + N[1] * l[1] + N[2] * l[2]); const hh = norm([l[0] + V[0], l[1] + V[1], l[2] + V[2]]); const s = Math.pow(clamp(N[0] * hh[0] + N[1] * hh[1] + N[2] * hh[2]), 34); return pw * (nd * mix(0.5, 0.75, bare) + s * mix(0.7, 2.4, bare)) / (D / soft + (D / soft) ** 2); };
    if (isDoor) {
      e += lit(u + 0.004, 0, 0.05 - H, 0.62, 0.05);
      const rl = Math.hypot(u, v - LY); if (rl < 0.6) e += lit(u, LY - v, 0.07 - H, 0.34, 0.1) * ss(0.6, 0.2, rl);
      const vy = v < 0.5 ? clamp(v, 0.112, 0.418) : clamp(v, 0.582, 0.888); e += lit(u - 0.706, vy - v, 0.012 - H, 0.42, 0.022);
      e += 1.6 * ss(0.0075, 0, u);
    } else {
      e += lit(clamp(u, -0.12, 0.12) - u, -v, 0.03 - H, 0.55, 0.045);
    }
    e *= ao * (1 - dark * 0.4);
    if (glow) e = 2.6;
    B[off * 4 + 3] = e;
  }
  return [A, B];
}

if (!isMainThread) {
  const { w, h, y0, y1, kind } = workerData; const [A, B] = shade(w, h, y0, y1, kind);
  parentPort.postMessage([A, B], [A.buffer, B.buffer]);
} else {
  const draft = process.argv.includes('--draft');
  const H = draft ? 910 : 1302, SS = draft ? 1 : 2; // each point is the mean of SS x SS samples
  const film = (x) => clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14)); // filmic curve
  const srgb = (x) => Math.round(255 * (x <= 0.0031308 ? 12.92 * x : 1.055 * Math.pow(x, 1 / 2.4) - 0.055));

  /** The metal and the light of one part, as RGBA. The rows are shared out between worker threads. */
  const draw = async (kind, W, h1) => {
    const w = W * SS, h = h1 * SS, rows = 32, parts = [];
    for (let i = 0; i < rows; i++) parts.push([Math.floor((h * i) / rows), Math.floor((h * (i + 1)) / rows)]);
    const res = new Array(rows);
    let next = 0;
    const work = async () => {
      while (next < rows) {
        const k = next++;
        res[k] = await new Promise((resolve, reject) => {
          const t = new Worker(self, { workerData: { w, h, y0: parts[k][0], y1: parts[k][1], kind } });
          t.on('message', resolve);
          t.on('error', reject);
        });
      }
    };
    await Promise.all(Array.from({ length: 12 }, work));
    const metal = Buffer.alloc(W * h1 * 4), light = Buffer.alloc(W * h1 * 4), n = SS * SS;
    for (let j = 0; j < h1; j++) for (let i = 0; i < W; i++) {
      let r = 0, g = 0, b = 0, a = 0, e = 0;
      for (let q = 0; q < SS; q++) for (let p = 0; p < SS; p++) {
        const y = j * SS + q, k = parts.findIndex(([s, t]) => y >= s && y < t), o = ((y - parts[k][0]) * w + i * SS + p) * 4;
        const [P, Q] = res[k];
        r += film(P[o] * 0.95); g += film(P[o + 1] * 0.95); b += film(P[o + 2] * 0.95); a += P[o + 3]; e += 1 - Math.exp(-Q[o + 3] * 1.25);
      }
      const o = (j * W + i) * 4, m = a || 1;
      metal.set([srgb(r / m), srgb(g / m), srgb(b / m), Math.round((255 * a) / n)], o);
      e /= n;
      const hot = ss(0.62, 1, e); // cyan, white where it is strongest
      light.set([Math.round(mix(32, 214, hot)), Math.round(mix(205, 250, hot)), Math.round(mix(245, 255, hot)), Math.round(255 * Math.pow(clamp(e), 1.05) * (a / n))], o);
    }
    return { W, H: h1, metal, light };
  };

  const { chromium } = await import('@playwright/test');
  const browser = await chromium.launch();
  const page = await browser.newPage();
  /** Writes RGBA as WebP, `size` times as large. */
  const save = async (name, data, W, h1, size, quality) => {
    const url = await page.evaluate(async ([raw, W, H, size, quality]) => {
      const bytes = Uint8ClampedArray.from(atob(raw), (c) => c.charCodeAt(0));
      const full = document.createElement('canvas'); full.width = W; full.height = H;
      full.getContext('2d').putImageData(new ImageData(bytes, W, H), 0, 0);
      const out = document.createElement('canvas'); out.width = Math.round(W * size); out.height = Math.round(H * size);
      const c = out.getContext('2d'); c.imageSmoothingQuality = 'high'; c.drawImage(full, 0, 0, out.width, out.height);
      return out.toDataURL('image/webp', quality);
    }, [data.toString('base64'), W, h1, size, quality]);
    const file = Buffer.from(url.split(',')[1], 'base64');
    writeFileSync(join(outDir, name), file);
    console.log(`${name}: ${Math.round(file.length / 1024)} kB`);
  };
  mkdirSync(outDir, { recursive: true });
  const door = await draw('door', Math.round(H * 1.25), H);
  const lock = await draw('lock', Math.round(H * 0.39), Math.round(H * 0.39));
  // The light is soft, so it is kept smaller than the metal: half the bytes, no visible difference.
  await save('door.webp', door.metal, door.W, door.H, 1, 0.8);
  await save('door-light.webp', door.light, door.W, door.H, 0.55, 0.7);
  await save('lock.webp', lock.metal, lock.W, lock.H, 1, 0.8);
  await save('lock-light.webp', lock.light, lock.W, lock.H, 0.6, 0.7);
  await browser.close();
}
