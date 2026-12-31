// UI item 8, part 2: the product tour points at the real screen.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import ProductTour from '../components/ProductTour';
import { litBox, placeCard } from '../utils/tourPlacement';

const VIEW = { width: 1000, height: 700 };
const CARD = { width: 360, height: 180 };

describe('where the tour puts its card', () => {
  const covers = (target: { left: number; top: number; width: number; height: number }) => {
    const { left, top } = placeCard(target, CARD, VIEW);
    expect(left).toBeGreaterThanOrEqual(12);
    expect(top).toBeGreaterThanOrEqual(12);
    expect(left + CARD.width).toBeLessThanOrEqual(VIEW.width - 12);
    expect(top + CARD.height).toBeLessThanOrEqual(VIEW.height - 12);
    return left < target.left + target.width && target.left < left + CARD.width && top < target.top + target.height && target.top < top + CARD.height;
  };

  it('is beside a menu entry, also the lowest one', () => {
    expect(placeCard({ left: 12, top: 100, width: 216, height: 34 }, CARD, VIEW)).toEqual({ left: 242, top: 100 });
    expect(covers({ left: 12, top: 660, width: 216, height: 34 })).toBe(false);
  });

  it('is under a button, inside the window', () => {
    expect(placeCard({ left: 940, top: 20, width: 40, height: 36 }, CARD, VIEW)).toEqual({ left: 628, top: 70 });
  });

  it('is above what is low on the page', () => {
    expect(placeCard({ left: 400, top: 560, width: 500, height: 100 }, CARD, VIEW)).toEqual({ left: 400, top: 366 });
  });

  it('is in the corner of what fills the window, and in the middle when there is nothing to point at', () => {
    expect(placeCard({ left: 270, top: 90, width: 700, height: 600 }, CARD, VIEW)).toEqual({ left: 628, top: 508 });
    expect(placeCard(null, CARD, VIEW)).toEqual({ left: 320, top: 260 });
  });

  it('stays at the edge of a window smaller than the card', () => {
    expect(placeCard(null, CARD, { width: 300, height: 150 })).toEqual({ left: 12, top: 12 });
  });

  it('lights a little more than the element, and nothing outside the window', () => {
    expect(litBox({ left: 100, top: 100, width: 50, height: 20 }, VIEW)).toEqual({ left: 95, top: 95, width: 60, height: 30 });
    expect(litBox({ left: 0, top: 300, width: 1200, height: 900 }, VIEW)).toEqual({ left: 2, top: 295, width: 996, height: 403 });
    expect(litBox({ left: 100, top: 900, width: 50, height: 20 }, VIEW).height).toBe(0);
  });
});

describe('ProductTour', () => {
  const rect = (left: number, top: number, width: number, height: number) => ({ left, top, width, height, right: left + width, bottom: top + height });
  const BOXES: Record<string, ReturnType<typeof rect>> = {
    attention: rect(270, 90, 700, 300),
    first: rect(270, 90, 700, 200),
    incidents: rect(12, 140, 216, 34),
    toggle: rect(16, 20, 36, 36),
    closed: rect(-268, 140, 216, 34),
    search: rect(400, 20, 300, 36),
  };
  let scrolled: string[];

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    scrolled = [];
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function box(this: Element) {
      return (BOXES[(this as HTMLElement).dataset?.box || ''] || rect(0, 0, 0, 0)) as DOMRect;
    });
    Element.prototype.scrollIntoView = function scroll(this: Element) { scrolled.push((this as HTMLElement).dataset.box || ''); };
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    delete (Element.prototype as Partial<Element>).scrollIntoView;
  });

  const show = (page = <section aria-labelledby="attention-title" data-box="attention" />) => {
    const on = { onClose: vi.fn(), onOpenDocs: vi.fn() };
    const app = (inner: typeof page) => <><button type="button">Before</button>{inner}<ProductTour {...on} /></>;
    const { rerender } = render(app(page));
    return { ...on, change: (inner: typeof page) => { rerender(app(inner)); act(() => { vi.advanceTimersByTime(300); }); } };
  };
  const light = () => (document.querySelector('.zq-tour-light') as HTMLElement).style;
  const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
  const heading = () => screen.getByRole('heading').textContent;

  it('is a dialog that goes through every step, back too, and ends with Done', () => {
    const { onClose, onOpenDocs } = show();
    expect(screen.getByRole('dialog', { name: 'Product tour' })).toHaveAttribute('aria-modal', 'true');
    expect(heading()).toBe('Start on the Overview');
    expect(screen.queryByRole('button', { name: 'Back' })).toBeNull();
    const seen = [heading()];
    for (let i = 2; i <= 7; i += 1) {
      click('Next');
      seen.push(heading());
      expect(screen.getByText(`${i} of 7`)).toBeInTheDocument();
    }
    expect(seen).toEqual(['Start on the Overview', 'Incidents', 'Approvals', 'Automation', 'Search', 'Copilot', 'Help']);
    click('Back');
    expect(heading()).toBe('Copilot');
    click('Next');
    expect(localStorage.getItem('zelqora_hide_splash')).toBeNull();
    click('Done');
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onOpenDocs).not.toHaveBeenCalled();
    expect(localStorage.getItem('zelqora_hide_splash')).toBe('true');
  });

  it('keeps the focus in the tour when "Back" disappears', () => {
    show();
    click('Next');
    screen.getByRole('button', { name: 'Back' }).focus();
    click('Back');
    expect(screen.getByRole('button', { name: 'Next' })).toHaveFocus();
  });

  it.each([
    ['Escape', () => fireEvent.keyDown(document, { key: 'Escape' })],
    ['"Skip the tour"', () => click('Skip the tour')],
  ])('ends with %s, and does not start by itself again', (_how, end) => {
    const { onClose } = show();
    end();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem('zelqora_hide_splash')).toBe('true');
  });

  it('is not ended by a click beside the card', () => {
    const { onClose } = show();
    fireEvent.mouseDown(screen.getByTestId('modal-backdrop'));
    fireEvent.click(screen.getByTestId('modal-backdrop'));
    expect(onClose).not.toHaveBeenCalled();
  });

  it('ends at the setup guide when that is what is wanted', () => {
    const { onClose, onOpenDocs } = show();
    for (let i = 0; i < 6; i += 1) click('Next');
    click('Setup guide');
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onOpenDocs).toHaveBeenCalledTimes(1);
  });

  it('lights what it talks about, and brings it into view once', () => {
    show(
      <>
        <section aria-labelledby="attention-title" data-box="attention" />
        <nav id="app-sidebar"><a href="/incidents" data-box="incidents">Incidents</a></nav>
        <div className="header-search-bar" data-box="search" />
      </>,
    );
    expect([light().left, light().top, light().width, light().height]).toEqual(['265px', '85px', '710px', '310px']);
    click('Next');
    expect([light().left, light().top, light().width]).toEqual(['7px', '135px', '226px']);
    expect(screen.getByRole('dialog').style.left).toBe('247px');
    act(() => { vi.advanceTimersByTime(2000); });
    expect(scrolled).toEqual(['attention', 'incidents']);
  });

  it('points at the menu button on a phone, where the menu is closed', () => {
    show(<><button type="button" id="app-nav-toggle" data-box="toggle" /><nav id="app-sidebar"><a href="/incidents" data-box="closed">Incidents</a></nav></>);
    click('Next');
    expect(light().left).toBe('11px');
    expect(screen.getByText(/It is in this menu\./)).toBeInTheDocument();
  });

  it('follows the page while it is still loading, and says when there is no cluster', () => {
    const { change } = show(<p>Loading the clusters…</p>);
    expect(document.querySelector('.zq-tour-light')).toHaveClass('is-nowhere');
    change(<section aria-labelledby="first-steps-title" data-box="first" />);
    expect(document.querySelector('.zq-tour-light')).not.toHaveClass('is-nowhere');
    expect(screen.getByText(/No cluster is connected yet, so for now it shows how to start\./)).toBeInTheDocument();
    change(<section aria-labelledby="attention-title" data-box="attention" />);
    expect(screen.queryByText(/No cluster is connected yet/)).toBeNull();
  });
});
