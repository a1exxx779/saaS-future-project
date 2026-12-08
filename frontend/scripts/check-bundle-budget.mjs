#!/usr/bin/env node
// Bundle-size budget gate (PR G-3).
//
// Reads the built dist/index.html, finds every JS chunk the browser fetches before
// first paint (the entry <script> plus each <link rel="modulepreload">), and checks:
//   * the entry chunk's raw size,
//   * the gzipped total of all eagerly loaded JS,
//   * the raw size of the single largest lazy chunk.
// Limits live in bundle-budget.json. Run after `npm run build`:
//   node scripts/check-bundle-budget.mjs
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { join, dirname, basename } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const dist = join(root, 'dist');
const budget = JSON.parse(readFileSync(join(root, 'bundle-budget.json'), 'utf8'));

let html;
try {
  html = readFileSync(join(dist, 'index.html'), 'utf8');
} catch {
  console.error('dist/index.html not found: run `npm run build` first.');
  process.exit(2);
}

const entryMatch = html.match(/<script[^>]+type="module"[^>]+src="\/assets\/([^"]+\.js)"/);
if (!entryMatch) {
  console.error('Could not find the entry <script type="module"> in dist/index.html.');
  process.exit(2);
}
const entry = entryMatch[1];
const preloads = [...html.matchAll(/<link[^>]+rel="modulepreload"[^>]+href="\/assets\/([^"]+\.js)"/g)].map((m) => m[1]);
const eager = new Set([entry, ...preloads]);

const assets = join(dist, 'assets');
const kb = (n) => `${(n / 1024).toFixed(1)} kB`;
const sizeOf = (f) => statSync(join(assets, f)).size;
const gzOf = (f) => gzipSync(readFileSync(join(assets, f)), { level: 9 }).length;

const entryRaw = sizeOf(entry);
const eagerGzip = [...eager].reduce((sum, f) => sum + gzOf(f), 0);
const lazy = readdirSync(assets).filter((f) => f.endsWith('.js') && !eager.has(f));
const largestLazy = lazy.map((f) => ({ f, size: sizeOf(f) })).sort((a, b) => b.size - a.size)[0];

const checks = [
  ['entry chunk (raw)', entryRaw, budget.entryMaxKb * 1024, basename(entry)],
  ['eager JS total (gzip)', eagerGzip, budget.eagerGzipMaxKb * 1024, [...eager].join(', ')],
];
if (largestLazy) {
  checks.push(['largest lazy chunk (raw)', largestLazy.size, budget.lazyChunkMaxKb * 1024, largestLazy.f]);
}

let failed = false;
for (const [label, actual, limit, detail] of checks) {
  const ok = actual <= limit;
  failed ||= !ok;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${label}: ${kb(actual)} / budget ${kb(limit)}  (${detail})`);
}
if (failed) {
  console.error(
    '\nBundle budget exceeded. Code-split the new dependency (React.lazy / dynamic import) ' +
      'or, if the growth is intended, raise the limit in frontend/bundle-budget.json with a reason in the PR.',
  );
  process.exit(1);
}
