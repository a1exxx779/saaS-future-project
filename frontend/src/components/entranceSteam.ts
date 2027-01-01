/**
 * The steam round the doors of the sign-in screen: pictures of clouds that grow, drift and fade. The mist and the wisps
 * that are there while the doors are shut are in Entrance.tsx and entrance.css. What is added here leaves the page again.
 */
import cloudAUrl from '../assets/entrance/cloud-a.webp';
import cloudBUrl from '../assets/entrance/cloud-b.webp';

const A = cloudAUrl;
const B = cloudBUrl;

interface Cloud {
  picture: string;
  /** Centre, in % of the window. */
  x: number;
  y: number;
  /** Width and height, in % of the window's height. How far it drifts is measured the same way. */
  size: number;
}

/** What bursts out of the seam when the halves come loose: to the left (-1) or the right (1), from the lock to the floor. */
const BURST: (Omit<Cloud, 'x'> & { side: -1 | 1; start: number; out: number; up: number; turn: number; opacity: number })[] = [
  { picture: B, side: -1, y: 22, size: 46, start: 610, out: 15, up: 5, turn: -34, opacity: 0.62 },
  { picture: A, side: 1, y: 30, size: 50, start: 625, out: 17, up: 7, turn: 30, opacity: 0.66 },
  { picture: A, side: -1, y: 42, size: 54, start: 650, out: 21, up: 9, turn: 26, opacity: 0.6 },
  { picture: B, side: 1, y: 51, size: 50, start: 670, out: 18, up: 8, turn: -28, opacity: 0.6 },
  { picture: B, side: -1, y: 63, size: 58, start: 690, out: 26, up: 8, turn: -22, opacity: 0.62 },
  { picture: A, side: 1, y: 71, size: 60, start: 700, out: 29, up: 7, turn: 24, opacity: 0.66 },
  { picture: A, side: -1, y: 86, size: 62, start: 720, out: 36, up: 5, turn: 20, opacity: 0.7 },
  { picture: B, side: 1, y: 91, size: 60, start: 730, out: 38, up: 4, turn: -20, opacity: 0.7 },
];

/** What the lock lets go when it jolts. */
const PUFF: (Cloud & { out: number; opacity: number })[] = [
  { picture: A, x: 49, y: 26, size: 24, out: -8, opacity: 0.7 },
  { picture: B, x: 51, y: 26, size: 22, out: 8, opacity: 0.65 },
];

function addCloud(layer: Element, { picture, x, y, size }: Cloud): HTMLImageElement {
  const img = document.createElement('img');
  img.src = picture;
  img.alt = '';
  img.className = 'zq-steam-cloud';
  Object.assign(img.style, { left: `${x}%`, top: `${y}%`, height: `${size}%` });
  layer.append(img);
  return img;
}

/** A way given in % of the window's height, as the % of the cloud's own size that `translate` takes. */
const way = (distance: number, size: number) => `${((distance / size) * 100).toFixed(1)}%`;

type Play = (from: number, to: number, target: HTMLElement, frames: Keyframe[]) => void;

/** Adds the steam of the opening, gone by `end` (ms). Returns what takes its pictures off the page. */
export function burstSteam(root: HTMLElement, play: Play, end: number): () => void {
  const layer = root.querySelector('.zq-entrance-steam');
  if (!layer) return () => {};
  const clouds = BURST.map(({ side, start, out, up, turn, opacity, ...cloud }) => {
    const img = addCloud(layer, { ...cloud, x: 50 + side * 1.5 });
    const at = (share: number, rise: number) => `translate(${way(side * out * share, cloud.size)}, ${way(-up * rise, cloud.size)})`;
    play(start, Math.min(end, start + 1240), img, [
      { opacity: 0, transform: 'scale(.12)', easing: 'cubic-bezier(.1, .75, .35, 1)' },
      { opacity, offset: 0.16 },
      { opacity: opacity * 0.85, transform: `${at(0.62, 0.5)} scale(.95) rotate(${turn * 0.6}deg)`, offset: 0.46 },
      { opacity: opacity * 0.3, offset: 0.74 },
      { opacity: 0, transform: `${at(1.35, 1)} scale(1.4) rotate(${turn}deg)` },
    ]);
    return img;
  });
  return () => clouds.forEach((img) => img.remove());
}

/** A small puff from the lock, which a refused sign-in makes jolt. */
export function puffSteam(root: HTMLElement): void {
  const layer = root.querySelector('.zq-entrance-steam');
  if (!layer) return;
  for (const { out, opacity, ...cloud } of PUFF) {
    const img = addCloud(layer, cloud);
    const remove = () => img.remove();
    img.animate([
      { opacity: 0, transform: 'scale(.2)', easing: 'cubic-bezier(.1, .7, .4, 1)' },
      { opacity, offset: 0.18 },
      { opacity: 0, transform: `translate(${way(out, cloud.size)}, ${way(-5, cloud.size)}) scale(1.2) rotate(${out}deg)` },
    ], { delay: 60, duration: 1040, fill: 'both' }).finished.then(remove, remove);
  }
}
