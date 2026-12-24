// v4 item 16, part D: the state App.tsx was split into (toast, dialogs, navigation, fleet summary, widget order).
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { renderHook, act, render, screen, fireEvent } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({ soundFx: { playClick: vi.fn() } }));

import { useToast } from '../hooks/useToast';
import { dialogReducer, useDialogs } from '../hooks/useDialogs';
import { useNavLayout } from '../hooks/useNavLayout';
import { fleetBucket, summarizeFleet } from '../utils/fleetSummary';
import { loadWidgetOrder } from '../pages/OverviewPage';
import FleetSummaryBanner from '../components/FleetSummaryBanner';

describe('useToast', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('shows a message for its duration, then clears it', () => {
    const { result } = renderHook(() => useToast(1000));
    act(() => result.current.triggerToast('Saved', 'success'));
    expect(result.current.toast).toEqual({ msg: 'Saved', type: 'success' });
    act(() => vi.advanceTimersByTime(999));
    expect(result.current.toast).not.toBeNull();
    act(() => vi.advanceTimersByTime(1));
    expect(result.current.toast).toBeNull();
  });

  it('defaults the type to info', () => {
    const { result } = renderHook(() => useToast());
    act(() => result.current.triggerToast('Hello'));
    expect(result.current.toast).toEqual({ msg: 'Hello', type: 'info' });
  });

  it('gives a replacing message the full time (the old timer does not cut it short)', () => {
    const { result } = renderHook(() => useToast(1000));
    act(() => result.current.triggerToast('first'));
    act(() => vi.advanceTimersByTime(800));
    act(() => result.current.triggerToast('second', 'error'));
    act(() => vi.advanceTimersByTime(500));
    expect(result.current.toast).toEqual({ msg: 'second', type: 'error' });
    act(() => vi.advanceTimersByTime(500));
    expect(result.current.toast).toBeNull();
  });

  it('keeps triggerToast stable across renders', () => {
    const { result, rerender } = renderHook(() => useToast());
    const first = result.current.triggerToast;
    act(() => first('x'));
    rerender();
    expect(result.current.triggerToast).toBe(first);
  });

  it('clears its timer on unmount', () => {
    const { result, unmount } = renderHook(() => useToast(1000));
    act(() => result.current.triggerToast('bye'));
    expect(vi.getTimerCount()).toBe(1);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('dialogReducer', () => {
  const closed = { open: new Set(), returnToTour: null };

  it('opens and closes a dialog, and returns the same state when nothing changes', () => {
    const opened = dialogReducer(closed, { type: 'open', name: 'scorecard' });
    expect(opened.open.has('scorecard')).toBe(true);
    expect(dialogReducer(opened, { type: 'open', name: 'scorecard' })).toBe(opened);
    const shut = dialogReducer(opened, { type: 'close', name: 'scorecard' });
    expect(shut.open.has('scorecard')).toBe(false);
    expect(dialogReducer(shut, { type: 'close', name: 'scorecard' })).toBe(shut);
    expect(dialogReducer(shut, { type: 'unknown' })).toBe(shut);
  });

  it('keeps several dialogs open at once', () => {
    let s = dialogReducer(closed, { type: 'open', name: 'terminal' });
    s = dialogReducer(s, { type: 'open', name: 'docs' });
    expect([...s.open].sort()).toEqual(['docs', 'terminal']);
  });

  it('swaps the tour for a dialog opened from it, and brings the tour back when that dialog closes', () => {
    const tour = dialogReducer(closed, { type: 'open', name: 'tour' });
    const docs = dialogReducer(tour, { type: 'openFromTour', name: 'docs' });
    expect([...docs.open]).toEqual(['docs']);
    expect(docs.returnToTour).toBe('docs');
    const back = dialogReducer(docs, { type: 'close', name: 'docs' });
    expect([...back.open]).toEqual(['tour']);
    expect(back.returnToTour).toBeNull();
  });

  it('does not bring the tour back when another dialog closes', () => {
    let s = dialogReducer({ open: new Set(['tour']), returnToTour: null }, { type: 'openFromTour', name: 'presentation' });
    s = dialogReducer(s, { type: 'open', name: 'docs' });
    s = dialogReducer(s, { type: 'close', name: 'docs' });
    expect(s.open.has('tour')).toBe(false);
    s = dialogReducer(s, { type: 'close', name: 'presentation' });
    expect([...s.open]).toEqual(['tour']);
  });

  it('does not reopen the tour for a dialog opened directly', () => {
    let s = dialogReducer(closed, { type: 'open', name: 'docs' });
    s = dialogReducer(s, { type: 'close', name: 'docs' });
    expect(s.open.size).toBe(0);
  });
});

describe('useDialogs', () => {
  beforeEach(() => localStorage.clear());

  it('starts with the tour open on a first visit', () => {
    const { result } = renderHook(() => useDialogs());
    expect(result.current.isOpen('tour')).toBe(true);
  });

  it('starts with nothing open once the user has hidden the tour', () => {
    localStorage.setItem('zelqora_hide_splash', 'true');
    const { result } = renderHook(() => useDialogs());
    expect(result.current.isOpen('tour')).toBe(false);
  });

  it('opens, closes and goes through the tour', () => {
    const { result } = renderHook(() => useDialogs());
    act(() => result.current.openFromTour('presentation'));
    expect(result.current.isOpen('presentation')).toBe(true);
    expect(result.current.isOpen('tour')).toBe(false);
    act(() => result.current.close('presentation'));
    expect(result.current.isOpen('tour')).toBe(true);
    act(() => result.current.open('auth'));
    expect(result.current.isOpen('auth')).toBe(true);
  });

  it('keeps the same object while nothing changes', () => {
    const { result, rerender } = renderHook(() => useDialogs());
    const first = result.current;
    rerender();
    expect(result.current).toBe(first);
  });
});

describe('useNavLayout', () => {
  let width;
  const listeners = new Set();
  const setWidth = (w) => {
    width = w;
    listeners.forEach((l) => l());
  };

  beforeEach(() => {
    localStorage.clear();
    listeners.clear();
    width = 1400;
    vi.stubGlobal('matchMedia', (query) => ({
      get matches() {
        return width <= Number(/max-width: ([\d.]+)px/.exec(query)[1]);
      },
      addEventListener: (_type, l) => listeners.add(l),
      removeEventListener: (_type, l) => listeners.delete(l),
    }));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('shows the full sidebar on desktop, collapsible to the rail, and remembers it', () => {
    const { result } = renderHook(() => useNavLayout('overview'));
    expect(result.current.mode).toBe('full');
    act(() => result.current.toggleCollapsed());
    expect(result.current.mode).toBe('rail');
    expect(localStorage.getItem('zelqora_nav_collapsed')).toBe('true');
    act(() => result.current.toggleCollapsed());
    expect(result.current.mode).toBe('full');
    expect(localStorage.getItem('zelqora_nav_collapsed')).toBe('false');
  });

  it('starts collapsed when the browser remembers it', () => {
    localStorage.setItem('zelqora_nav_collapsed', 'true');
    const { result } = renderHook(() => useNavLayout('overview'));
    expect(result.current.mode).toBe('rail');
  });

  it('uses the rail on tablets and a drawer on phones, without the collapse toggle', () => {
    width = 1000;
    const { result } = renderHook(() => useNavLayout('overview'));
    expect(result.current.mode).toBe('rail');
    expect(result.current.toggleCollapsed).toBeUndefined();
    act(() => setWidth(500));
    expect(result.current.viewport).toBe('phone');
    expect(result.current.mode).toBe('drawer');
  });

  it('closes the drawer when the page changes', () => {
    width = 500;
    const { result, rerender } = renderHook(({ page }) => useNavLayout(page), { initialProps: { page: 'overview' } });
    act(() => result.current.openNav());
    expect(result.current.open).toBe(true);
    rerender({ page: 'alerts' });
    expect(result.current.open).toBe(false);
  });

  it('closes the drawer when the viewport changes, and on closeNav', () => {
    width = 500;
    const { result } = renderHook(() => useNavLayout('overview'));
    act(() => result.current.openNav());
    act(() => setWidth(1000));
    expect(result.current.open).toBe(false);
    act(() => result.current.openNav());
    act(() => result.current.closeNav());
    expect(result.current.open).toBe(false);
  });
});

describe('fleetSummary', () => {
  it('puts each cluster in one bucket, worst first', () => {
    expect(fleetBucket({ overall_status: 'Critical' })).toBe('critical');
    expect(fleetBucket({ overall_status: 'Healthy', problematic_pods_count: 3, ready_nodes: 1, total_nodes: 1 })).toBe('warning');
    expect(fleetBucket({ overall_status: 'Warning', problematic_pods_count: 3, ready_nodes: 1, total_nodes: 1 })).toBe('warning');
    expect(fleetBucket({ overall_status: 'Healthy', ready_nodes: 1, total_nodes: 2 })).toBe('critical');
    expect(fleetBucket({ overall_status: 'Warning', ready_nodes: 1, total_nodes: 1 })).toBe('warning');
    expect(fleetBucket({ overall_status: 'Healthy', problematic_pods_count: 1, ready_nodes: 1, total_nodes: 1 })).toBe('warning');
    expect(fleetBucket({ overall_status: 'Healthy', ready_nodes: 2, total_nodes: 2 })).toBe('healthy');
    expect(fleetBucket({ overall_status: 'Healthy', ready_nodes: 0, total_nodes: 0 })).toBe('other');
    expect(fleetBucket({ overall_status: 'Offline' })).toBe('other');
    expect(fleetBucket({ overall_status: 'Offline', problematic_pods_count: 5, ready_nodes: 1, total_nodes: 2 })).toBe('other');
    expect(fleetBucket({ overall_status: null, problematic_pods_count: null, ready_nodes: null, total_nodes: null })).toBe('other');
  });

  it('counts every cluster once, so the buckets add up to the fleet', () => {
    // Before part D, a Critical cluster with failing pods also counted as Warning, and the cards summed past the total.
    const fleet = [
      { overall_status: 'Critical', problematic_pods_count: 1, ready_nodes: 1, total_nodes: 2 },
      { overall_status: 'Warning', problematic_pods_count: 5 },
      { overall_status: 'Healthy', ready_nodes: 3, total_nodes: 3 },
      { overall_status: 'Offline' },
    ];
    const s = summarizeFleet(fleet);
    expect(s).toEqual({ total: 4, critical: 1, warning: 1, healthy: 1, other: 1, healthPct: 25 });
    expect(s.critical + s.warning + s.healthy + s.other).toBe(s.total);
  });

  it('reports 0% for an empty fleet', () => {
    expect(summarizeFleet([])).toEqual({ total: 0, critical: 0, warning: 0, healthy: 0, other: 0, healthPct: 0 });
  });
});

describe('FleetSummaryBanner', () => {
  it('shows the counts and opens the page behind each card', () => {
    const onNavigate = vi.fn();
    const onOpenScorecard = vi.fn();
    const clusters = [
      { overall_status: 'Healthy', ready_nodes: 1, total_nodes: 1 },
      { overall_status: 'Critical', ready_nodes: 1, total_nodes: 1 },
    ];
    render(<FleetSummaryBanner clusters={clusters} onNavigate={onNavigate} onOpenScorecard={onOpenScorecard} />);
    expect(screen.getByText('Monitoring 2 clusters')).toBeInTheDocument();
    expect(screen.getByText('50%')).toBeInTheDocument();
    expect(screen.getByText('1 of 2 clusters healthy')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Critical'));
    expect(onNavigate).toHaveBeenLastCalledWith('incidents');
    fireEvent.click(screen.getByText('Total Clusters'));
    expect(onNavigate).toHaveBeenLastCalledWith('clusters');
    fireEvent.click(screen.getByText('Fleet Universe'));
    expect(onNavigate).toHaveBeenLastCalledWith('overview');
    fireEvent.click(screen.getByText('Fleet Health'));
    expect(onOpenScorecard).toHaveBeenCalledTimes(1);
  });

  it('waits for a cluster when the fleet is empty', () => {
    render(<FleetSummaryBanner clusters={[]} onNavigate={vi.fn()} onOpenScorecard={vi.fn()} />);
    expect(screen.getByText('N/A')).toBeInTheDocument();
    expect(screen.getByText('Awaiting Cluster Connection')).toBeInTheDocument();
    expect(screen.getByText('Monitoring 0 clusters')).toBeInTheDocument();
  });
});

describe('loadWidgetOrder', () => {
  beforeEach(() => localStorage.clear());

  it('uses the default order when nothing is saved or the value is not a list', () => {
    expect(loadWidgetOrder()).toEqual(['orbit_feed', 'matrix_map']);
    localStorage.setItem('zelqora_widget_order', '{"a":1}');
    expect(loadWidgetOrder()).toEqual(['orbit_feed', 'matrix_map']);
    localStorage.setItem('zelqora_widget_order', 'not json');
    expect(loadWidgetOrder()).toEqual(['orbit_feed', 'matrix_map']);
  });

  it('keeps a saved order', () => {
    localStorage.setItem('zelqora_widget_order', '["matrix_map","orbit_feed"]');
    expect(loadWidgetOrder()).toEqual(['matrix_map', 'orbit_feed']);
  });

  it('drops unknown and repeated widgets, and appends missing ones', () => {
    localStorage.setItem('zelqora_widget_order', '["matrix_map","ghost","matrix_map"]');
    expect(loadWidgetOrder()).toEqual(['matrix_map', 'orbit_feed']);
    localStorage.setItem('zelqora_widget_order', '[]');
    expect(loadWidgetOrder()).toEqual(['orbit_feed', 'matrix_map']);
  });
});
