// UI item 8, part 1: the doors of the sign-in screen. When they open, what skips them, and what they do for people who
// asked for less motion or whose browser can't animate.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';

const hush = vi.hoisted(() => vi.fn());
vi.mock('../utils/audioFx', () => ({ soundFx: { playDoorsOpen: vi.fn(() => hush) } }));

import { soundFx } from '../utils/audioFx';
import Entrance, { EntrancePanel } from '../components/Entrance';

let animations;
let lessMotion;

/** jsdom has no animations: each call is recorded, and ends when finish() is called on it. */
function animate(frames, options) {
  let end;
  let fail;
  const finished = new Promise((resolve, reject) => { end = resolve; fail = reject; });
  finished.catch(() => {});
  const animation = { el: this, frames, options, finished, finish: vi.fn(() => end()), cancel: vi.fn(() => fail(new Error('cancelled'))) };
  animations.push(animation);
  return animation;
}
const animated = (selector) => animations.filter((a) => a.el.matches(selector));
const settle = () => act(async () => { await Promise.resolve(); });

const entrance = (props) => (
  <Entrance opening={false} onOpened={() => {}} {...props}>
    <EntrancePanel title="Sign in to ZELQORA"><button type="button">Sign in</button></EntrancePanel>
  </Entrance>
);

describe('Entrance', () => {
  beforeEach(() => {
    animations = [];
    lessMotion = false;
    vi.clearAllMocks();
    window.HTMLElement.prototype.animate = animate;
    vi.stubGlobal('matchMedia', () => ({ matches: lessMotion }));
  });
  afterEach(() => {
    delete window.HTMLElement.prototype.animate;
    vi.unstubAllGlobals();
  });

  it('stands shut, with the panel in front and the doors hidden from screen readers', () => {
    render(entrance());
    expect(screen.getByRole('region', { name: 'Sign in to ZELQORA' })).toBeInTheDocument();
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.getByRole('main')).not.toHaveAttribute('inert');
    expect(animations).toHaveLength(0);
  });

  it('turns the lock before the doors part, and reports once they are out of the way', async () => {
    const onOpened = vi.fn();
    const app = document.createElement('div');
    const { rerender } = render(entrance({ onOpened }));
    rerender(entrance({ onOpened, opening: true, behind: { current: app } }));

    const [lock] = animated('.zq-door-lock');
    const doors = animated('.zq-door');
    expect(doors).toHaveLength(2);
    expect(lock.options.delay + lock.options.duration).toBeLessThanOrEqual(doors[0].options.delay);
    expect(doors.map((d) => d.frames.at(-1).transform)).toEqual(['translateX(-112%)', 'translateX(112%)']);
    expect(animations.some((a) => a.el === app)).toBe(true);
    expect(Math.max(...animations.map((a) => a.options.delay + a.options.duration))).toBeLessThanOrEqual(2000);
    expect(soundFx.playDoorsOpen).toHaveBeenCalledTimes(1);
    expect(document.querySelector('.zq-entrance-front')).toHaveAttribute('inert');

    await settle();
    expect(onOpened).not.toHaveBeenCalled();
    animations.forEach((a) => a.finish());
    await settle();
    expect(onOpened).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['a click', () => fireEvent.pointerDown(document.body)],
    ['a key', () => fireEvent.keyDown(document.body, { key: 'Escape' })],
  ])('goes straight in with %s, and stops the sound', async (_name, skip) => {
    const onOpened = vi.fn();
    render(entrance({ onOpened, opening: true }));
    skip();
    await settle();
    expect(onOpened).toHaveBeenCalledTimes(1);
    expect(hush).toHaveBeenCalled();
  });

  it('is not skipped by the Enter that signed in, still held down', async () => {
    const onOpened = vi.fn();
    render(entrance({ onOpened, opening: true }));
    fireEvent.keyDown(document.body, { key: 'Enter', repeat: true });
    await settle();
    expect(onOpened).not.toHaveBeenCalled();
  });

  it('only fades, without a sound, for people who asked for less motion', async () => {
    lessMotion = true;
    const onOpened = vi.fn();
    const { rerender } = render(entrance({ onOpened, refusals: 1 }));
    expect(animations).toHaveLength(0); // the lock doesn't jolt either
    rerender(entrance({ onOpened, refusals: 1, opening: true }));
    expect(animations).toHaveLength(1);
    expect(animations[0].frames).toEqual([{ opacity: 1 }, { opacity: 0 }]);
    expect(soundFx.playDoorsOpen).not.toHaveBeenCalled();
    animations[0].finish();
    await settle();
    expect(onOpened).toHaveBeenCalledTimes(1);
  });

  it('goes straight in where the browser cannot animate', () => {
    delete window.HTMLElement.prototype.animate;
    const onOpened = vi.fn();
    const { rerender } = render(entrance({ onOpened, refusals: 1 }));
    rerender(entrance({ onOpened, refusals: 1, opening: true }));
    expect(onOpened).toHaveBeenCalledTimes(1);
  });

  it('jolts the lock with each refused attempt', () => {
    const { rerender } = render(entrance());
    rerender(entrance({ refusals: 1 }));
    expect(animated('.zq-door-lock')).toHaveLength(2); // its two halves, together
    rerender(entrance({ refusals: 2 }));
    expect(animated('.zq-door-lock')).toHaveLength(4);
  });

  it('shuts again when the session ends while the doors are opening', async () => {
    const onOpened = vi.fn();
    const { rerender } = render(entrance({ onOpened, opening: true }));
    rerender(entrance({ onOpened, opening: false }));
    animations.forEach((a) => expect(a.cancel).toHaveBeenCalled());
    await settle();
    expect(onOpened).not.toHaveBeenCalled();
  });

  it('shows the metal once its picture has arrived', () => {
    const { container } = render(entrance());
    expect(container.firstChild).not.toHaveClass('is-drawn');
    fireEvent.load(container.querySelector('.is-left .zq-door-plate img'));
    expect(container.firstChild).toHaveClass('is-drawn');
  });
});
