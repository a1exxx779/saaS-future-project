// v4 item 16, part C: what App does as a whole (session, navigation, fleet summary, search, SSO callback), pinned
// before part D splits its state up.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({
  soundFx: new Proxy({}, { get: () => () => {} }),
}));

import App from '../App';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const USER = { id: 'u1', email: 'oncall@example.com', full_name: 'On Call', role: 'admin', org_id: 'org-1' };
const CLUSTERS = [
  { cluster_id: 'c-prod', name: 'prod-eu', provider: 'EKS', overall_status: 'Healthy', ready_nodes: 3, total_nodes: 3, total_pods: 40, problematic_pods_count: 0, issues: [] },
  { cluster_id: 'c-stage', name: 'staging-us', provider: 'GKE', overall_status: 'Warning', ready_nodes: 2, total_nodes: 2, total_pods: 12, problematic_pods_count: 1, issues: [] },
  { cluster_id: 'c-edge', name: 'edge-ap', provider: 'k3s', overall_status: 'Critical', ready_nodes: 1, total_nodes: 2, total_pods: 9, problematic_pods_count: 4, issues: [] },
];

class FakeEventSource {
  constructor(url) { this.url = url; }
  close() {}
}

let routes;
let fetchImpl;
function serve(overrides = {}) {
  routes = {
    'GET /api/v1/clusters?limit=500': () => json(CLUSTERS),
    'GET /api/v1/auth/me': () => json(USER),
    'POST /api/v1/auth/stream-token': () => json({ stream_token: 'st' }),
    'POST /api/v1/auth/logout': () => json({ status: 'ok' }),
    ...overrides,
  };
  fetchImpl = vi.fn(async (url, init = {}) => {
    const route = routes[`${init.method || 'GET'} ${url}`];
    // Pages load more than this test is about; an empty answer keeps them quiet.
    return route ? route(url, init) : json([]);
  });
  vi.stubGlobal('fetch', fetchImpl);
}
const called = (method, url) => fetchImpl.mock.calls.some(([u, i = {}]) => u === url && (i.method || 'GET') === method);

function signIn() {
  localStorage.setItem('zelqora_token', 'session-token');
  localStorage.setItem('zelqora_refresh_token', 'refresh-token');
  localStorage.setItem('zelqora_user', JSON.stringify(USER));
}

function Location() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}
const mount = (entry = '/') => render(<MemoryRouter initialEntries={[entry]}><App /><Location /></MemoryRouter>);
const location = () => screen.getByTestId('location').textContent;
const statCard = (title) => screen.getByText(title, { selector: '.stat-title' }).closest('[role="button"]');

describe('App', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('zelqora_hide_splash', 'true');
    vi.stubGlobal('EventSource', FakeEventSource);
    vi.stubGlobal('matchMedia', (query) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }));
    serve();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  describe('signed in', () => {
    beforeEach(signIn);

    it('summarises the fleet on the overview', async () => {
      mount();
      await waitFor(() => expect(within(statCard('Clusters')).getByText('3')).toBeInTheDocument());
      expect(within(statCard('Healthy')).getByText('1')).toBeInTheDocument();
      expect(within(statCard('Warning')).getByText('1')).toBeInTheDocument();
      expect(within(statCard('Critical')).getByText('1')).toBeInTheDocument();
      expect(within(statCard('Fleet health')).getByText('33%')).toBeInTheDocument();
      expect(within(statCard('Fleet health')).getByText('1 of 3 clusters healthy')).toBeInTheDocument();
      expect(called('GET', '/api/v1/auth/me')).toBe(true);
    });

    it('opens the page a stat card points to, from the keyboard too', async () => {
      mount();
      await waitFor(() => expect(within(statCard('Clusters')).getByText('3')).toBeInTheDocument());
      statCard('Critical').focus();
      fireEvent.keyDown(statCard('Critical'), { key: 'Enter' });
      await waitFor(() => expect(location()).toBe('/incidents'));
      await waitFor(() => expect(screen.queryByText('1 of 3 clusters healthy')).toBeNull()); // once the page has loaded
    });

    it('opens the report behind the fleet health from its card', async () => {
      mount();
      await waitFor(() => expect(within(statCard('Clusters')).getByText('3')).toBeInTheDocument());
      fireEvent.keyDown(statCard('Fleet health'), { key: ' ' });
      await waitFor(() => expect(location()).toBe('/reports'));
    });

    it('opens a deep link to a page, and the sidebar moves between pages', async () => {
      mount('/alerts');
      expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(/Alert/i);
      fireEvent.click(screen.getByRole('link', { name: 'Clusters' }));
      await waitFor(() => expect(location()).toBe('/clusters'));
      expect(await screen.findByText('staging-us')).toBeInTheDocument();
    });

    it('filters the clusters with the header search', async () => {
      mount('/clusters');
      expect(await screen.findByText('staging-us')).toBeInTheDocument();
      fireEvent.change(screen.getByRole('textbox', { name: /Search clusters/i }), { target: { value: 'gke' } });
      await waitFor(() => expect(screen.queryByText('prod-eu')).toBeNull());
      expect(screen.getByText('staging-us')).toBeInTheDocument();
    });

    it('goes to a page and to a cluster with Ctrl+K', async () => {
      mount();
      await waitFor(() => expect(within(statCard('Clusters')).getByText('3')).toBeInTheDocument());
      fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
      const field = await screen.findByRole('combobox', { name: 'Page, cluster or action' });
      expect(field).toHaveFocus();
      fireEvent.change(field, { target: { value: 'audit' } });
      fireEvent.keyDown(field, { key: 'Enter' });
      await waitFor(() => expect(location()).toBe('/audit'));
      expect(screen.queryByRole('combobox', { name: 'Page, cluster or action' })).toBeNull();

      fireEvent.click(screen.getByRole('button', { name: /^Go to a page or cluster/ }));
      fireEvent.change(await screen.findByRole('combobox', { name: 'Page, cluster or action' }), { target: { value: 'staging' } });
      fireEvent.click(screen.getByRole('option', { name: /staging-us/ }));
      await waitFor(() => expect(location()).toMatch(/cluster=/));
      expect(await screen.findByRole('dialog')).toBeInTheDocument();
    });

    it('puts text typed after Ctrl+K into the search of a page', async () => {
      mount();
      fireEvent.keyDown(window, { key: 'k', metaKey: true });
      fireEvent.change(await screen.findByRole('combobox', { name: 'Page, cluster or action' }), { target: { value: 'gke' } });
      fireEvent.click(await screen.findByRole('option', { name: 'Search the clusters for “gke”' }));
      await waitFor(() => expect(location()).toBe('/clusters'));
      expect(screen.getByRole('textbox', { name: /Search clusters/i })).toHaveValue('gke');
    });

    it('opens and closes the palette with Ctrl+K, but not over another dialog', async () => {
      mount();
      const press = (extra = {}) => fireEvent.keyDown(window, { key: 'k', ctrlKey: true, ...extra });
      const palette = () => screen.queryByRole('dialog', { name: 'Go to a page or cluster' });
      await screen.findByRole('button', { name: 'Sign Out' });
      press({ altKey: true }); // AltGr on some keyboards
      expect(palette()).toBeNull();
      press();
      await waitFor(() => expect(palette()).not.toBeNull());
      press();
      expect(palette()).toBeNull();
      fireEvent.click(screen.getByRole('button', { name: 'Security' }));
      await screen.findByRole('dialog');
      press();
      expect(palette()).toBeNull();
    });

    it('signs out: ends the session on the server, clears the browser, and says so', async () => {
      mount();
      fireEvent.click(await screen.findByRole('button', { name: 'Sign Out' }));
      await waitFor(() => expect(screen.getByText('Logged out successfully.')).toBeInTheDocument());
      const logout = fetchImpl.mock.calls.find(([u]) => u === '/api/v1/auth/logout');
      expect(JSON.parse(logout[1].body)).toEqual({ refresh_token: 'refresh-token' });
      expect(localStorage.getItem('zelqora_token')).toBeNull();
      expect(localStorage.getItem('zelqora_refresh_token')).toBeNull();
      expect(localStorage.getItem('zelqora_user')).toBeNull();
      expect(screen.getByRole('button', { name: /Sign In/i })).toBeInTheDocument();
    });

    it('signs out when the server no longer accepts the session', async () => {
      serve({ 'GET /api/v1/auth/me': () => json({ detail: 'Account suspended' }, 403) });
      mount();
      expect(await screen.findByRole('button', { name: /Sign In/i })).toBeInTheDocument();
      expect(localStorage.getItem('zelqora_token')).toBeNull();
      expect(localStorage.getItem('zelqora_user')).toBeNull();
    });

    it('takes a changed role from the server', async () => {
      serve({ 'GET /api/v1/auth/me': () => json({ ...USER, role: 'viewer' }) });
      mount();
      await waitFor(() => expect(JSON.parse(localStorage.getItem('zelqora_user')).role).toBe('viewer'));
    });

    it('signs out and warns when the session expires', async () => {
      mount();
      await screen.findByRole('button', { name: 'Sign Out' });
      act(() => window.dispatchEvent(new Event('zelqora:session-expired')));
      expect(await screen.findByText('Session expired — please sign in again.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Sign In/i })).toBeInTheDocument();
    });
  });

  describe('signed out', () => {
    it('offers sign-in and does not ask the server who the user is', async () => {
      mount();
      fireEvent.click(await screen.findByRole('button', { name: /Sign In/i }));
      expect(await screen.findByRole('dialog')).toBeInTheDocument();
      expect(called('GET', '/api/v1/auth/me')).toBe(false);
    });

    it('shows the product tour on a first visit', async () => {
      localStorage.removeItem('zelqora_hide_splash');
      mount();
      // The tour's code loads on demand, which can take a second when every test file runs at once on a busy computer.
      expect(await screen.findByRole('button', { name: /Open the dashboard/i }, { timeout: 4000 })).toBeInTheDocument();
    });
  });

  describe('SSO callback', () => {
    it('signs in with the code and state, then leaves the callback URL', async () => {
      serve({
        'POST /api/v1/auth/oidc/callback': () => json({ access_token: 'sso-token', refresh_token: 'sso-refresh', user: USER }),
      });
      mount('/auth/oidc/callback?code=the-code&state=state-ok');
      expect(await screen.findByText('Signed in via SSO as oncall@example.com')).toBeInTheDocument();
      expect(location()).toBe('/');
      const call = fetchImpl.mock.calls.find(([u]) => u === '/api/v1/auth/oidc/callback');
      expect(JSON.parse(call[1].body)).toEqual({ code: 'the-code', state: 'state-ok' });
      expect(localStorage.getItem('zelqora_token')).toBe('sso-token');
      expect(localStorage.getItem('zelqora_refresh_token')).toBe('sso-refresh');
    });

    it('reports a refused SSO sign-in and stores nothing', async () => {
      serve({ 'POST /api/v1/auth/oidc/callback': () => json({ detail: 'State expired' }, 400) });
      mount('/auth/oidc/callback?code=the-code&state=state-refused');
      expect(await screen.findByText('OIDC SSO Error: State expired')).toBeInTheDocument();
      expect(localStorage.getItem('zelqora_token')).toBeNull();
    });

    it('reports the error the identity provider sent back', async () => {
      mount('/auth/oidc/callback?error=access_denied&error_description=User%20cancelled');
      expect(await screen.findByText('OIDC Sign-In failed: User cancelled')).toBeInTheDocument();
      expect(called('POST', '/api/v1/auth/oidc/callback')).toBe(false);
    });
  });
});
