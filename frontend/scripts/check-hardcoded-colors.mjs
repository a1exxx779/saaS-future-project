#!/usr/bin/env node
// Colour-token gate (v4 item 16, part A).
//
// Every colour is defined once, in the palette at the top of src/styles/tokens.css (`--color-*` and its `--rgb-*`
// channels). This fails when frontend source (tests excluded) writes a colour literal anywhere else (#hex, rgb(),
// rgba(), hsl() with numbers), or refers to a palette token tokens.css doesn't define (a typo renders nothing).
// Use var(--color-…), rgba(var(--rgb-…), alpha) or a semantic token; canvas code uses src/utils/palette.ts.
//
//   node scripts/check-hardcoded-colors.mjs           # CI gate
//   node scripts/check-hardcoded-colors.mjs --list    # every literal, with file and line
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = join(root, 'src');
const tokensPath = join(src, 'styles', 'tokens.css');
const baseline = JSON.parse(readFileSync(join(root, 'style-ratchet.json'), 'utf8')).maxHardcodedColors ?? 0;
const SKIP_DIRS = new Set(['__tests__', 'test']);
const EXT = /\.(jsx|tsx|js|ts|css)$/;
const LITERAL = /#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3,4}\b|\b(?:rgba?|hsla?)\(\s*[\d.]+%?\s*[, ]/g;
const PALETTE_DEFINITION = /^\s*--(?:color|rgb)-[a-z0-9-]+\s*:/;
const PALETTE_USE = /--(color|rgb)-([a-z0-9-]+)/g;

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

const tokens = readFileSync(tokensPath, 'utf8');
const defined = new Set();
for (const line of tokens.split(/\r?\n/)) {
  const m = line.match(/^\s*--((?:color|rgb)-[a-z0-9-]+)\s*:/);
  if (m) defined.add(m[1]);
}

const literals = [];
const undefinedTokens = [];
for (const file of walk(src)) {
  const rel = relative(root, file).replaceAll('\\', '/');
  readFileSync(file, 'utf8').split(/\r?\n/).forEach((line, i) => {
    const isPaletteLine = file === tokensPath && PALETTE_DEFINITION.test(line);
    if (!isPaletteLine) {
      for (const m of line.matchAll(LITERAL)) literals.push(`${rel}:${i + 1}  ${m[0]}`);
    }
    for (const m of line.matchAll(PALETTE_USE)) {
      if (!defined.has(`${m[1]}-${m[2]}`) && !isPaletteLine) undefinedTokens.push(`${rel}:${i + 1}  --${m[1]}-${m[2]}`);
    }
  });
}

// palette.ts names colours without the prefix: each must have its --rgb- channels.
const paletteTs = readFileSync(join(src, 'utils', 'palette.ts'), 'utf8');
const typeBody = paletteTs.match(/export type PaletteName =([^;]+);/);
for (const name of typeBody ? typeBody[1].matchAll(/'([a-z0-9-]+)'/g) : []) {
  if (!defined.has(`rgb-${name[1]}`)) undefinedTokens.push(`src/utils/palette.ts  PaletteName '${name[1]}' (--rgb-${name[1]})`);
}

if (process.argv.includes('--list')) for (const l of literals) console.log(l);

let failed = false;
if (undefinedTokens.length) {
  console.error(`FAIL  palette tokens used but not defined in src/styles/tokens.css:\n  ${undefinedTokens.join('\n  ')}`);
  failed = true;
}
if (literals.length > baseline) {
  console.error(
    `FAIL  hard-coded colours: ${literals.length} / baseline ${baseline}. Use a token from src/styles/tokens.css ` +
      `(var(--color-…), rgba(var(--rgb-…), a)) or add the colour to its palette.\n  ${literals.slice(0, 20).join('\n  ')}`,
  );
  failed = true;
}
if (failed) process.exit(1);
console.log(`PASS  hard-coded colours: ${literals.length} / baseline ${baseline}; ${defined.size} palette tokens, all references defined`);
