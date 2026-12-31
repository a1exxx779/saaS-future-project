// UX item 2: the link in an alert opens its incident or cluster, also after signing in through an identity provider.
import React, { useState } from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, renderHook, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({ soundFx: { playClick: vi.fn() } }));

import { ownPage, rememberPage, RETURN_TO_KEY, takeRememberedPage } from '../api/returnTo';
import { SAML_VERIFIER_KEY } from '../api/samlSignIn';
import IncidentDetail from '../components/IncidentDetail';
import { OIDC_CALLBACK_PATH, SAML_CALLBACK_PATH, useSession } from '../hooks/useSession';
import { useUrlRouter } from '../hooks/useUrlRouter';

const LINK = '/incidents?incident=inc-0a1b2c3d';
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

describe('the page kept while signing in elsewhere', () => {
  it('is the address the visit began with, and is used once', () => {
    window.history.replaceState(null, '', LINK);
    rememberPage();
    expect(takeRememberedPage()).toBe(LINK);
    expect(takeRememberedPage()).toBe('/');
  });

  it.each([
    [LINK, LINK], ['/clusters?cluster=c-1', '/clusters?cluster=c-1'], ['/', '/'], ['/?tab=alerts', '/?tab=alerts'],
    [null, '/'], ['', '/'], ['//evil.example/incidents', '/'], ['/\\evil.example', '/'], ['https://evil.example/incidents', '/'],
    ['javascript:alert(1)', '/'], ['/auth/reset', '/'], ['/nowhere', '/'], ['/incidents/../auth/invite', '/'],
  ])('%s leads to %s', (kept, page) => expect(ownPage(kept)).toBe(page));
});

describe('coming back from an identity provider', () => {
  const visit = (path) => {
    const toast = vi.fn();
    const hook = renderHook(() => ({ session: useSession(toast), location: useLocation() }), {
      wrapper: ({ children }) => <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>,
    });
    return { toast, address: () => hook.result.current.location.pathname + hook.result.current.location.search, session: () => hook.result.current.session };
  };
  const provider = (ok = true) => vi.stubGlobal('fetch', vi.fn((url) => Promise.resolve(
    /callback|exchange/.test(String(url)) && !ok ? json({ detail: 'Refused.' }, 401) : json(/callback|exchange/.test(String(url)) ? { access_token: 'sso', user: { email: 'dee@example.com' } } : { email: 'dee@example.com' }))));

  it('opens the incident the alert linked to (OIDC)', async () => {
    provider();
    sessionStorage.setItem(RETURN_TO_KEY, LINK);
    const visited = visit(`${OIDC_CALLBACK_PATH}?code=c&state=alert-link-1`);
    await waitFor(() => expect(visited.session().token).toBe('sso'));
    expect(visited.address()).toBe(LINK);
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBeNull();
  });

  it('opens it with SAML too', async () => {
    provider();
    sessionStorage.setItem(RETURN_TO_KEY, LINK);
    sessionStorage.setItem(SAML_VERIFIER_KEY, 'v');
    const visited = visit(`${SAML_CALLBACK_PATH}#code=alert-link-2`);
    await waitFor(() => expect(visited.session().token).toBe('sso'));
    expect(visited.address()).toBe(LINK);
  });

  it('keeps the incident in the address when the sign-in was refused, so the next try opens it', async () => {
    provider(false);
    sessionStorage.setItem(RETURN_TO_KEY, LINK);
    const visited = visit(`${OIDC_CALLBACK_PATH}?code=c&state=alert-link-3`);
    await waitFor(() => expect(visited.toast).toHaveBeenCalledWith('Single sign-on failed: Refused.', 'error'));
    expect(visited.session().token).toBeNull();
    expect(visited.address()).toBe(LINK);
  });

  it('opens the start page when nothing was kept', async () => {
    provider();
    const visited = visit(`${OIDC_CALLBACK_PATH}?code=c&state=alert-link-4`);
    await waitFor(() => expect(visited.session().token).toBe('sso'));
    expect(visited.address()).toBe('/');
  });
});

describe('a link to a cluster', () => {
  const onMissing = vi.fn();
  function Harness({ clusters, loaded }) {
    const [activeTab, setActiveTab] = useState('overview');
    const [selectedCluster, setSelectedCluster] = useState(null);
    const { pathname, search } = useLocation();
    useUrlRouter({ activeTab, setActiveTab, selectedCluster, setSelectedCluster, clusters, loaded, onClusterMissing: onMissing });
    return <p>{pathname + search} opens {selectedCluster?.cluster_id || 'nothing'}</p>;
  }
  const at = (path) => {
    const page = (props) => <MemoryRouter initialEntries={[path]}><Harness {...props} /></MemoryRouter>;
    const view = render(page({ clusters: [], loaded: false }));
    return (props) => view.rerender(page(props));
  };
  const shown = () => screen.getByText(/ opens /).textContent;
  beforeEach(() => onMissing.mockReset());

  it('opens it once the list is there', () => {
    const update = at('/clusters?cluster=c-1');
    expect(onMissing).not.toHaveBeenCalled(); // still loading: not known
    update({ clusters: [{ cluster_id: 'c-1' }], loaded: true });
    expect(shown()).toBe('/clusters?cluster=c-1 opens c-1');
    expect(onMissing).not.toHaveBeenCalled();
  });

  it('says once that it is gone, and drops it from the address', () => {
    const update = at('/clusters?cluster=c-9');
    update({ clusters: [{ cluster_id: 'c-1' }], loaded: true });
    update({ clusters: [{ cluster_id: 'c-1' }, { cluster_id: 'c-2' }], loaded: true });
    expect(onMissing).toHaveBeenCalledTimes(1);
    expect(shown()).toBe('/clusters opens nothing');
  });

  it('says so in an organization without clusters', () => {
    at('/clusters?cluster=c-9')({ clusters: [], loaded: true });
    expect(onMissing).toHaveBeenCalledTimes(1);
  });

  it('says nothing when the open cluster is removed later', () => {
    const update = at('/clusters?cluster=c-1');
    update({ clusters: [{ cluster_id: 'c-1' }], loaded: true });
    update({ clusters: [], loaded: true });
    expect(onMissing).not.toHaveBeenCalled();
  });
});

describe('a link to an incident that can’t be opened', () => {
  const open = () => render(
    <MemoryRouter>
      <IncidentDetail incidentId="inc-1" user={{ email: 'ana@example.com', role: 'viewer' }} refreshMs={60_000} clusters={[]} clusterOpener={() => undefined} />
    </MemoryRouter>);

  it('says that it isn’t in this organization, and for whom', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: "Incident 'inc-1' not found." }, 404)));
    open();
    expect(await screen.findByText(/isn’t in your organization/)).toHaveTextContent('You are signed in as ana@example.com.');
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    expect(screen.getByRole('link', { name: 'All incidents' })).toBeInTheDocument();
  });

  it('offers another try when the server failed', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(() => Promise.resolve(json({ detail: 'Broken' }, 500))));
    open();
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument();
    expect(screen.queryByText(/isn’t in your organization/)).toBeNull();
  });
});
