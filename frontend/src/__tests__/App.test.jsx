// v4 item 16, part C: what App does as a whole (session, navigation, fleet summary, search, SSO callback), pinned
// before part D splits its state up.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { createEvent, render, screen, fireEvent, waitFor, act, within } from '@testing-library/react';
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
  localStorage.setItem('zelqora_user', JSON.stringify(USER));
}

function Location() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}
const mount = (entry = '/') => render(<MemoryRouter initialEntries={[entry]}><App /><Location /></MemoryRouter>);
const location = () => screen.getByTestId('location').textContent;
const signInScreen = () => screen.getByRole('heading', { name: 'Sign in to ZELQORA' });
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

    it('shows the pages of a menu entry as tabs, and no tabs for an entry with one page', async () => {
      mount('/clusters');
      expect(await screen.findByText('staging-us')).toBeInTheDocument();
      fireEvent.click(within(screen.getByRole('navigation', { name: 'Clusters: pages' })).getByRole('link', { name: 'Resources' }));
      await waitFor(() => expect(location()).toBe('/resources'));
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Resources');
      const menu = within(screen.getByRole('navigation', { name: 'Pages' }));
      expect(menu.getByRole('link', { name: 'Clusters' })).toHaveAttribute('aria-current', 'true');
      fireEvent.click(menu.getByRole('link', { name: 'Runbooks' }));
      await waitFor(() => expect(location()).toBe('/runbooks'));
      expect(screen.getAllByRole('navigation')).toHaveLength(1);
    });

    it.each([
      ['/reports?costs_sort=cluster', '/costs?costs_sort=cluster', 'Costs'],
      ['/reports?costs_page=2&cluster=c-prod', '/costs?costs_page=2&cluster=c-prod', 'Costs'],
      ['/reports?sort=health', '/reports?sort=health', 'Reports'],
    ])('a link from before the costs had their own page still opens what it names: %s', async (link, opened, title) => {
      mount(link);
      await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(title));
      expect(location()).toBe(opened);
    });

    it('offers the guides on the Help page', async () => {
      mount('/faq');
      for (const [guide, dialog] of [['Setup guide', 'Setup guide'], ['Product tour', 'Product tour'], ['Keyboard shortcuts', 'Keyboard shortcuts']]) {
        fireEvent.click(within(await screen.findByRole('region', { name: 'Guides' })).getByRole('button', { name: guide }));
        expect(await screen.findByRole('dialog', { name: dialog })).toBeInTheDocument();
        fireEvent.keyDown(document, { key: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      }
    });

    it('does not offer the keyboard shortcuts on a phone', async () => {
      vi.stubGlobal('matchMedia', (query) => ({ matches: query.startsWith('(max-width'), media: query, addEventListener() {}, removeEventListener() {} }));
      mount('/faq');
      const guides = within(await screen.findByRole('region', { name: 'Guides' })).getAllByRole('button').map((button) => button.textContent);
      expect(guides).toEqual(['Setup guide', 'Product tour']);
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
      await waitFor(() => expect(location()).toBe('/clusters?q=gke')); // the search is in the address
      expect(screen.getByRole('textbox', { name: /Search clusters/i })).toHaveValue('gke');
    });

    it('opens and closes the palette with Ctrl+K, but not over another dialog', async () => {
      mount();
      const press = (extra = {}) => fireEvent.keyDown(window, { key: 'k', ctrlKey: true, ...extra });
      const palette = () => screen.queryByRole('dialog', { name: 'Go to a page or cluster' });
      await screen.findByRole('button', { name: /account and tools$/ });
      press({ altKey: true }); // AltGr on some keyboards
      expect(palette()).toBeNull();
      press();
      await waitFor(() => expect(palette()).not.toBeNull());
      press();
      expect(palette()).toBeNull();
      fireEvent.click(screen.getByRole('button', { name: /account and tools$/ }));
      fireEvent.click(screen.getByRole('menuitem', { name: 'Security checks' }));
      await screen.findByRole('dialog');
      press();
      expect(palette()).toBeNull();
    });

    it.each(['admin', 'operator'])('opens the terminal with Ctrl+B only for an admin (%s)', async (role) => {
      localStorage.setItem('zelqora_user', JSON.stringify({ ...USER, role }));
      serve({ 'GET /api/v1/auth/me': () => json({ ...USER, role }) });
      mount();
      await screen.findByRole('button', { name: /account and tools$/ });
      const event = createEvent.keyDown(window, { key: 'b', ctrlKey: true });
      fireEvent(window, event);
      expect(event.defaultPrevented).toBe(role === 'admin'); // left to the browser for everybody else
    });

    it('gives an admin the buttons to manage clusters, on their page and in the window of one', async () => {
      mount('/clusters');
      expect(await screen.findByRole('button', { name: 'Remove all (3)' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Open prod-eu' }));
      expect(await within(await screen.findByRole('dialog')).findByRole('button', { name: 'Disconnect' })).toBeInTheDocument();
    });

    it.each([['/pods', true], ['/settings', false], ['/', true], ['/costs', false], ['/reports', false]])('has a search on %s: %s', async (path, searchable) => {
      mount(path);
      await screen.findByRole('button', { name: /account and tools$/ });
      expect(screen.queryAllByRole('textbox', { name: /Search clusters/i })).toHaveLength(searchable ? 1 : 0);
    });

    it('signs out: ends the session on the server, clears the browser, and says so', async () => {
      mount();
      fireEvent.click(await screen.findByRole('button', { name: /account and tools$/ }));
      fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
      await waitFor(() => expect(screen.getByText('Logged out successfully.')).toBeInTheDocument());
      const logout = fetchImpl.mock.calls.find(([u]) => u === '/api/v1/auth/logout');
      expect(logout[1].headers.get('Authorization')).toBe('Bearer session-token');
      expect(logout[1].headers.get('X-Zelqora-Session')).toBe('cookie'); // the server ends the cookie's session too
      expect(localStorage.getItem('zelqora_token')).toBeNull();
      expect(localStorage.getItem('zelqora_user')).toBeNull();
      expect(signInScreen()).toBeInTheDocument();
      expect(screen.queryByRole('navigation')).toBeNull(); // nothing of the app is left behind the doors
    });

    it('signs out when the server no longer accepts the session', async () => {
      serve({ 'GET /api/v1/auth/me': () => json({ detail: 'Account suspended' }, 403) });
      mount();
      expect(await screen.findByRole('heading', { name: 'Sign in to ZELQORA' })).toBeInTheDocument();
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
      await screen.findByRole('button', { name: /account and tools$/ });
      act(() => window.dispatchEvent(new Event('zelqora:session-expired')));
      expect(await screen.findByText('Session expired — please sign in again.')).toBeInTheDocument();
      expect(signInScreen()).toBeInTheDocument();
    });
  });

  describe('signed out', () => {
    const signInWithPassword = () => {
      fireEvent.change(screen.getByLabelText('Email address'), { target: { value: USER.email } });
      fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'Correct-Horse-Battery-9' } });
      fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    };
    const SESSION = { access_token: 'new-token', refresh_token: null, user: USER };

    it('shows the sign-in screen alone, and asks the server for nothing of the app', () => {
      mount('/audit');
      expect(signInScreen()).toBeInTheDocument();
      expect(screen.queryByRole('navigation')).toBeNull();
      expect(called('GET', '/api/v1/auth/me')).toBe(false);
      expect(called('GET', '/api/v1/clusters?limit=500')).toBe(false);
    });

    it('keeps the shortcuts off until someone is signed in', () => {
      mount();
      fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
      fireEvent.keyDown(window, { key: 'b', ctrlKey: true });
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    it('opens the page that was asked for after signing in, and moves the focus into it', async () => {
      serve({ 'POST /api/v1/auth/login': () => json(SESSION) });
      mount('/alerts');
      signInWithPassword();
      expect(await screen.findByRole('heading', { level: 1, name: /Alert/i })).toBeInTheDocument();
      await waitFor(() => expect(screen.queryByRole('heading', { name: 'Sign in to ZELQORA' })).toBeNull());
      expect(location()).toBe('/alerts');
      expect(localStorage.getItem('zelqora_token')).toBe('new-token');
      expect(screen.getByRole('main')).toHaveFocus();
    });

    it("doesn't show the next person the cluster that was open when the session ended", async () => {
      signIn();
      serve({ 'POST /api/v1/auth/login': () => json({ ...SESSION, user: { ...USER, id: 'u2' } }) });
      mount('/clusters?cluster=c-prod');
      expect(await screen.findByRole('dialog')).toBeInTheDocument();
      act(() => window.dispatchEvent(new Event('zelqora:session-expired')));
      expect(screen.queryByRole('dialog')).toBeNull();
      routes['GET /api/v1/clusters?limit=500'] = () => json([]);
      signInWithPassword();
      expect(await screen.findByRole('navigation', { name: 'Pages' })).toBeInTheDocument();
      await waitFor(() => expect(screen.queryByRole('heading', { name: 'Sign in to ZELQORA' })).toBeNull());
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    it('stays shut after a wrong password, and says why', async () => {
      serve({ 'POST /api/v1/auth/login': () => json({ detail: 'Invalid email or password' }, 401) });
      mount();
      signInWithPassword();
      expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password');
      expect(signInScreen()).toBeInTheDocument();
      expect(screen.queryByRole('navigation')).toBeNull();
    });

    it('starts at the step of the link from an email, on the doors and not in a dialog', async () => {
      mount('/auth/reset#token=reset-token');
      expect(await screen.findByRole('heading', { name: 'Choose a new password' })).toBeInTheDocument();
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(location()).toBe('/');
    });

    it('shows the product tour on a first visit, once signed in', async () => {
      localStorage.removeItem('zelqora_hide_splash');
      serve({ 'POST /api/v1/auth/login': () => json(SESSION) });
      mount();
      expect(screen.queryByRole('dialog', { name: 'Product tour' })).toBeNull();
      signInWithPassword();
      // The tour's code loads on demand, which can take a second when every test file runs at once on a busy computer.
      expect(await screen.findByRole('dialog', { name: 'Product tour' }, { timeout: 4000 })).toBeInTheDocument();
    });
  });

  it('adds the demo cluster from the overview of a new organization, and keeps the focus on the page', async () => {
    signIn();
    let sent;
    serve({
      'GET /api/v1/clusters?limit=500': () => json([]),
      'POST /api/v1/clusters': (_url, init) => { sent = JSON.parse(init.body); return json({ cluster_id: 'demo-1', ...sent, overall_status: 'Healthy' }); },
    });
    mount('/');
    fireEvent.click(await screen.findByRole('button', { name: 'Add a demo cluster' }));
    expect(await screen.findByText('Demo cluster added.')).toBeInTheDocument();
    expect(sent).toMatchObject({ is_mock: true, connection_mode: 'mock' });
    expect(await screen.findByText(/This is a demo: everything in it is made up/)).toBeInTheDocument();
    expect(screen.getByRole('main')).toHaveFocus();
  });

  it('opens an email link in a dialog for someone who is signed in', async () => {
    signIn();
    mount('/auth/reset#token=reset-token');
    expect(await screen.findByRole('dialog', { name: 'Choose a new password' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: /account and tools$/ })).toBeInTheDocument();
  });

  describe('SSO callback', () => {
    it('says that it is signing in, instead of asking for a password, until the server answers', async () => {
      let answer;
      serve({ 'POST /api/v1/auth/oidc/callback': () => new Promise((resolve) => { answer = resolve; }) });
      mount('/auth/oidc/callback?code=the-code&state=state-slow');
      expect(screen.getByRole('heading', { name: 'Signing you in' })).toBeInTheDocument();
      expect(screen.queryByLabelText('Password')).toBeNull();
      await act(async () => answer(json({ detail: 'State expired' }, 400)));
      expect(signInScreen()).toBeInTheDocument();
    });

    it('signs in with the code and state, then leaves the callback URL', async () => {
      serve({
        'POST /api/v1/auth/oidc/callback': () => json({ access_token: 'sso-token', refresh_token: null, user: USER }),
      });
      mount('/auth/oidc/callback?code=the-code&state=state-ok');
      expect(await screen.findByText('Signed in via SSO as oncall@example.com')).toBeInTheDocument();
      expect(location()).toBe('/');
      const call = fetchImpl.mock.calls.find(([u]) => u === '/api/v1/auth/oidc/callback');
      expect(JSON.parse(call[1].body)).toEqual({ code: 'the-code', state: 'state-ok' });
      expect(localStorage.getItem('zelqora_token')).toBe('sso-token');
      expect(new Headers(call[1].headers).get('X-Zelqora-Session')).toBe('cookie');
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
