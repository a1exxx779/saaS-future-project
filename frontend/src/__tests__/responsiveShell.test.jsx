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
  user: { email: 'oncall@example.com', role: 'admin' },
  onOpenSecurityModal: vi.fn(),
  onOpenTerminalModal: vi.fn(),
  onOpenDocsModal: vi.fn(),
  onOpenSplashTour: vi.fn(),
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
      ['Runbooks', 'runbooks'],
      ['Changes', 'gitops', 'audit'],
      ['Reports', 'reports'],
      ['Settings', 'settings', 'organization', 'alerts'],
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

  it.each(['operator', 'viewer'])('leaves out the terminal, which the server refuses to an %s', (role) => {
    const { rerender } = render(<Header {...headerProps({ user: { email: 'a@example.com', role } })} />);
    expect(screen.queryByRole('button', { name: 'Terminal' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Security' })).toBeInTheDocument();
    rerender(<Header {...headerProps({ user: { email: 'a@example.com', role } })} viewport="phone" />);
    fireEvent.click(screen.getByRole('button', { name: 'More tools' }));
    expect(screen.queryByRole('menuitem', { name: 'Terminal' })).toBeNull();
  });

  it('on a tablet keeps the tool buttons, named, with icons only', () => {
    const props = headerProps();
    const { container } = render(<Header {...props} viewport="tablet" />);
    expect(container.querySelector('header')).toHaveClass('header-tablet');
    fireEvent.click(screen.getByRole('button', { name: 'Terminal' }));
    expect(props.onOpenTerminalModal).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Security' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open navigation' })).toBeNull();
  });

  it.each(['desktop', 'tablet', 'phone'])('repeats no page of the menu (%s)', (viewport) => {
    render(<Header {...headerProps()} viewport={viewport} />);
    fireEvent.click(screen.getByRole('button', { name: 'More tools' }));
    const names = [...screen.getAllByRole('button'), ...screen.getAllByRole('menuitem')].map((el) => el.getAttribute('aria-label') || el.textContent);
    expect(names).toEqual(expect.arrayContaining(['Terminal', 'Security', 'Setup guide', 'Product tour']));
    expect(names.filter((name) => /gitops|reports|overview/i.test(name))).toEqual([]);
  });

  it('moves through the More menu with the arrow keys, and hands the focus back', () => {
    const props = headerProps();
    render(<Header {...props} />);
    const more = screen.getByRole('button', { name: 'More tools' });
    fireEvent.click(more);
    const [docs, tour, sounds] = screen.getAllByRole('menuitem');
    expect(docs).toHaveFocus();
    fireEvent.keyDown(docs, { key: 'ArrowDown' });
    expect(tour).toHaveFocus();
    fireEvent.keyDown(tour, { key: 'End' });
    expect(sounds).toHaveFocus();
    fireEvent.keyDown(sounds, { key: 'ArrowDown' });
    expect(docs).toHaveFocus();
    fireEvent.keyDown(docs, { key: 'ArrowUp' });
    expect(sounds).toHaveFocus();
    fireEvent.click(docs);
    expect(props.onOpenDocsModal).toHaveBeenCalled();
    expect(screen.queryByRole('menu')).toBeNull();
    expect(more).toHaveFocus();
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
    expect(items).toEqual(['Terminal', 'Security', 'Setup guide', 'Product tour', expect.stringMatching(/^Turn sounds o/)]);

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
