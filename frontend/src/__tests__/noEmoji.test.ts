import { describe, expect, it } from 'vitest';

// The interface draws its icons (lucide-react, or the .pulse-dot shapes); an emoji looks different on every system.
const EMOJI = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{231A}\u{231B}\u{23E9}-\u{23FA}\u{25A0}-\u{25FF}]/u;

const sources = import.meta.glob<string>(['../**/*.{js,jsx,ts,tsx}', '!../**/__tests__/**'], {
  query: '?raw',
  import: 'default',
  eager: true,
});

describe('interface text', () => {
  it('has no emoji', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(50);
    const found = Object.entries(sources).flatMap(([file, text]) =>
      text.split('\n').flatMap((line, i) => (EMOJI.test(line) ? [`${file}:${i + 1} ${line.trim()}`] : [])));
    expect(found).toEqual([]);
  });
});
