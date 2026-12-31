// Audit v4 item 11, part A: the app shell adapts to phones and tablets.
import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { act, fireEvent, render, renderHook, screen, within } from '@testing-library/react';
import Sidebar from '../components/Sidebar';
import Header from '../components/Header';
import PageTabs from '../components/PageTabs';
import { useViewport } from '../hooks/useViewport';
import { VALID_TABS } from '../hooks/useUrlRouter';
import { entryOf, isSearchable, NAV_ITEMS, NAV_MENU, pagePath, pageTitle } from '../navigation';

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
  user: { email: 'oncall@example.com', full_name: 'Ana Pop', role: 'admin' },
  onOpenSecurityModal: vi.fn(),
  onOpenTerminalModal: vi.fn(),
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
    expect(pageTitle('nope')).toBe('Overview');
    expect(NAV_ITEMS.every((item) => item.title)).toBe(true);
  });

  it('says which pages the search narrows down', () => {
    expect(NAV_ITEMS.filter(({ id }) => isSearchable(id)).map(({ id }) => id))
      .toEqual(['overview', 'incidents', 'clusters', 'nodes', 'pods', 'namespaces', 'showcase']);
  });

  it('has nine entries, each opening its first page', () => {
    expect(NAV_MENU.map(({ title, pages }) => [title, ...pages.map(({ id }) => id)])).toEqual([
      ['Overview', 'overview'],
      ['Incidents', 'incidents'],
      ['Approvals', 'approvals'],
      ['Clusters', 'clusters', 'nodes', 'pods', 'namespaces', 'resources', 'showcase'],
      ['Automation', 'rules', 'runbooks'],
      ['Changes', 'gitops', 'audit'],
      ['Costs', 'costs', 'reports'],
      ['Settings', 'settings', 'organization', 'sign-in', 'alerts', 'ai', 'plan', 'data', 'server'],
      ['Help', 'faq'],
    ]);
    expect(entryOf('nodes').title).toBe('Clusters');
    expect(entryOf('nope').title).toBe('Overview');
  });

  it('has every page in the menu once', () => {
    expect(NAV_ITEMS.map((item) => item.id).sort()).toEqual([...VALID_TABS].sort());
    expect(pagePath('overview')).toBe('/');
    expect(pagePath('audit')).toBe('/audit');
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
    expect(document.activeElement).toHaveTextContent('Incidents');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('link', { name: 'Approvals' }));
    expect(setActiveTab).toHaveBeenCalledWith('approvals');
    expect(onClose).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: 'Close navigation' }));
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it('as a rail keeps every entry named for tooltips and screen readers', () => {
    const onToggle = vi.fn();
    render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="rail" onToggleCollapsed={onToggle} />);
    const approvals = screen.getByRole('link', { name: 'Approvals' });
    expect(approvals).toHaveAttribute('title', 'Approvals');
    expect(screen.getByRole('status')).toHaveTextContent(/backend/i);
    fireEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(onToggle).toHaveBeenCalled();
  });

  it('lists the entries, and marks the one the page is under', () => {
    const { rerender } = render(<Sidebar activeTab="clusters" setActiveTab={vi.fn()} />);
    const entries = within(screen.getByRole('list')).getAllByRole('link');
    expect(entries.map((entry) => entry.textContent)).toEqual(NAV_MENU.map(({ title }) => title));
    const marked = () => entries.filter((entry) => entry.hasAttribute('aria-current')).map((entry) => [entry.textContent, entry.getAttribute('aria-current')]);
    expect(marked()).toEqual([['Clusters', 'page']]);
    rerender(<Sidebar activeTab="nodes" setActiveTab={vi.fn()} />);
    expect(marked()).toEqual([['Clusters', 'true']]); // the page itself is the tab's
    expect(entries[3]).toHaveClass('active');
  });

  it('shows how much waits on a page, also in the rail', () => {
    const counts = { incidents: { text: '3', note: '3 open' } };
    const { rerender } = render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} counts={counts} />);
    expect(screen.getByRole('link', { name: /^Incidents ?\(3 open\)$/ })).toHaveTextContent('3');
    expect(screen.getByRole('link', { name: 'Approvals' })).toHaveTextContent(/^Approvals$/);
    rerender(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="rail" counts={counts} />);
    expect(screen.getByRole('link', { name: /^Incidents ?\(3 open\)$/ })).toHaveAttribute('title', 'Incidents, 3 open');
  });

  it('leaves a Ctrl+click to the browser, which opens a new tab', () => {
    const setActiveTab = vi.fn();
    render(<Sidebar activeTab="overview" setActiveTab={setActiveTab} />);
    const clusters = screen.getByRole('link', { name: 'Clusters' });
    clusters.addEventListener('click', (e) => e.preventDefault()); // jsdom can't navigate
    fireEvent.click(clusters, { ctrlKey: true });
    expect(setActiveTab).not.toHaveBeenCalled();
    fireEvent.click(clusters);
    expect(setActiveTab).toHaveBeenCalledWith('clusters');
  });

  it('offers collapsing only when given a handler (desktop)', () => {
    const { rerender } = render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="full" onToggleCollapsed={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Collapse sidebar' })).toBeInTheDocument();
    rerender(<Sidebar activeTab="overview" setActiveTab={vi.fn()} mode="rail" />);
    expect(screen.queryByRole('button', { name: /sidebar/i })).toBeNull();
  });
});

describe('PageTabs', () => {
  it('links to each page of the open entry, and marks the one that is shown', () => {
    render(<PageTabs activeTab="pods" setActiveTab={vi.fn()} />);
    const tabs = within(screen.getByRole('navigation', { name: 'Clusters: pages' })).getAllByRole('link');
    expect(tabs.map((tab) => [tab.textContent, tab.getAttribute('href'), tab.getAttribute('aria-current')])).toEqual([
      ['Clusters', '/clusters', null], ['Nodes', '/nodes', null], ['Pods', '/pods', 'page'],
      ['Namespaces', '/namespaces', null], ['Resources', '/resources', null], ['3D View', '/showcase', null],
    ]);
  });

  it('is not there for an entry with one page', () => {
    for (const { pages } of NAV_MENU.filter((entry) => entry.pages.length === 1)) {
      const { container, unmount } = render(<PageTabs activeTab={pages[0].id} setActiveTab={vi.fn()} />);
      expect(container).toBeEmptyDOMElement();
      unmount();
    }
  });

  it('opens a page with a click, and leaves a Ctrl+click to the browser', () => {
    const setActiveTab = vi.fn();
    render(<PageTabs activeTab="settings" setActiveTab={setActiveTab} />);
    const alerts = screen.getByRole('link', { name: 'Alerts' });
    alerts.addEventListener('click', (e) => e.preventDefault()); // jsdom can't navigate
    fireEvent.click(alerts, { ctrlKey: true });
    expect(setActiveTab).not.toHaveBeenCalled();
    fireEvent.click(alerts);
    expect(setActiveTab).toHaveBeenCalledExactlyOnceWith('alerts');
  });
});

describe('Header', () => {
  it('shows the page title as the heading', () => {
    render(<Header {...headerProps({ title: 'Approvals' })} />);
    expect(screen.getByRole('heading', { level: 1, name: 'Approvals' })).toBeInTheDocument();
  });

  it('has a search only where there is a list to narrow down, and elsewhere one button to go somewhere', () => {
    const props = headerProps({ onOpenPalette: vi.fn() });
    const { rerender } = render(<Header {...props} searchable />);
    expect(screen.getByRole('textbox', { name: /Search clusters/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Go to a page or cluster/ }));
    rerender(<Header {...props} searchable={false} />);
    expect(screen.queryByRole('textbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Go to a page or cluster/ }));
    expect(props.onOpenPalette).toHaveBeenCalledTimes(2);
  });

  const openAccount = () => {
    const button = screen.getByRole('button', { name: /account and tools$/ });
    fireEvent.click(button);
    return button;
  };
  const items = () => screen.getAllByRole('menuitem').map((el) => el.textContent);

  it.each(['desktop', 'tablet', 'phone'])('keeps the tools in one menu, under the name of who is signed in (%s)', (viewport) => {
    const props = headerProps();
    const { container } = render(<Header {...props} viewport={viewport} />);
    expect(container.querySelector('header')).toHaveClass(`header-${viewport}`);
    expect(screen.queryByRole('button', { name: /terminal|security|sign out/i })).toBeNull();
    const account = openAccount();
    expect(account).toHaveAccessibleName('Ana Pop: account and tools');
    expect(account).toHaveTextContent('Ana Pop');
    expect(account).toHaveAttribute('aria-expanded', 'true');
    expect(items()).toEqual(['Terminal', 'Security checks', expect.stringMatching(/^Turn sounds o/), 'Sign out']);

    fireEvent.click(screen.getByRole('menuitem', { name: 'Terminal' }));
    expect(props.onOpenTerminalModal).toHaveBeenCalledOnce();
    expect(screen.queryByRole('menu')).toBeNull();
    openAccount();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
    expect(props.onLogout).toHaveBeenCalledOnce();
  });

  it.each(['operator', 'viewer'])('leaves out the terminal, which the server refuses to an %s', (role) => {
    render(<Header {...headerProps({ user: { email: 'a@example.com', role } })} />);
    expect(openAccount()).toHaveAccessibleName('a@example.com: account and tools');
    expect(items()).toEqual(['Security checks', expect.stringMatching(/^Turn sounds o/), 'Sign out']);
  });

  it('moves through the account menu with the arrow keys, and hands the focus back', () => {
    const props = headerProps();
    render(<Header {...props} />);
    const account = openAccount();
    const [terminal, security, , signOut] = screen.getAllByRole('menuitem');
    expect(terminal).toHaveFocus();
    fireEvent.keyDown(terminal, { key: 'ArrowDown' });
    expect(security).toHaveFocus();
    fireEvent.keyDown(security, { key: 'End' });
    expect(signOut).toHaveFocus();
    fireEvent.keyDown(signOut, { key: 'ArrowDown' });
    expect(terminal).toHaveFocus();
    fireEvent.keyDown(terminal, { key: 'ArrowUp' });
    expect(signOut).toHaveFocus();
    fireEvent.click(security);
    expect(props.onOpenSecurityModal).toHaveBeenCalled();
    expect(screen.queryByRole('menu')).toBeNull();
    expect(account).toHaveFocus();
  });

  it('closes the account menu with Escape and with a tap outside it', () => {
    render(<Header {...headerProps()} />);
    const account = openAccount();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(account).toHaveFocus();
    openAccount();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).toBeNull();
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
});
