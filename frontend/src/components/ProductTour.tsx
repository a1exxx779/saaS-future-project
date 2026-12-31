import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowLeft, ArrowRight, BookOpen } from 'lucide-react';
import { pagePath } from '../navigation';
import { soundFx } from '../utils/audioFx';
import { litBox, placeCard } from '../utils/tourPlacement';
import type { Box } from '../utils/tourPlacement';
import { COPILOT_BUTTON_ID } from '../utils/copilotView';
import Modal from './Modal';
import { NAV_TOGGLE_ID } from './Sidebar';

interface Step {
  title: string;
  text: string;
  /** What to point at: the first of these that is on the screen. */
  places: string[];
}

// On a phone the menu is closed: the button that opens it stands for its entries.
const MENU_BUTTON = `#${NAV_TOGGLE_ID}`;
const FIRST_STEPS = '[aria-labelledby="first-steps-title"]';
const menuEntry = (page: string) => [`#app-sidebar a[href="${pagePath(page)}"]`, MENU_BUTTON];

const STEPS: Step[] = [
  {
    title: 'Start on the Overview',
    text: 'The headline says whether something needs you. The bright button opens the most urgent problem.',
    places: ['[aria-labelledby="attention-title"]', FIRST_STEPS, ...menuEntry('overview')],
  },
  {
    title: 'Incidents',
    text: 'When something breaks, an incident opens by itself. It says what happened, what the cause may be and what could fix it.',
    places: menuEntry('incidents'),
  },
  {
    title: 'Approvals',
    text: 'Fixes that wait for a decision are here, each with what it would change.',
    places: menuEntry('approvals'),
  },
  {
    title: 'Automation',
    text: 'First the rules: which fixes may run on each cluster, and whether you are asked first. Then runbooks: fixes of your own, made of steps.',
    places: menuEntry('rules'),
  },
  {
    title: 'Search',
    text: 'On a page with a list, type here to narrow it down. From everywhere, it also takes you to any page or cluster.',
    places: ['.header-search-bar'],
  },
  {
    title: 'Copilot',
    text: 'Ask about your clusters in your own words. Its answers can be wrong, so check a command before you run it.',
    places: [`#${COPILOT_BUTTON_ID}`],
  },
  {
    title: 'Help',
    text: 'The setup guide, this tour and the answers to common questions are here whenever you need them.',
    places: menuEntry('faq'),
  },
];

const NOTES: Record<string, string> = {
  [FIRST_STEPS]: 'No cluster is connected yet, so for now it shows how to start.',
  [MENU_BUTTON]: 'It is in this menu.',
};

const LOOK_AGAIN_MS = 250;

function boxOf(place: string): Box | null {
  const box = document.querySelector(place)?.getBoundingClientRect();
  if (!box || !box.width || !box.height || box.right <= 0 || box.left >= window.innerWidth) return null;
  return { left: box.left, top: box.top, width: box.width, height: box.height };
}

/** Where the step's place is now. It follows the page, which may still be loading, scroll or change size. */
function usePlace(places: string[]) {
  const [found, setFound] = useState<{ place: string; box: Box } | null>(null);

  useLayoutEffect(() => {
    let shown = '';
    const look = () => {
      const place = places.find(boxOf);
      if (place && place !== shown) {
        shown = place;
        const target = document.querySelector(place)!;
        target.scrollIntoView?.({ block: target.matches('section') ? 'start' : 'center' }); // a panel: the card fits under it
      }
      const box = place ? boxOf(place) : null;
      setFound((last) => {
        if (!place || !box) return null;
        const same = last?.place === place && (Object.keys(box) as (keyof Box)[]).every((side) => last.box[side] === box[side]);
        return same ? last : { place, box };
      });
    };
    look();
    const timer = setInterval(look, LOOK_AGAIN_MS);
    window.addEventListener('resize', look);
    window.addEventListener('scroll', look, true);
    return () => {
      clearInterval(timer);
      window.removeEventListener('resize', look);
      window.removeEventListener('scroll', look, true);
    };
  }, [places]);

  return found;
}

/** The product tour: a few short notes, each beside the part of the screen it is about, which stays lit. */
export default function ProductTour({ onClose, onOpenDocs }: { onClose: () => void; onOpenDocs: () => void }) {
  const [at, setAt] = useState(0);
  const { title, text, places } = STEPS[at];
  const found = usePlace(places);
  const lightRef = useRef<HTMLDivElement>(null);
  const noteRef = useRef<HTMLDivElement>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const last = at === STEPS.length - 1;

  useLayoutEffect(() => {
    const card = noteRef.current?.closest<HTMLElement>('[role="dialog"]');
    if (!card || !lightRef.current) return;
    const view = { width: window.innerWidth, height: window.innerHeight };
    const lit = found && litBox(found.box, view);
    const { left, top } = placeCard(lit, { width: card.offsetWidth, height: card.offsetHeight }, view);
    Object.assign(card.style, { left: `${left}px`, top: `${top}px` });
    const { left: x, top: y, width, height } = lit || { left: view.width / 2, top: view.height / 2, width: 0, height: 0 };
    Object.assign(lightRef.current.style, { left: `${x}px`, top: `${y}px`, width: `${width}px`, height: `${height}px` });
  });

  const go = (to: number) => {
    soundFx.playClick();
    setAt(to);
    if (to === 0) nextRef.current?.focus(); // "Back" is gone on the first step
  };
  // However it ends, it was seen: it doesn't start by itself again.
  const end = () => {
    localStorage.setItem('zelqora_hide_splash', 'true');
    onClose();
  };

  return (
    <>
      {createPortal(<div ref={lightRef} className={`zq-tour-light ${found ? '' : 'is-nowhere'}`} aria-hidden="true" />, document.body)}
      <Modal
        onClose={end}
        ariaLabel="Product tour"
        overlayClassName="zq-tour"
        contentClassName="zq-tour-card"
        closeOnBackdrop={false}
        showCloseButton={false}
      >
        <div ref={noteRef} aria-live="polite" aria-atomic="true">
          <p className="zq-tour-count">{at + 1} of {STEPS.length}</p>
          <h2 className="zq-page-title">{title}</h2>
          <p className="zq-tour-text">{text} {found && NOTES[found.place]}</p>
        </div>
        <div className="zq-tour-actions">
          {last ? (
            <button type="button" className="btn btn-secondary" onClick={() => { end(); onOpenDocs(); }}>
              <BookOpen size={15} aria-hidden="true" /> Setup guide
            </button>
          ) : (
            <button type="button" className="btn zq-tour-skip" onClick={end}>Skip the tour</button>
          )}
          {at > 0 && (
            <button type="button" className="btn btn-secondary" onClick={() => go(at - 1)}>
              <ArrowLeft size={15} aria-hidden="true" /> Back
            </button>
          )}
          <button ref={nextRef} type="button" className="btn btn-primary" onClick={() => (last ? end() : go(at + 1))}>
            {last ? 'Done' : <>Next <ArrowRight size={15} aria-hidden="true" /></>}
          </button>
        </div>
      </Modal>
    </>
  );
}
