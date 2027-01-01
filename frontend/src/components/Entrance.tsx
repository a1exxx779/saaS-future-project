import { useEffect, useId, useRef, useState } from 'react';
import type { ReactNode, RefObject } from 'react';
import { Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { joltLock, openDoors } from './entranceMotion';
import cloudAUrl from '../assets/entrance/cloud-a.webp';
import cloudBUrl from '../assets/entrance/cloud-b.webp';
import doorUrl from '../assets/entrance/door.webp';
import doorLightUrl from '../assets/entrance/door-light.webp';
import lockUrl from '../assets/entrance/lock.webp';
import lockLightUrl from '../assets/entrance/lock-light.webp';

/** One half: the metal, the light on it (a second picture, faded up and down) and its half of the lock. */
function Door({ side, onDrawn }: { side: 'left' | 'right'; onDrawn?: () => void }) {
  return (
    <div className={`zq-door is-${side}`}>
      <div className="zq-door-edge" />
      <div className="zq-door-face">
        <div className="zq-door-plate">
          <img src={doorUrl} alt="" onLoad={onDrawn} />
          <img src={doorLightUrl} alt="" className="zq-door-light" />
        </div>
        <div className="zq-door-lock">
          <img src={lockUrl} alt="" />
          <img src={lockLightUrl} alt="" className="zq-door-light" />
        </div>
      </div>
    </div>
  );
}

/** The panel in front of the doors. It takes the place of the dialog frame around the sign-in steps. */
export function EntrancePanel({ title, children }: { title?: ReactNode; children?: ReactNode }) {
  const titleId = useId();
  return (
    <section className="zq-entrance-panel" aria-labelledby={titleId}>
      <h1 id={titleId}>
        <span className="sidebar-logo">
          <Activity size={20} color="var(--accent)" aria-hidden="true" />
        </span>
        {title}
      </h1>
      {children}
    </section>
  );
}

export interface EntranceProps {
  /** The visitor is signed in: the doors open, and `onOpened` follows when they are out of the way. */
  opening: boolean;
  onOpened: () => void;
  /** Counts refused attempts: with each one the lock jolts and stays shut. */
  refusals?: number;
  /** The app behind the doors, which comes closer as they open. */
  behind?: RefObject<HTMLElement | null>;
  children: ReactNode;
}

/**
 * What a signed-out visitor sees: closed doors with the sign-in panel in front. Signing in opens them onto the app,
 * which is already loading behind them; a click or a key skips the movement. With reduced motion they fade.
 */
export default function Entrance({ opening, onOpened, refusals = 0, behind, children }: EntranceProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const onOpenedRef = useRef(onOpened);
  const [drawn, setDrawn] = useState(false);

  useEffect(() => {
    onOpenedRef.current = onOpened;
  });

  useEffect(() => {
    if (refusals > 0 && rootRef.current) joltLock(rootRef.current);
  }, [refusals]);

  useEffect(() => {
    if (!opening || !rootRef.current) return undefined;
    const motion = openDoors(rootRef.current, behind?.current ?? null);
    if (!motion) {
      onOpenedRef.current(); // a browser that can't animate goes straight in
      return undefined;
    }
    const hush = motion.calm ? () => {} : soundFx.playDoorsOpen();
    let mounted = true;
    void motion.finished.then(() => {
      if (mounted) onOpenedRef.current();
    });
    const skip = (event: Event) => {
      if (event instanceof KeyboardEvent && event.repeat) return; // the Enter that signed in, still held down
      hush();
      motion.finish();
    };
    document.addEventListener('pointerdown', skip);
    document.addEventListener('keydown', skip);
    return () => {
      mounted = false;
      document.removeEventListener('pointerdown', skip);
      document.removeEventListener('keydown', skip);
      motion.cancel();
    };
  }, [opening, behind]);

  return (
    <div ref={rootRef} className={`zq-entrance ${drawn ? 'is-drawn' : ''}`}>
      <div className="zq-entrance-dark" />
      <div className="zq-entrance-glow" />
      <div className="zq-entrance-doors" aria-hidden="true">
        <Door side="left" onDrawn={() => setDrawn(true)} />
        <Door side="right" />
      </div>
      {/* Mist on the floor and two wisps at the seam, which come to rest. entranceSteam.ts adds the rest. */}
      <div className="zq-entrance-steam" aria-hidden="true">
        <div className="zq-steam-mist" />
        <img src={cloudAUrl} alt="" className="zq-steam-cloud zq-steam-wisp" />
        <img src={cloudBUrl} alt="" className="zq-steam-cloud zq-steam-wisp is-low" />
      </div>
      {/* React 18 has no inert property: as an attribute, its presence is what counts. */}
      <main className="zq-entrance-front" {...(opening ? { inert: '' } : {})}>
        {children}
      </main>
    </div>
  );
}
