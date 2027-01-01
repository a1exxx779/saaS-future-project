/**
 * The movement of the doors on the sign-in screen (Entrance.tsx). Only position, rotation, size and transparency change,
 * which browsers animate without the page's own thread: the app loading behind the doors doesn't make them stutter.
 */
import { burstSteam, puffSteam } from './entranceSteam';

export interface DoorMotion {
  /** Fading instead of moving, because the visitor asked for less motion. */
  calm: boolean;
  finished: Promise<unknown>;
  finish: () => void;
  cancel: () => void;
}

const LENGTH = 1900; // ms
const FADE = 300;
const SLIDE = 'cubic-bezier(.62, .02, .18, 1)';

const prefersLessMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true;

/** Opens the doors, or null in a browser that can't animate. `behind` is the app they open onto. */
export function openDoors(root: HTMLElement, behind: HTMLElement | null): DoorMotion | null {
  if (typeof root.animate !== 'function') return null;
  const calm = prefersLessMotion();
  const running: Animation[] = [];
  let clearSteam = () => {};

  /** Animates between two moments of the whole, holding the first frame before and the last one after. */
  const play = (from: number, to: number, target: string | HTMLElement | null, frames: Keyframe[], easing = 'linear') => {
    const elements = typeof target === 'string' ? root.querySelectorAll<HTMLElement>(target) : target ? [target] : [];
    elements.forEach((el) => running.push(el.animate(frames, { delay: from, duration: to - from, easing, fill: 'both' })));
  };

  if (calm) {
    play(0, FADE, root, [{ opacity: 1 }, { opacity: 0 }], 'ease');
  } else {
    // The panel leaves, and the lock turns until its slot lines up with the seam.
    play(0, 260, '.zq-entrance-front', [{ opacity: 1, transform: 'none' }, { opacity: 0, transform: 'translateY(26px)' }], 'ease-in');
    play(120, 680, '.zq-door-lock', [
      { transform: 'rotate(0)', easing: 'cubic-bezier(.5, 0, .2, 1)' },
      { transform: 'rotate(92.5deg)', offset: 0.86, easing: 'ease-out' },
      { transform: 'rotate(90deg)' },
    ]);
    play(160, 760, '.zq-door-light', [{ opacity: 0.7 }, { opacity: 1 }], 'ease-in');
    // The halves come loose, wait a moment, then slide away.
    for (const [side, sign] of [['left', '-'], ['right', '']]) {
      play(700, 1780, `.zq-door.is-${side}`, [
        { transform: 'none', easing: 'cubic-bezier(.2, .9, .3, 1)' },
        { transform: `translateX(${sign}0.7%)`, offset: 0.09 },
        { transform: `translateX(${sign}0.9%)`, offset: 0.17, easing: SLIDE },
        { transform: `translateX(${sign}112%)` },
      ]);
    }
    play(700, 1500, '.zq-door-edge', [
      { transform: 'scaleX(0)' },
      { transform: 'scaleX(.06)', offset: 0.22, easing: SLIDE },
      { transform: 'scaleX(1)' },
    ]);
    // Steam bursts out of the gap; what hung about before the opening clears with it.
    clearSteam = burstSteam(root, play, LENGTH);
    play(0, 700, '.zq-steam-wisp', [{ opacity: 0 }]);
    play(760, 1700, '.zq-steam-mist', [{ opacity: 0 }], 'ease-in-out');
    play(860, 1780, '.zq-entrance-doors', [{ transform: 'none' }, { transform: 'scale(1.1)' }], 'cubic-bezier(.5, 0, .3, 1)');
    // Light comes through the gap and gives way to the app.
    play(560, 1620, '.zq-entrance-glow', [
      { opacity: 0 }, { opacity: 1, offset: 0.16 }, { opacity: 0.92, offset: 0.4 }, { opacity: 0.38, offset: 0.62 }, { opacity: 0 },
    ]);
    play(900, 1600, '.zq-entrance-dark', [{ opacity: 1 }, { opacity: 0 }], 'ease-out');
    play(760, LENGTH, behind, [
      { transform: 'scale(.94)', transformOrigin: '50vw 50vh' }, { transform: 'none', transformOrigin: '50vw 50vh' },
    ], 'cubic-bezier(.2, .7, .2, 1)');
  }

  return {
    calm,
    // Cancelled when the component goes away: nobody is waiting for it then.
    finished: Promise.all(running.map((a) => a.finished)).catch(() => new Promise(() => {})),
    finish: () => running.forEach((a) => a.finish()),
    cancel: () => {
      running.forEach((a) => a.cancel());
      clearSteam();
    },
  };
}

/** The lock tries to turn and can't, and lets go a little steam. */
export function joltLock(root: HTMLElement): void {
  if (typeof root.animate !== 'function' || prefersLessMotion()) return;
  const turns = [0, 9, -3, 2, 0].map((deg) => ({ transform: `rotate(${deg}deg)` }));
  root.querySelectorAll('.zq-door-lock').forEach((lock) => lock.animate(turns, { duration: 420, easing: 'ease-out' }));
  puffSteam(root);
}
