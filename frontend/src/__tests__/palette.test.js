import { describe, it, expect, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import process from 'node:process';
import { paletteColor, paletteLight, paletteRgba } from '../utils/palette';

const root = document.documentElement;

describe('palette colours for canvas and the terminal (v4 item 16, part A)', () => {
  afterEach(() => {
    root.style.removeProperty('--rgb-emerald-500');
    root.style.removeProperty('--rgb-red-500');
    root.style.removeProperty('--rgb-amber-500');
  });

  it('reads the colour from its --rgb- token', () => {
    root.style.setProperty('--rgb-emerald-500', '16, 185, 129');
    expect(paletteColor('emerald-500')).toBe('rgb(16, 185, 129)');
    expect(paletteRgba('emerald-500', 0.4)).toBe('rgba(16, 185, 129, 0.4)');
  });

  it('is light from 0 to 1 for the 3D view, and none without the token', () => {
    expect(paletteLight('amber-500')).toEqual([0, 0, 0]);
    root.style.setProperty('--rgb-amber-500', '255, 0, 128');
    const [r, g, b] = paletteLight('amber-500');
    expect([r, g]).toEqual([1, 0]);
    expect(b).toBeCloseTo(0.22, 2);
  });

  it('is transparent until the tokens are loaded, then reads them', () => {
    expect(paletteColor('red-500')).toBe('transparent');
    root.style.setProperty('--rgb-red-500', '239, 68, 68');
    expect(paletteColor('red-500')).toBe('rgb(239, 68, 68)');
  });

  it('every palette colour in tokens.css has matching --color- and --rgb- values', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/styles/tokens.css'), 'utf8');
    const colors = Object.fromEntries([...css.matchAll(/--color-([a-z0-9-]+):\s*#([0-9A-Fa-f]{6});/g)].map((m) => [m[1], m[2]]));
    const rgbs = Object.fromEntries([...css.matchAll(/--rgb-([a-z0-9-]+):\s*(\d+), (\d+), (\d+);/g)].map((m) => [m[1], m.slice(2, 5).map(Number)]));
    expect(Object.keys(colors).length).toBeGreaterThan(50);
    expect(Object.keys(rgbs).sort()).toEqual(Object.keys(colors).sort());
    for (const [name, hex] of Object.entries(colors)) {
      expect(rgbs[name]).toEqual([0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16)));
    }
  });
});
