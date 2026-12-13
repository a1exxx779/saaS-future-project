#!/usr/bin/env node
// Frontend test coverage as Markdown (v4 item 16, part C), for the CI job summary.
//
// Reads coverage/coverage-summary.json, which `npm run test:coverage` writes, and prints the totals, each folder,
// and the least covered files. The floors that fail the run are in vite.config.js (test.coverage.thresholds);
// this script only reports.
//   node scripts/coverage-summary.mjs            # Markdown on stdout
//   node scripts/coverage-summary.mjs --files 25 # how many of the least covered files to list (default 15)
import { readFileSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const METRICS = ['lines', 'statements', 'functions', 'branches'];

let summary;
try {
  summary = JSON.parse(readFileSync(join(root, 'coverage', 'coverage-summary.json'), 'utf8'));
} catch {
  console.error('coverage/coverage-summary.json not found: run `npm run test:coverage` first.');
  process.exit(2);
}

const args = process.argv.slice(2);
const filesArg = args.indexOf('--files');
const fileCount = filesArg >= 0 ? Number(args[filesArg + 1]) : 15;
if (!Number.isInteger(fileCount) || fileCount < 0) {
  console.error('--files needs a whole number.');
  process.exit(2);
}

const pct = (covered, total) => (total === 0 ? '–' : `${((100 * covered) / total).toFixed(1)}%`);
const row = (cells) => `| ${cells.join(' | ')} |`;
const header = (first) => [row([first, ...METRICS.map((m) => m[0].toUpperCase() + m.slice(1))]), row([':--', ...METRICS.map(() => '--:')])];

const files = Object.entries(summary)
  .filter(([path]) => path !== 'total')
  .map(([path, data]) => ({ path: relative(root, path).replaceAll('\\', '/'), data }));

// Each folder under src/ (files directly in src/ count as "src").
const folders = new Map();
for (const { path, data } of files) {
  const parts = path.split('/');
  const folder = parts.length > 2 ? `${parts[0]}/${parts[1]}` : parts[0];
  const sums = folders.get(folder) ?? Object.fromEntries(METRICS.map((m) => [m, { covered: 0, total: 0 }]));
  for (const m of METRICS) {
    sums[m].covered += data[m].covered;
    sums[m].total += data[m].total;
  }
  folders.set(folder, sums);
}

const out = ['## Frontend test coverage', ''];
const total = summary.total;
out.push(...header(''), row(['**All files**', ...METRICS.map((m) => `**${pct(total[m].covered, total[m].total)}**`)]), '');

out.push(...header('Folder'));
for (const [folder, sums] of [...folders].sort(([a], [b]) => a.localeCompare(b))) {
  out.push(row([`\`${folder}\``, ...METRICS.map((m) => pct(sums[m].covered, sums[m].total))]));
}

const least = files
  .filter(({ data }) => data.lines.total > 0)
  .sort((a, b) => a.data.lines.pct - b.data.lines.pct || b.data.lines.total - a.data.lines.total)
  .slice(0, fileCount);
if (least.length > 0) {
  out.push('', `<details><summary>The ${least.length} least covered files, by lines</summary>`, '');
  out.push(...header('File'));
  for (const { path, data } of least) {
    out.push(row([`\`${path}\``, ...METRICS.map((m) => pct(data[m].covered, data[m].total))]));
  }
  out.push('', '</details>');
}

out.push('', 'Floors: `test.coverage.thresholds` in `frontend/vite.config.js`. The HTML report is the `frontend-coverage` artifact.');
console.log(out.join('\n'));
