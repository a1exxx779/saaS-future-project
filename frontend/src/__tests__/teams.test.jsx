// Growth item 3, part B: teams give people a role and its clusters, and an admin sees whose access changes before it does.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));
vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import GroupRolesCard from '../components/GroupRolesCard';
import { useAnswer } from '../hooks/useAnswer';
import ClustersPage from '../pages/ClustersPage';
import PeoplePage from '../pages/PeoplePage';
import RunbooksPage from '../pages/RunbooksPage';
import SettingsPage from '../pages/SettingsPage';
import { clustersText } from '../utils/clusterAccess';
import { canConnectClusters, canOperate } from '../utils/roles';

const CLUSTERS = ['prod-eu', 'staging'].map((name) => ({
  cluster_id: `c-${name}`, name, overall_status: 'Warning', total_nodes: 1, ready_nodes: 1, last_checked_at: '2027-01-02 09:55:00 UTC', problematic_pods_count: 1,
  top_issue: { pod_name: `${name}-api-1`, namespace: 'shop', status: 'CrashLoopBackOff', restart_count: 7,
    fix_plan: { action: 'restart', automatic: true, problem: 'It keeps crashing.', fix: 'Restart the pods.', needs_approval: false } },
}));
const ADMIN = { id: 'u-admin', email: 'admin@acme.test', full_name: 'Alice Admin', role: 'admin', is_active: true, all_clusters: true, cluster_ids: [] };
const BOB = { id: 'u-bob', email: 'bob@acme.test', full_name: 'Bob Ops', role: 'viewer', is_active: true, all_clusters: true, cluster_ids: [] };
const TEAM = { id: 't-pay', name: 'Payments', role: 'operator', all_clusters: false, cluster_ids: ['c-prod-eu'], member_ids: ['u-bob'], updated_at: '2027-01-02T09:00:00Z' };
const ALL = { all_clusters: true, cluster_ids: [], operator_cluster_ids: null };
const PROD = { all_clusters: false, cluster_ids: ['c-prod-eu'], operator_cluster_ids: null };
const PLAN = { id: null, role: 'operator', changed: 1, released: 0, changes: [{ user_id: 'u-bob', email: 'bob@acme.test', from: 'viewer', to: 'operator', clusters_from: ALL, clusters_to: PROD }] };
const NOTHING = { id: null, role: 'viewer', changed: 0, released: 0, changes: [] };

const answer = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const serve = (replies) => apiFetch.mockImplementation(async (url, init) => {
  const reply = replies[`${init?.method || 'GET'} ${url}`];
  return reply ? answer(...[].concat(typeof reply === 'function' ? await reply(init?.body && JSON.parse(init.body)) : reply)) : answer({ detail: 'busy' }, 503);
});
const sent = (method, url) => apiFetch.mock.calls.filter(([u, init]) => u === url && init?.method === method).map(([, init]) => init.body && JSON.parse(init.body));

const TEAMS = '/api/v1/org/teams';
const people = async (replies = {}, teams = [TEAM]) => {
  const store = { teams, members: [ADMIN, BOB] };
  serve({ 'GET /api/v1/org/members': () => ({ members: store.members }), 'GET /api/v1/org/invites': { invites: [] }, [`GET ${TEAMS}`]: () => ({ teams: store.teams }), ...replies });
  const toast = vi.fn();
  render(<PeoplePage user={ADMIN} clusters={CLUSTERS} triggerToast={toast} />);
  await screen.findByRole('cell', { name: /Alice Admin/ });
  return { store, toast };
};
const press = (name, where = screen) => fireEvent.click(where.getByRole('button', { name }));
const form = (name) => within(screen.getByRole('form', { name }));
const AND_LATER = 'All clusters, including ones added later';

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, '', '/');
});

describe('the teams', () => {
  it('are listed with what they give and who is in them', async () => {
    const more = ['u-1', 'u-2', 'u-3'].map((id, i) => ({ ...BOB, id, full_name: `Cleo ${i}` }));
    const store = await people({ 'GET /api/v1/org/members': { members: [ADMIN, BOB, ...more] } }, [
      TEAM, { ...TEAM, id: 't-all', name: 'Everybody', role: 'viewer', all_clusters: true, cluster_ids: [], member_ids: ['u-3', 'u-2', 'u-1', 'u-bob'] },
      { ...TEAM, id: 't-none', name: 'Newcomers', member_ids: [], cluster_ids: [] },
    ]);
    expect(store).toBeTruthy();
    const row = (name) => within(screen.getByRole('cell', { name }).closest('tr')).getAllByRole('cell').slice(0, 4).map((c) => c.textContent);
    expect(row('Payments')).toEqual(['Payments', 'Operator', 'prod-eu', 'Bob Ops']);
    expect(row('Everybody')).toEqual(['Everybody', 'Viewer', 'All', 'Bob Ops, Cleo 0, Cleo 1, 1 more']);
    expect(row('Newcomers')).toEqual(['Newcomers', 'Operator', 'None', 'Nobody yet']);
  });

  it('say why there are none, and when they could not be loaded', async () => {
    await people({}, []);
    expect(await screen.findByText(/No teams yet. Without one, you choose each member’s role and clusters by hand/)).toBeInTheDocument();
    document.body.innerHTML = '';
    await people({ [`GET ${TEAMS}`]: [{ detail: 'The database is busy.' }, 503] });
    expect(await screen.findByText(/The database is busy/)).toBeInTheDocument();
    expect(screen.queryByText(/No teams yet/)).toBeNull();
  });

  it('are made only after saying whose access changes', async () => {
    const { store, toast } = await people({
      [`POST ${TEAMS}`]: ({ preview }) => { if (!preview) { store.teams = [TEAM]; store.members = [ADMIN, { ...BOB, role: 'operator', ...PROD, role_from_group: true, role_groups: ['Payments'], clusters_from_group: true }]; } return PLAN; },
    }, []);
    press('New team');
    const f = form('New team');
    expect(f.getByLabelText('Name of the team')).toHaveFocus();
    press('See what changes', f);
    expect(f.getByRole('alert')).toHaveTextContent('Give the team a name.');
    fireEvent.change(f.getByLabelText('Name of the team'), { target: { value: ' Payments ' } });
    fireEvent.change(f.getByLabelText('Role'), { target: { value: 'operator' } });
    fireEvent.click(f.getByRole('checkbox', { name: AND_LATER }));
    press('See what changes', f);
    expect(f.getByRole('alert')).toHaveTextContent('Choose at least one cluster');
    expect(sent('POST', TEAMS)).toEqual([]);
    fireEvent.click(f.getByRole('checkbox', { name: 'prod-eu' }));
    fireEvent.click(f.getByRole('checkbox', { name: 'Bob Ops' }));
    press('See what changes', f);
    expect(await f.findByText('This changes what 1 person may do:')).toBeInTheDocument();
    expect(f.getByText('bob@acme.test: Viewer to Operator. Clusters, before: All. After: prod-eu')).toBeInTheDocument();
    const body = { name: 'Payments', role: 'operator', all_clusters: false, cluster_ids: ['c-prod-eu'], member_ids: ['u-bob'] };
    expect(sent('POST', TEAMS)).toEqual([{ ...body, preview: true }]);
    await waitFor(() => expect(f.getByRole('button', { name: 'Create the team' })).toHaveFocus());

    press('Create the team', f);
    await waitFor(() => expect(screen.queryByRole('form', { name: 'New team' })).toBeNull());
    expect(sent('POST', TEAMS)[1]).toEqual({ ...body, preview: false });
    expect(toast).toHaveBeenCalledWith('Payments was created. It changed what 1 person may do.', 'success');
    expect(screen.getByRole('button', { name: 'New team' })).toHaveFocus();
    expect(screen.getByText('from Payments')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Choose the clusters Bob Ops sees' })).toBeNull(); // the team decides them
  });

  it('asks again when the choice changed after the answer', async () => {
    await people({ [`PUT ${TEAMS}/t-pay`]: PLAN });
    press('Change Payments');
    const f = form('Change Payments');
    expect(f.getByLabelText('Name of the team').value).toBe('Payments');
    expect(f.getByRole('checkbox', { name: 'Bob Ops' })).toBeChecked();
    press('See what changes', f);
    await f.findByRole('button', { name: 'Save the team' });
    fireEvent.click(f.getByRole('checkbox', { name: 'Alice Admin (you)' }));
    expect(f.queryByRole('button', { name: 'Save the team' })).toBeNull();
    expect(f.queryByText(/This changes what/)).toBeNull();
    press('See what changes', f);
    await f.findByRole('button', { name: 'Save the team' });
    expect(sent('PUT', `${TEAMS}/t-pay`).map((b) => [b.member_ids, b.preview])).toEqual([[['u-bob'], true], [['u-bob', 'u-admin'], true]]);
  });

  it('never sends clusters chosen before the role became admin', async () => {
    await people({ [`PUT ${TEAMS}/t-pay`]: NOTHING });
    press('Change Payments');
    const f = form('Change Payments');
    fireEvent.change(f.getByLabelText('Role'), { target: { value: 'admin' } });
    expect(f.queryByRole('checkbox', { name: AND_LATER })).toBeNull();
    press('See what changes', f);
    expect(await f.findByText('Nobody’s access changes.')).toBeInTheDocument();
    expect(sent('PUT', `${TEAMS}/t-pay`)[0]).toMatchObject({ role: 'admin', all_clusters: true, cluster_ids: [] });
  });

  it('warns somebody who would shut themselves out, and says why the server refused', async () => {
    const own = { ...PLAN, changes: [{ ...PLAN.changes[0], user_id: 'u-admin', email: 'admin@acme.test', from: 'admin', to: 'viewer' }] };
    const { toast } = await people({ [`PUT ${TEAMS}/t-pay`]: ({ preview }) => (preview ? own : [{ detail: 'This would leave the organization without an active admin.' }, 400]) });
    press('Change Payments');
    const f = form('Change Payments');
    press('See what changes', f);
    expect(await f.findByText(/admin@acme.test \(you\): Admin to Viewer/)).toBeInTheDocument();
    expect(f.getByText(/You would no longer be an admin/)).toBeInTheDocument();
    press('Save the team', f);
    expect(await f.findByRole('alert')).toHaveTextContent('without an active admin');
    expect(f.getByRole('button', { name: 'See what changes' })).toHaveFocus();
    expect(toast).not.toHaveBeenCalled();
  });

  it('are deleted after saying who loses what, and hand the keyboard on', async () => {
    const url = `${TEAMS}/t-pay`;
    const { store, toast } = await people({ [`DELETE ${url}?preview=true`]: PLAN, [`DELETE ${url}?preview=false`]: () => { store.teams = []; return PLAN; } });
    press('Delete Payments');
    const f = form('Delete Payments');
    expect(f.getByText(/Its members lose what it gives them. Their accounts stay./)).toBeInTheDocument();
    expect(await f.findByText('This changes what 1 person may do:')).toBeInTheDocument();
    expect(sent('DELETE', `${url}?preview=false`)).toEqual([]);
    press('Delete the team', f);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Payments was deleted. It changed what 1 person may do.', 'success'));
    await waitFor(() => expect(screen.queryByRole('cell', { name: 'Payments' })).toBeNull());
    expect(screen.getByRole('button', { name: 'New team' })).toHaveFocus();
  });

  it('change nothing on Cancel', async () => {
    await people({ [`DELETE ${TEAMS}/t-pay?preview=true`]: PLAN });
    press('Delete Payments');
    await form('Delete Payments').findByText(/This changes what/);
    press('Cancel', form('Delete Payments'));
    expect(screen.queryByRole('form', { name: 'Delete Payments' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Delete Payments' })).toHaveFocus();
    expect(sent('DELETE', `${TEAMS}/t-pay?preview=false`)).toEqual([]);
  });
});

describe('a group of the identity provider', () => {
  const GROUP = { id: 'g-1', name: 'Platform', members: 2, role: 'operator', all_clusters: true, cluster_ids: [], updated_at: '2027-01-02T09:00:00Z' };
  const Card = ({ toast }) => <GroupRolesCard userId="u-admin" groups={useAnswer('/api/v1/org/groups')} clusters={CLUSTERS} triggerToast={toast} />;

  it('gets clusters for its role, and none without one', async () => {
    let groups = [GROUP, { ...GROUP, id: 'g-2', name: 'Guests', role: null }, { ...GROUP, id: 'g-3', name: 'Leads', role: 'admin' }];
    const url = '/api/v1/org/groups/g-1/role';
    serve({
      'GET /api/v1/org/groups': () => ({ default_role: 'viewer', groups }),
      [`PUT ${url}`]: ({ preview }) => { if (!preview) groups = [{ ...GROUP, ...PROD }]; return { ...NOTHING, role: 'operator' }; },
    });
    const toast = vi.fn();
    render(<Card toast={toast} />);
    const choose = await screen.findByRole('button', { name: 'Choose the clusters of the group Platform' });
    expect(screen.getAllByRole('button', { name: /Choose the clusters/ })).toHaveLength(1);
    expect(screen.getByText('None without a role')).toBeInTheDocument();
    fireEvent.click(choose);
    const f = form('Clusters of the group Platform');
    fireEvent.click(f.getByRole('checkbox', { name: AND_LATER }));
    fireEvent.click(f.getByRole('checkbox', { name: 'prod-eu' }));
    press('See what changes', f);
    expect(await f.findByText('Nobody’s access changes now. Whoever joins the group gets these clusters.')).toBeInTheDocument();
    press('Save the clusters', f);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The clusters of Platform were changed.', 'success'));
    const body = { role: 'operator', all_clusters: false, cluster_ids: ['c-prod-eu'] };
    expect(sent('PUT', url)).toEqual([{ ...body, preview: true }, { ...body, preview: false }]);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Choose the clusters of the group Platform' })).toHaveFocus());
    expect(screen.getByText('prod-eu')).toBeInTheDocument();
  });
});

describe('an operator of some clusters who only looks at the others', () => {
  const ME = { id: 'u-bob', email: 'bob@acme.test', role: 'operator', org_id: 'org-acme', limited_to_clusters: false, operator_clusters: ['c-prod-eu'] };

  it('may change those only, and connect none', () => {
    expect([canOperate(ME, 'c-prod-eu'), canOperate(ME, 'c-staging'), canConnectClusters(ME)]).toEqual([true, false, false]);
    expect([null, undefined].map((operator_clusters) => canOperate({ ...ME, operator_clusters }, 'c-staging'))).toEqual([true, true]);
    expect([canOperate({ ...ME, role: 'viewer' }, 'c-prod-eu'), canOperate({ ...ME, operator_clusters: [] }, 'c-prod-eu'), canOperate(null, 'c')]).toEqual([false, false, false]);
    expect(clustersText({ ...ALL, operator_cluster_ids: ['c-prod-eu'] }, CLUSTERS)).toBe('All. Operator of: prod-eu');
    expect(clustersText({ ...PROD, operator_cluster_ids: [] }, CLUSTERS)).toBe('prod-eu. Operator of: none');
  });

  it.each([['some', ME, 1], ['all', { ...ME, operator_clusters: null }, 2]])('gets a fix on Clusters only where they may run it (%s)', (_, user, fixes) => {
    render(<MemoryRouter><ClustersPage
      user={user} clusters={CLUSTERS} filteredClusters={CLUSTERS} loaded loadError="" onRetry={vi.fn()} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()} setShowAddModal={vi.fn()}
    /></MemoryRouter>);
    press('Show all details');
    expect(screen.getAllByRole('button', { name: /^Open / })).toHaveLength(2);
    expect(screen.queryAllByText(/^Fix for shop\//)).toHaveLength(fixes);
  });

  it('runs a runbook only there', async () => {
    serve({ 'GET /api/v1/runbooks': { runbooks: [{ id: 'r-1', name: 'Restart it', version: 1, step_texts: ['Restart'], triggers: [] }] } });
    render(<MemoryRouter><RunbooksPage clusters={CLUSTERS} user={ME} triggerToast={vi.fn()} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Run Restart it' }));
    expect(within(form('Run Restart it').getByLabelText(/Cluster/)).getAllByRole('option').map((o) => o.textContent)).toEqual(['prod-eu']);
  });

  it('reads it under Your account', async () => {
    serve({});
    await act(async () => render(<MemoryRouter><SettingsPage user={ME} /></MemoryRouter>));
    expect(screen.getByText('Role', { selector: 'dt' }).nextSibling).toHaveTextContent('Operator, for 1 of the clusters you see. You only look at the others');
  });
});
