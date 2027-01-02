import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '../api/client';
import ApprovalsPage from '../pages/ApprovalsPage';
import CostsPage from '../pages/CostsPage';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

vi.mock('../api/client', () => ({ apiFetch: vi.fn(), API_BASE: '' }));

const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const COSTS = '/api/v1/cost-radar';
const PROPOSE = '/api/v1/cost-radar/lower-request';
const BIG = {
  id: 'c1/shop/Deployment/api/app', cluster_id: 'c1', cluster_name: 'prod', namespace: 'shop', kind: 'Deployment', name: 'api', container: 'app', copies: 3,
  measured_seconds: 30 * 3600, asked: { cpu: 2, memory: 4096 }, used: { cpu: 0.31, memory: 700 }, lower_to: { cpu: 0.47, memory: 1056 },
  monthly_saving_usd: 176.31, cannot: null, fix: null,
};
const SMALL = { ...BIG, id: 'c1/shop/StatefulSet/db/pg', kind: 'StatefulSet', name: 'db', container: 'pg', copies: 1, asked: { memory: 1024 }, used: { memory: 90 }, lower_to: { memory: 144 }, monthly_saving_usd: 3.01 };
const fix = (status, more = {}) => ({
  action_id: 'act-1', action_type: 'lower_requests', status, for_costs: true, open: ['PENDING_APPROVAL', 'PENDING', 'DISPATCHED', 'PULL_REQUEST'].includes(status), rolled_back: false,
  details: null, completed_at: null, newer_than_report: false, ...more,
});
const report = (more = {}) => ({
  total_monthly_waste_usd: 200, total_leaks_found: 0, measured_namespaces: 1, unmeasured_namespaces: [], leaks: [], apps: [BIG, SMALL], apps_notes: [], apps_checked: 1, ...more,
});

let answers;
const show = (role = 'operator') => render(<MemoryRouter><CostsPage clusters={[]} user={{ role }} setSelectedCluster={() => {}} /></MemoryRouter>);
const table = () => screen.findByRole('region', { name: 'Apps that ask for too much' });
const rowOf = async (name) => within(await table()).getByText(name, { exact: false, selector: 'td > div' }).closest('tr');
const button = (name) => screen.queryByRole('button', { name: `Propose a lower request for ${name}` });

beforeEach(() => {
  answers = { [COSTS]: () => json(report()), [PROPOSE]: () => json({ action_id: 'act-1', status: 'PENDING_APPROVAL' }) };
  apiFetch.mockImplementation(async (url) => answers[url]());
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('Costs: apps that ask for too much', () => {
  it('names the app, what it used, for how long that was measured, what is enough and the saving', async () => {
    show();
    const row = await rowOf('shop/api');
    expect(row.textContent).toContain('Container app, 3 copies');
    expect(row.textContent).toContain('0.31 of 2 cores');
    expect(row.textContent).toContain('700 MiB of 4 GiB');
    expect(row.textContent).toContain('Measured for 1 d 6 h');
    expect(row.textContent).toContain('0.47 cores and 1 GiB');
    expect(row.textContent.replace(/\u00a0/g, ' ')).toContain('$176.31 a month');
    const memoryOnly = await rowOf('shop/db');
    expect(memoryOnly.textContent).toContain('1 copy');
    expect(memoryOnly.textContent).not.toContain('core');
    expect(within(await table()).getByRole('columnheader', { name: 'Saving, estimated' })).toBeTruthy();
  });

  it('says what the button does before it is pressed', async () => {
    show();
    await table();
    const says = document.getElementById(button('shop/api, container app').getAttribute('aria-describedby')).textContent;
    for (const part of ['only puts the change on the Approvals page', 'pods are replaced', 'undone if they don’t get ready', 'once a week', 'fewer or smaller nodes']) expect(says).toContain(part);
  });

  it('proposes only by name, then leads to Approvals, where the keyboard continues', async () => {
    show();
    await table();
    answers[COSTS] = () => json(report({ apps: [{ ...BIG, fix: fix('PENDING_APPROVAL') }, SMALL] }));
    fireEvent.click(button('shop/api, container app'));
    const link = await screen.findByRole('link', { name: 'Open Approvals' });
    const [, options] = apiFetch.mock.calls.find(([url]) => url === PROPOSE);
    expect(options.method).toBe('POST');
    expect(JSON.parse(options.body)).toEqual({ cluster_id: 'c1', namespace: 'shop', kind: 'Deployment', name: 'api', container: 'app' });
    expect(link.getAttribute('href')).toBe('/approvals');
    expect(document.activeElement).toBe(link);
    expect(screen.getByText('Waiting for approval')).toBeTruthy();
    expect(screen.getByText('Proposed for shop/api. It waits for approval.').getAttribute('role')).toBe('status');
    expect(button('shop/api, container app')).toBeNull();
    await waitFor(() => expect(button('shop/db, container pg').disabled).toBe(false));
  });

  it.each([
    [() => json({ detail: 'This app has an open incident. Solve that first.' }, 409), 'Couldn’t propose it. This app has an open incident. Solve that first.'],
    [() => json({ detail: [{ msg: 'x' }] }, 422), 'Couldn’t propose it. The server answered 422.'],
    [() => { throw new Error('offline'); }, 'Couldn’t propose it. The server can’t be reached.'],
  ])('says in the row why it couldn’t', async (answer, words) => {
    answers[PROPOSE] = answer;
    show();
    await table();
    fireEvent.click(button('shop/api, container app'));
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(words);
    expect((await rowOf('shop/api')).contains(alert)).toBe(true);
    expect(button('shop/api, container app').disabled).toBe(false);
  });

  it('takes one proposal at a time', async () => {
    answers[PROPOSE] = () => new Promise(() => {});
    show();
    await table();
    fireEvent.click(button('shop/api, container app'));
    expect(await screen.findByText('Proposing…')).toBeTruthy();
    expect(button('shop/db, container pg').disabled).toBe(true);
  });

  it('shows a viewer everything but the button', async () => {
    show('viewer');
    const row = await rowOf('shop/api');
    expect(row.textContent).toContain('0.47 cores');
    expect(button('shop/api, container app')).toBeNull();
    expect(screen.getByText(/An operator can propose the lower request here/)).toBeTruthy();
  });

  it.each([
    ['PENDING', {}, ['Waiting for the agent'], false],
    ['PULL_REQUEST', {}, ['Waiting in Git'], false],
    ['COMPLETED', { newer_than_report: true }, ['Lowered, app is ready', 'next report shows it'], false],
    ['COMPLETED', {}, ['Lowered, app is ready', 'It still asks for too much.'], true],
    ['FAILED', { rolled_back: true, details: '[Before -> After: lower_requests -> RolledBack] The fix was rolled back because the new pods didn\'t become ready.' },
      ['Not lowered', 'The fix was rolled back because the new pods didn\'t become ready.'], true],
    ['REGRESSED', { details: 'The app asks for less, and has a problem since: pod api-1 shows OOMKilled 3 min after the fix.' }, ['has a problem since', 'OOMKilled'], true],
    ['REJECTED', {}, ['Rejected'], true],
    ['EXPIRED', { details: 'Not run: the app has a problem now' }, ['Expired, not lowered', 'the app has a problem now'], true],
    ['PENDING_APPROVAL', { for_costs: false, action_type: 'restart' }, ['Another fix is open: Restart', 'Waiting for approval'], false],
  ])('a fix that is %s is said, and whether another can be proposed', async (status, more, words, again) => {
    answers[COSTS] = () => json(report({ apps: [{ ...BIG, fix: fix(status, more) }] }));
    show();
    const row = await rowOf('shop/api');
    for (const word of words) expect(row.textContent).toContain(word);
    expect(row.textContent).not.toContain('[Before');
    expect(Boolean(button('shop/api, container app'))).toBe(again);
  });

  it('says why the agent can’t change an app instead of offering it', async () => {
    answers[COSTS] = () => json(report({ apps: [{ ...BIG, cannot: 'The agent in this cluster is installed read-only.' }] }));
    show();
    expect((await rowOf('shop/api')).textContent).toContain('installed read-only');
    expect(button('shop/api, container app')).toBeNull();
  });

  it('never calls a cluster that wasn’t checked fine', async () => {
    answers[COSTS] = () => json(report({ apps: [], apps_checked: 0, apps_notes: [{ cluster_id: 'c1', cluster_name: 'prod', texts: ['Its agent is 1.28.0.', 'Second.'] }] }));
    show();
    const region = await table();
    expect(region.textContent).toContain('No cluster could be checked yet.');
    expect(within(region).getByRole('list', { name: 'What isn’t known' }).textContent).toBe('prod: Its agent is 1.28.0. Second.');
    expect(region.textContent).not.toContain('No app asks');
  });

  it('says that nothing was found only when something was checked', async () => {
    answers[COSTS] = () => json(report({ apps: [] }));
    show();
    expect((await table()).textContent).toContain('No app asks for more than twice what it uses.');
  });

  it.each([
    ['an older server', { apps: undefined, apps_notes: undefined, apps_checked: undefined }],
    ['only demo data', { apps: [], apps_checked: 0 }],
  ])('is not there with %s', async (_, more) => {
    answers[COSTS] = () => json(report(more));
    show();
    await screen.findByText('Estimated idle cost');
    expect(screen.queryByRole('region', { name: 'Apps that ask for too much' })).toBeNull();
  });

  it('loads again when a fix changed on the server', async () => {
    show();
    await table();
    answers[COSTS] = () => json(report({ apps: [SMALL] }));
    fireEvent(window, new window.CustomEvent(REMEDIATION_UPDATE_EVENT));
    await waitFor(() => expect(screen.queryByText('shop/api')).toBeNull());
  });
});

describe('Approvals', () => {
  it('has words of its own for a fix that solved no error', async () => {
    const done = { action_id: 'a', cluster_id: 'c1', cluster_name: 'prod', action_type: 'lower_requests', pod_name: 'api-1', namespace: 'shop', status: 'COMPLETED', completed_at: '2027-01-02T10:00:00Z' };
    apiFetch.mockImplementation(async () => json({ approvals: [{ ...done, for_costs: true }, { ...done, action_id: 'b' }] }));
    render(<MemoryRouter><ApprovalsPage /></MemoryRouter>);
    expect(await screen.findByText('Lowered, app is ready')).toBeTruthy();
    expect(screen.getByText('Fixed and verified')).toBeTruthy();
  });
});
