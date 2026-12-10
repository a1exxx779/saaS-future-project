// Audit v4 item 11, part A: the app shell adapts to phones and tablets.
import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import Sidebar from '../components/Sidebar';
import Header from '../components/Header';
import { useViewport } from '../hooks/useViewport';
import { NAV_ITEMS, pageTitle } from '../navigation';

function mockWindowWidth(initial) {
  let width = initial;
  const listeners = new Set();
  const matchMedia = vi.fn((query) => {
    const max = Number(/max-width:\s*([\d.]+)px/.exec(query)?.[1]);
    return {
      get matches() {
        return width <= max;
      },
      media: query,
      addEventListener: (_type, cb) => listeners.add(cb),
      removeEventListener: (_type, cb) => listeners.delete(cb),
    };
  });
  vi.stubGlobal('matchMedia', matchMedia);
  window.matchMedia = matchMedia;
  return (next) => {
    width = next;
    listeners.forEach((cb) => cb());
  };
}

const headerProps = (overrides = {}) => ({
  user: { email: 'oncall@example.com' },
  onBackToOverview: vi.fn(),
  onOpenSecurityModal: vi.fn(),
  onOpenTerminalModal: vi.fn(),
  onOpenDocsModal: vi.fn(),
  onOpenSplashTour: vi.fn(),
  onOpenGitOpsModal: vi.fn(),
  onOpenReportModal: vi.fn(),
  onOpenAuthModal: vi.fn(),
  onLogout: vi.fn(),
  onSearchChange: vi.fn(),
  ...overrides,
});

afterEach(() => {
  vi.unstubAllGlobals();
  delete window.matchMedia;
});

describe('useViewport', () => {
  it('reports phone below 768 px, tablet below 1200 px, desktop above, and follows resizes', () => {
    const resize = mockWindowWidth(390);
    const { result } = renderHook(() => useViewport());
    expect(result.current).toBe('phone');
    act(() => resize(768));
    expect(result.current).toBe('tablet');
    act(() => resize(1199));
    expect(result.current).toBe('tablet');
    act(() => resize(1200));
    expect(result.current).toBe('desktop');
  });

  it('is desktop without matchMedia', () => {
    const { result } = renderHook(() => useViewport());
    expect(result.current).toBe('desktop');
  });
});

describe('page titles', () => {
  it('has a header title for every page, and the overview for an unknown one', () => {
    expect(pageTitle('approvals')).toBe('Approvals');
    expect(pageTitle('incidents')).toBe('Incidents');
    expect(pageTitle('nope')).toBe('Fleet Overview');
    expect(NAV_ITEMS.every((item) => item.title && item.label)).toBe(true);
  });
});

describe('Sidebar', () => {
  it('as a closed drawer is hidden and out of the tab order', () => {
    const { container } = render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="drawer" open={false} onClose={vi.fn()} />);
    const aside = container.querySelector('#app-sidebar');
    expect(aside).toHaveAttribute('aria-hidden', 'true');
    expect(aside).not.toHaveClass('is-open');
    container.querySelectorAll('.sidebar-item').forEach((item) => expect(item).toHaveAttribute('tabindex', '-1'));
  });

  it('as an open drawer takes the focus, closes on Escape, and closes after navigating', () => {
    const onClose = vi.fn();
    const setActiveTab = vi.fn();
    render(<Sidebar activeTab="incidents" setActiveTab={setActiveTab} mode="drawer" open onClose={onClose} />);
    expect(document.activeElement).toHaveTextContent('INCIDENTS');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /APPROVALS/ }));
    expect(setActiveTab).toHaveBeenCalledWith('approvals');
    expect(onClose).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: 'Close navigation' }));
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it('as a rail keeps every entry named for tooltips and screen readers', () => {
    const onToggle = vi.fn();
    render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="rail" onToggleCollapsed={onToggle} />);
    const approvals = screen.getByRole('button', { name: 'Approvals' });
    expect(approvals).toHaveAttribute('title', 'Approvals');
    expect(screen.getByRole('status')).toHaveTextContent(/backend/i);
    fireEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(onToggle).toHaveBeenCalled();
  });

  it('offers collapsing only when given a handler (desktop)', () => {
    const { rerender } = render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="full" onToggleCollapsed={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Collapse sidebar' })).toBeInTheDocument();
    rerender(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="rail" />);
    expect(screen.queryByRole('button', { name: /sidebar/i })).toBeNull();
  });
});

describe('Header', () => {
  it('shows the page title as the heading', () => {
    render(<Header {...headerProps({ title: 'Approvals' })} />);
    expect(screen.getByRole('heading', { level: 1, name: 'Approvals' })).toBeInTheDocument();
  });

  it('on a tablet keeps the tool buttons, named, with icons only', () => {
    const props = headerProps();
    const { container } = render(<Header {...props} viewport="tablet" />);
    expect(container.querySelector('header')).toHaveClass('header-tablet');
    fireEvent.click(screen.getByRole('button', { name: 'Terminal' }));
    expect(props.onOpenTerminalModal).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Reports & FinOps' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open navigation' })).toBeNull();
  });

  it('on a phone opens the navigation from a menu button', () => {
    const onOpenNav = vi.fn();
    const { rerender } = render(<Header {...headerProps({ onOpenNav })} viewport="phone" />);
    const toggle = screen.getByRole('button', { name: 'Open navigation' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(toggle).toHaveAttribute('aria-controls', 'app-sidebar');
    fireEvent.click(toggle);
    expect(onOpenNav).toHaveBeenCalled();
    rerender(<Header {...headerProps({ onOpenNav })} viewport="phone" navOpen />);
    expect(screen.getByRole('button', { name: 'Open navigation' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('on a phone moves the tools into one More menu', () => {
    const props = headerProps();
    render(<Header {...props} viewport="phone" />);
    expect(screen.queryByRole('button', { name: 'Terminal' })).toBeNull();

    const more = screen.getByRole('button', { name: 'More tools' });
    fireEvent.click(more);
    expect(more).toHaveAttribute('aria-expanded', 'true');
    const items = screen.getAllByRole('menuitem').map((el) => el.textContent);
    expect(items).toEqual(
      expect.arrayContaining(['GitOps', 'Reports & FinOps', 'Terminal', 'Security', 'Docs & Setup', 'Product tour'])
    );

    fireEvent.click(screen.getByRole('menuitem', { name: 'Security' }));
    expect(props.onOpenSecurityModal).toHaveBeenCalled();
    expect(screen.queryByRole('menu')).toBeNull();

    fireEvent.click(more);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();

    fireEvent.click(more);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).toBeNull();
  });
});
