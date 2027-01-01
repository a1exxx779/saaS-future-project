/**
 * Palette colours for code that draws outside CSS (the 3D view), where `var(--color-…)` can't be used. They are read
 * from the tokens in src/styles/tokens.css, so the palette stays defined in one place. Everything rendered as HTML or
 * SVG uses the CSS variables directly.
 */

export type PaletteName =
  | 'white' | 'black'
  | 'slate-50' | 'slate-200' | 'slate-400' | 'slate-500' | 'slate-900'
  | 'emerald-200' | 'emerald-400' | 'emerald-500'
  | 'violet-500' | 'purple-400' | 'purple-500'
  | 'blue-400' | 'blue-500' | 'cyan-400' | 'cyan-500' | 'sky-400' | 'sky-500'
  | 'red-400' | 'red-500' | 'amber-400' | 'amber-500'
  | 'ink-950';

const channels = new Map<PaletteName, string>();

function rgbChannels(name: PaletteName): string {
  let value = channels.get(name);
  if (value === undefined) {
    value = typeof document === 'undefined'
      ? ''
      : getComputedStyle(document.documentElement).getPropertyValue(`--rgb-${name}`).trim();
    // Only cached once the stylesheet has loaded, so an early read is tried again.
    if (value) channels.set(name, value);
  }
  return value;
}

/** The colour as light: red, green and blue from 0 to 1, as the 3D view's shaders add them up. Black without the tokens. */
export function paletteLight(name: PaletteName): [number, number, number] {
  const [r = 0, g = 0, b = 0] = rgbChannels(name).split(',').map((v) => (Number(v) / 255) ** 2.2);
  return [r, g, b];
}
