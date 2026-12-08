#!/usr/bin/env node
// Design-token ratchet (PR G-4).
//
// Counts inline `style={{ ... }}` objects in frontend source (tests excluded) and fails
// if the count rises above the baseline in style-ratchet.json. New UI should use the
// token classes in src/styles/tokens.css instead of hand-written inline styles.
//
//   node scripts/check-inline-styles.mjs           # CI gate
//   node scripts/check-inline-styles.mjs --update  # lower the baseline after a cleanup
//   node scripts/check-inline-styles.mjs --top 15  # list the files with the most inline styles
import { readFileSync, writeFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = join(root, 'src');
const baselinePath = join(root, 'style-ratchet.json');
const SKIP_DIRS = new Set(['__tests__', 'test']);
const EXT = /\.(jsx|tsx|js|ts)$/;
const PATTERN = /style=\{\{/g;

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (!SKIP_DIRS.has(name)) walk(full, out);
    } else if (EXT.test(name) && !/\.test\.[jt]sx?$/.test(name)) {
      out.push(full);
    }
  }
  return out;
}

const perFile = walk(src)
  .map((f) => ({ file: relative(root, f).replaceAll('\\', '/'), count: (readFileSync(f, 'utf8').match(PATTERN) || []).length }))
  .filter((r) => r.count > 0)
  .sort((a, b) => b.count - a.count);
const total = perFile.reduce((n, r) => n + r.count, 0);

const args = process.argv.slice(2);
const topIdx = args.indexOf('--top');
if (topIdx !== -1) {
  const n = Number(args[topIdx + 1]) || 10;
  for (const r of perFile.slice(0, n)) console.log(`${String(r.count).padStart(5)}  ${r.file}`);
}

const baseline = JSON.parse(readFileSync(baselinePath, 'utf8'));
if (args.includes('--update')) {
  if (total > baseline.maxInlineStyles) {
    console.error(`Refusing to raise the baseline (${baseline.maxInlineStyles} -> ${total}).`);
    process.exit(1);
  }
  baseline.maxInlineStyles = total;
  writeFileSync(baselinePath, `${JSON.stringify(baseline, null, 2)}\n`);
  console.log(`Baseline set to ${total}.`);
  process.exit(0);
}

if (total > baseline.maxInlineStyles) {
  console.error(
    `FAIL  inline style={{}} objects: ${total} > baseline ${baseline.maxInlineStyles} (+${total - baseline.maxInlineStyles}).\n` +
      'Use the token classes in src/styles/tokens.css (zq-*) or CSS variables instead of new inline styles.\n' +
      'Run `node scripts/check-inline-styles.mjs --top 15` to see the heaviest files.',
  );
  process.exit(1);
}
const slack = baseline.maxInlineStyles - total;
console.log(`PASS  inline style={{}} objects: ${total} / baseline ${baseline.maxInlineStyles}`);
if (slack > 0) {
  console.log(`      ${slack} fewer than the baseline: run with --update to lock in the improvement.`);
}
