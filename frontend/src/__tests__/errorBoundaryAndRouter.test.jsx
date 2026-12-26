// v4 item 16, part C: the app-wide error boundary, and how the URL drives the tab and the selected cluster.
import React, { useState } from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import ErrorBoundary from '../components/ErrorBoundary';
import { useUrlRouter } from '../hooks/useUrlRouter';

describe('ErrorBoundary', () => {
  // The render errors below are on purpose: keep jsdom from printing each one as if it were a failure.
  const swallow = (event) => event.preventDefault();
  beforeEach(() => window.addEventListener('error', swallow));
  afterEach(() => {
    window.removeEventListener('error', swallow);
    vi.restoreAllMocks();
  });

  let shouldThrow = true;
  function Flaky() {
    if (shouldThrow) throw new Error('render exploded');
    return <p>Recovered content</p>;
  }

  it('shows the error and lets the user recover the component', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    shouldThrow = true;
    const onReset = vi.fn();
    render(<ErrorBoundary onReset={onReset}><Flaky /></ErrorBoundary>);

    expect(screen.getByRole('heading', { name: 'This page stopped working' })).toBeInTheDocument();
    expect(screen.getByText('Error: render exploded')).toBeInTheDocument();
    expect(console.error).toHaveBeenCalledWith('ZELQORA Caught Unhandled Component Error:', expect.any(Error), expect.anything());

    shouldThrow = false;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(screen.getByText('Recovered content')).toBeInTheDocument();
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it('uses the fallback it is given', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    shouldThrow = true;
    render(<ErrorBoundary fallback={<p>Custom fallback</p>}><Flaky /></ErrorBoundary>);
    expect(screen.getByText('Custom fallback')).toBeInTheDocument();
  });

  it('reloads the page from the full-screen view', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const reload = vi.fn();
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, reload });
    shouldThrow = true;
    render(<ErrorBoundary><Flaky /></ErrorBoundary>);
    fireEvent.click(screen.getByRole('button', { name: 'Reload the page' }));
    expect(reload).toHaveBeenCalled();
  });

  it('renders its children when nothing fails', () => {
    shouldThrow = false;
    render(<ErrorBoundary><Flaky /></ErrorBoundary>);
    expect(screen.getByText('Recovered content')).toBeInTheDocument();
  });
});

describe('useUrlRouter', () => {
  const CLUSTERS = [{ cluster_id: 'c-prod', name: 'prod' }, { id: 'c-legacy', name: 'legacy' }];
  let api;

  function Harness({ clusters = CLUSTERS, initialTab = 'overview' }) {
    const [activeTab, setActiveTab] = useState(initialTab);
    const [selectedCluster, setSelectedCluster] = useState(null);
    const location = useLocation();
    const { navigateToTab } = useUrlRouter({ activeTab, setActiveTab, selectedCluster, setSelectedCluster, clusters });
    api = { navigateToTab, setSelectedCluster };
    return (
      <div>
        <span data-testid="url">{location.pathname + location.search}</span>
        <span data-testid="tab">{activeTab}</span>
        <span data-testid="selected">{selectedCluster ? selectedCluster.cluster_id || selectedCluster.id : 'none'}</span>
      </div>
    );
  }
  // StrictMode, as in main.jsx: effects run twice on mount, which a "first run" guard would not survive.
  const mount = (entry, props) => render(
    <React.StrictMode><MemoryRouter initialEntries={[entry]}><Harness {...props} /></MemoryRouter></React.StrictMode>
  );
  const url = () => screen.getByTestId('url').textContent;

  // The clusters are already loaded when the page mounts: the link's cluster must survive the first render.
  it.each([['c-prod'], ['c-legacy']])('opens the tab and the cluster %s a link names, by cluster_id or id', (id) => {
    mount(`/incidents?cluster=${id}`);
    expect(screen.getByTestId('tab')).toHaveTextContent('incidents');
    expect(screen.getByTestId('selected')).toHaveTextContent(id);
    expect(url()).toBe(`/incidents?cluster=${id}`);
  });

  it('ignores a cluster the fleet does not have', () => {
    mount('/clusters?cluster=c-unknown');
    expect(screen.getByTestId('selected')).toHaveTextContent('none');
  });

  it('leaves the open incident behind when it goes to another page, and to the list', () => {
    mount('/incidents?incident=inc-1&keep=1');
    act(() => api.navigateToTab('incidents'));
    expect(url()).toBe('/incidents?keep=1');
  });

  it('navigates to a tab, keeping the selected cluster and dropping ?tab= and sign-in leftovers', () => {
    mount('/?tab=alerts&code=abc&state=xyz&iss=idp&keep=1');
    act(() => api.navigateToTab('pods', 'c-prod'));
    expect(screen.getByTestId('tab')).toHaveTextContent('pods');
    expect(url()).toBe('/pods?keep=1&cluster=c-prod');
    expect(screen.getByTestId('selected')).toHaveTextContent('c-prod');

    act(() => api.navigateToTab('overview', null));
    expect(url()).toBe('/?keep=1');
    expect(screen.getByTestId('selected')).toHaveTextContent('none');
  });

  it('sends an unknown tab to the overview', () => {
    mount('/clusters');
    act(() => api.navigateToTab('not-a-tab', null));
    expect(screen.getByTestId('tab')).toHaveTextContent('overview');
    expect(url()).toBe('/');
  });

  it('writes the selected cluster into the URL, and removes it when deselected', () => {
    mount('/clusters?code=abc');
    act(() => api.setSelectedCluster(CLUSTERS[0]));
    expect(url()).toBe('/clusters?cluster=c-prod');
    act(() => api.setSelectedCluster(null));
    expect(url()).toBe('/clusters');
  });

  it('leaves the URL alone on the sign-in callback page', () => {
    mount('/auth/oidc/callback?code=abc&state=xyz');
    act(() => api.setSelectedCluster(CLUSTERS[0]));
    expect(url()).toBe('/auth/oidc/callback?code=abc&state=xyz');
  });
});
