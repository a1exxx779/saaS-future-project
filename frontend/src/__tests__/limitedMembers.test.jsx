// Growth item 3, part A: an admin limits a member to chosen clusters, and the member is told so wherever something is left out.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));
vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import CommandPalette from '../components/CommandPalette';
import ClustersPage from '../pages/ClustersPage';
import CostsPage from '../pages/CostsPage';
import OverviewPage from '../pages/OverviewPage';
import PeoplePage from '../pages/PeoplePage';
import ReportsPage from '../pages/ReportsPage';
import SettingsPage from '../pages/SettingsPage';
import { clustersText } from '../utils/clusterAccess';
import { canConnectClusters, LIMITED } from '../utils/roles';

const CLUSTERS = ['prod-eu', 'staging'].map((name) => ({ cluster_id: `c-${name}`, name, overall_status: 'Healthy', total_nodes: 1, ready_nodes: 1, last_checked_at: '2027-01-02 09:55:00 UTC' }));
const ADMIN = { id: 'u-admin', email: 'admin@acme.test', full_name: 'Alice Admin', role: 'admin', is_active: true, all_clusters: true, cluster_ids: [] };
const OPS = { id: 'u-op', email: 'op@acme.test', full_name: 'Bob Ops', role: 'operator', is_active: true, all_clusters: true, cluster_ids: [] };
const LIMITED_OPS = { ...OPS, all_clusters: false, cluster_ids: ['c-prod-eu'] };
const me = (role, limited_to_clusters) => ({ id: 'u-me', email: 'me@acme.test', role, org_id: 'org-acme', limited_to_clusters });
const answer = (body, status = 200) => ({ ok: status < 400, status, json: async () => body, text: async () => '# Report' });
const serve = (replies) => apiFetch.mockImplementation(async (url, init) => {
  const reply = replies[`${init?.method || 'GET'} ${String(url).split('?')[0]}`];
  return reply ? answer(...[].concat(typeof reply === 'function' ? reply() : reply)) : answer({ detail: 'busy' }, 503);
});
const sent = (method, url) => apiFetch.mock.calls.filter(([u, init]) => u === url && init?.method === method).map(([, init]) => JSON.parse(init.body));

const MEMBER = '/api/v1/org/members/u-op';
const INVITES = '/api/v1/org/invites';
const people = async (members, replies = {}, invites = []) => {
  const store = { members };
  serve({ 'GET /api/v1/org/members': () => ({ members: store.members }), [`GET ${INVITES}`]: { invites }, ...replies });
  const toast = vi.fn();
  render(<PeoplePage user={ADMIN} clusters={CLUSTERS} triggerToast={toast} />);
  await screen.findByRole('cell', { name: /Alice Admin/ });
  return { store, toast };
};
const choose = () => screen.getByRole('button', { name: 'Choose the clusters Bob Ops sees' });
const form = () => screen.queryByRole('form', { name: 'Clusters Bob Ops sees' });
const box = (name) => within(form()).getByRole('checkbox', { name });
const ALL = 'All clusters, including ones added later';
const clustersOf = (name) => {
  const column = screen.getAllByRole('columnheader').findIndex((h) => h.textContent === 'Clusters');
  return within(screen.getByRole('cell', { name: new RegExp(name) }).closest('tr')).getAllByRole('cell')[column].textContent;
};

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, '', '/');
});

describe('an admin chooses the clusters a member sees', () => {
  it('shows what each member sees, and offers no choice for an admin', async () => {
    await people([ADMIN, LIMITED_OPS]);
    expect(clustersOf('Alice Admin')).toBe('All');
    expect(clustersOf('Bob Ops')).toBe('prod-eu Choose');
    expect(screen.queryByRole('button', { name: 'Choose the clusters Alice Admin sees' })).toBeNull();
  });

  it('saves the chosen clusters, shows them, and hands the focus back', async () => {
    const { store, toast } = await people([ADMIN, OPS], { [`PATCH ${MEMBER}`]: () => { store.members = [ADMIN, LIMITED_OPS]; return {}; } });
    fireEvent.click(choose());
    expect(box(ALL)).toHaveFocus();
    fireEvent.click(box(ALL));
    fireEvent.click(box('prod-eu'));
    fireEvent.click(within(form()).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(form()).toBeNull());
    expect(sent('PATCH', MEMBER)).toEqual([{ all_clusters: false, cluster_ids: ['c-prod-eu'] }]);
    expect(toast).toHaveBeenCalledWith('The clusters op@acme.test sees were changed.', 'success');
    expect(clustersOf('Bob Ops')).toBe('prod-eu Choose');
    expect(choose()).toHaveFocus();
  });

  it('asks for a cluster instead of sending none, which could mean everything or nothing', async () => {
    await people([ADMIN, OPS]);
    fireEvent.click(choose());
    fireEvent.click(box(ALL));
    fireEvent.click(within(form()).getByRole('button', { name: 'Save' }));
    expect(within(form()).getByRole('alert')).toHaveTextContent('Choose at least one cluster, or let them see all clusters.');
    expect(sent('PATCH', MEMBER)).toEqual([]);
  });

  it('lets them see all clusters again, without naming the former ones', async () => {
    await people([ADMIN, LIMITED_OPS], { [`PATCH ${MEMBER}`]: {} });
    fireEvent.click(choose());
    expect(box(ALL)).not.toBeChecked();
    expect(box('prod-eu')).toBeChecked();
    expect(box('staging')).not.toBeChecked();
    fireEvent.click(box(ALL));
    fireEvent.click(within(form()).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent('PATCH', MEMBER)).toEqual([{ all_clusters: true, cluster_ids: [] }]));
  });

  it('keeps the choice and says why when the server refuses it', async () => {
    const { toast } = await people([ADMIN, LIMITED_OPS], { [`PATCH ${MEMBER}`]: [{ detail: 'Unknown cluster(s): c-prod-eu.' }, 400] });
    fireEvent.click(choose());
    fireEvent.click(box('staging'));
    fireEvent.click(within(form()).getByRole('button', { name: 'Save' }));
    expect(await within(form()).findByText(/Unknown cluster\(s\): c-prod-eu\./)).toBeInTheDocument();
    expect(box('staging')).toBeChecked();
    expect(within(form()).getByRole('button', { name: 'Save' })).toBeEnabled();
    expect(toast).not.toHaveBeenCalled();
  });

  it('changes nothing on Cancel, and hands the focus back', async () => {
    await people([ADMIN, OPS]);
    fireEvent.click(choose());
    fireEvent.click(box(ALL));
    fireEvent.click(within(form()).getByRole('button', { name: 'Cancel' }));
    expect(form()).toBeNull();
    expect(choose()).toHaveFocus();
    expect(sent('PATCH', MEMBER)).toEqual([]);
  });

  it('names clusters that are gone as such, and reads an older server’s members as unlimited', () => {
    expect(clustersText({ all_clusters: false, cluster_ids: [] }, CLUSTERS)).toBe('None: the chosen ones were removed');
    expect(clustersText({ all_clusters: false, cluster_ids: ['c-staging', 'c-new'] }, CLUSTERS)).toBe('staging, c-new');
    expect(clustersText({}, CLUSTERS)).toBe('All');
  });
});

describe('an invite for chosen clusters', () => {
  const made = { [`POST ${INVITES}`]: { invite_id: 'i-1', invite_token: 'not-a-real-token', role: 'operator', emailed: false } };
  const invite = () => within(screen.getByRole('button', { name: 'Create invite' }).closest('form'));
  const create = () => fireEvent.click(invite().getByRole('button', { name: 'Create invite' }));

  it('gives all clusters unless the admin chooses', async () => {
    await people([ADMIN], made);
    create();
    await waitFor(() => expect(sent('POST', INVITES)).toMatchObject([{ role: 'operator', all_clusters: true, cluster_ids: [] }]));
  });

  it('gives the chosen ones, and starts the next invite with all again', async () => {
    await people([ADMIN], made);
    fireEvent.click(invite().getByRole('checkbox', { name: ALL }));
    create();
    expect(invite().getByRole('alert')).toHaveTextContent('Choose at least one cluster');
    expect(sent('POST', INVITES)).toEqual([]);
    fireEvent.click(invite().getByRole('checkbox', { name: 'staging' }));
    create();
    await waitFor(() => expect(sent('POST', INVITES)).toMatchObject([{ all_clusters: false, cluster_ids: ['c-staging'] }]));
    await waitFor(() => expect(invite().getByRole('checkbox', { name: ALL })).toBeChecked());
    expect(invite().queryByRole('alert')).toBeNull();
  });

  it('offers no choice for an admin, and sends none made before', async () => {
    await people([ADMIN], made);
    fireEvent.click(invite().getByRole('checkbox', { name: ALL }));
    fireEvent.change(invite().getByLabelText('Role'), { target: { value: 'admin' } });
    expect(invite().queryByRole('checkbox', { name: ALL })).toBeNull();
    create();
    await waitFor(() => expect(sent('POST', INVITES)).toMatchObject([{ role: 'admin', all_clusters: true, cluster_ids: [] }]));
  });

  it('lists which clusters an open invite gives', async () => {
    const open = { role: 'viewer', expires_at: '2999-01-01T00:00:00Z' };
    await people([ADMIN], {}, [
      { ...open, id: 'i-1', email: 'some@acme.test', all_clusters: false, cluster_ids: ['c-staging'] }, { ...open, id: 'i-2', email: 'every@acme.test', all_clusters: true, cluster_ids: [] },
    ]);
    const role = (email) => within(screen.getByText(email).closest('tr')).getAllByRole('cell')[1].textContent;
    expect(role('some@acme.test')).toBe('Viewerstaging');
    expect(role('every@acme.test')).toBe('Viewer');
  });
});

describe('what a limited member is told', () => {
  const page = { filteredClusters: [], loaded: true, loadError: '', onRetry: vi.fn(), searchQuery: '', setSearchQuery: vi.fn(), setSelectedCluster: vi.fn(), setShowAddModal: vi.fn() };

  it('can’t connect a cluster, whatever their role; an admin is never limited', () => {
    expect([me('operator', true), me('viewer', false), me('operator', false), me('operator'), me('admin', false), null].map(canConnectClusters)).toEqual([false, false, true, true, true, false]);
  });

  it.each([[true, 1, 0], [false, 0, 1]])('on Clusters (limited: %s)', (limited, notes, buttons) => {
    render(<ClustersPage {...page} user={me('operator', limited)} clusters={CLUSTERS} filteredClusters={CLUSTERS} />);
    expect(screen.queryAllByText(LIMITED)).toHaveLength(notes);
    expect(screen.queryAllByRole('button', { name: 'Connect a cluster' })).toHaveLength(buttons);
  });

  it('on Clusters without one: not that the organization has none', () => {
    render(<ClustersPage {...page} user={me('operator', true)} clusters={[]} />);
    expect(screen.getByText('None of them is connected now.')).toBeInTheDocument();
    expect(screen.queryByText(/No cluster is connected yet/)).toBeNull();
  });

  it('on the Overview without a cluster: whom to ask, instead of how to connect one', () => {
    render(<MemoryRouter><OverviewPage user={me('operator', true)} clusters={[]} loaded onConnectCluster={vi.fn()} onAddDemo={vi.fn()} onOpenDocs={vi.fn()} /></MemoryRouter>);
    expect(screen.getByRole('heading', { name: 'There is no cluster for you to see' })).toBeInTheDocument();
    expect(screen.getByText(/Ask an admin to give you another one\./)).toHaveTextContent(LIMITED);
    expect(screen.queryByRole('button', { name: /Connect|demo/ })).toBeNull();
  });

  it.each([[true, 0], [false, 1]])('in the command palette (limited: %s)', (limited, times) => {
    render(<CommandPalette open clusters={CLUSTERS} user={me('operator', limited)} onClose={vi.fn()} onOpenPage={vi.fn()} onOpenCluster={vi.fn()} actions={[]} />);
    expect(screen.queryAllByRole('option', { name: /Connect a cluster/ })).toHaveLength(times);
  });

  it.each([[true, 'Only the ones an admin chose for you'], [false, 'All of your organization']])('under Your account (limited: %s)', (limited, text) => {
    serve({});
    render(<MemoryRouter><SettingsPage user={me('viewer', limited)} /></MemoryRouter>);
    expect(screen.getByText('Clusters', { selector: 'dt' }).nextSibling).toHaveTextContent(text);
  });

  it.each([[true, 1], [false, 0]])('on Costs (limited: %s)', async (limited, times) => {
    serve({ 'GET /api/v1/cost-radar': { total_monthly_waste_usd: 0, total_leaks_found: 0, leaks: [], rate_catalog: {} } });
    render(<CostsPage clusters={CLUSTERS} setSelectedCluster={vi.fn()} user={me('viewer', limited)} />);
    await waitFor(() => expect(screen.queryAllByText(/The costs of others aren.t in this estimate/)).toHaveLength(times));
  });

  it.each([[false, 1], [true, 0], [undefined, 0]])('on Reports, as the report itself says (covers all: %s)', async (covers, times) => {
    serve({ 'GET /api/v1/reports/fleet-summary': { generated_at: '2027-01-02', window_days: 30, methodology: 'From stored incidents.', covers_all_clusters: covers, executive_summary: {}, clusters_breakdown: [] } });
    render(<ReportsPage clusters={CLUSTERS} setSelectedCluster={vi.fn()} triggerToast={vi.fn()} user={me('viewer', covers === false)} />);
    await screen.findByText('From stored incidents.');
    expect(screen.queryAllByText(/The report and its download cover no others/)).toHaveLength(times);
  });
});
