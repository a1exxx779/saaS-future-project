// v5 item 3: the Incidents page. Current and past incidents, filtered on the server; a row opens the incident.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import IncidentsPage from '../pages/IncidentsPage';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { completeTimeline, describeEvent, formatDuration, incidentDuration, splitMessage } from '../utils/incidents';

const OPERATOR = { id: 'u1', email: 'ana@example.com', role: 'operator', org_id: 'o1' };
const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const incident = (over = {}) => ({
  id: 'inc-1', cluster_id: 'c-1', cluster_name: 'prod-eu', issue_type: 'CrashLoopBackOff', namespace: 'shop', pod_name: 'cart-0',
  severity: 'CRITICAL', message: 'Back-off restarting [AI Root Cause: The database password is wrong]', status: 'ACTIVE',
  assigned_to: 'unassigned', created_at: ago(125), resolved_at: null, ...over,
});
const summary = (over = {}) => ({
  open: 1, resolved: 0, namespaces: ['default', 'shop'], clusters: [{ id: 'c-1', name: 'prod-eu' }], owners: ['bo@example.com'], ...over,
});
const detail = (over = {}) => ({ ...incident(), timeline: [], changes_before: [], fixes: [], pod_report: null, postmortem_markdown: '# Postmortem', ...over });
const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });

let server;
const requests = () => apiFetch.mock.calls.map(([url, init]) => `${init?.method || 'GET'} ${url.replace('/api/v1/incidents', '')}`);
const lastList = () => new URLSearchParams(requests().filter((r) => r.startsWith('GET ?')).pop().slice(5));

function Url() {
  const { pathname, search } = useLocation();
  return <output data-testid="url">{pathname + search}</output>;
}
let props;
function mount(over = {}, entry = '/incidents') {
  props = {
    user: OPERATOR, clusters: [{ cluster_id: 'c-1', name: 'prod-eu' }], searchQuery: '', setSearchQuery: vi.fn(),
    setSelectedCluster: vi.fn(), triggerToast: vi.fn(), ...over,
  };
  const tree = (p) => <MemoryRouter initialEntries={[entry]}><IncidentsPage {...p} /><Url /></MemoryRouter>;
  const view = render(tree(props));
  return { ...view, update: (more) => view.rerender(tree({ ...props, ...more })) };
}
const row = async (name) => (await screen.findByRole('link', { name })).closest('tr');

beforeEach(() => {
  server = {
    list: () => answer([incident()]),
    summary: () => answer(summary()),
    detail: () => answer(detail()),
    assign: () => answer({ status: 'ACTIVE' }),
  };
  apiFetch.mockReset();
  apiFetch.mockImplementation(async (url, init) => {
    if (!url.startsWith('/api/v1/incidents')) return answer({}); // the copilot asks which AI answers
    const path = url.replace('/api/v1/incidents', '');
    if (init?.method === 'PATCH') return server.assign(path, init);
    if (path.startsWith('/summary')) return server.summary(path);
    return path.startsWith('/') ? server.detail(path) : server.list(path);
  });
});
afterEach(() => vi.useRealTimers());

describe('the list', () => {
  it('starts with the open incidents and says how serious, what, where and since when', async () => {
    mount();
    const cells = within(await row('Keeps crashing'));
    for (const text of ['CrashLoopBackOff', 'cart-0', 'prod-eu', 'shop', 'Critical', 'Open for 2 h 5 min']) {
      expect(cells.getByText(text)).toBeInTheDocument();
    }
    expect(cells.queryByRole('button')).toBeNull(); // the row opens the incident, where somebody claims it
    expect(Object.fromEntries(lastList())).toEqual({ status: 'ACTIVE', limit: '50', offset: '0', fixes: 'true', critical_first: 'true' });
    expect(screen.getByText('Critical first, then the newest.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open1' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('asks the server for what is chosen, and starts again at the first page', async () => {
    server.summary = () => answer(summary({ open: 120, resolved: 7 }));
    mount();
    await row('Keeps crashing');
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(lastList().get('offset')).toBe('50'));

    for (const [label, value] of [['Open during', '24'], ['Cluster', 'c-1'], ['Namespace', 'shop'], ['Severity', 'CRITICAL'], ['Owner', 'me']]) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }
    fireEvent.click(screen.getByRole('button', { name: 'Resolved7' }));
    await waitFor(() => expect(Object.fromEntries(lastList())).toEqual({
      since_hours: '24', cluster_id: 'c-1', namespace: 'shop', severity: 'CRITICAL', owner: 'me', status: 'RESOLVED', limit: '50', offset: '0', fixes: 'true',
    }));

    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    await waitFor(() => expect(Object.fromEntries(lastList())).toEqual({ status: 'RESOLVED', limit: '50', offset: '0', fixes: 'true' }));
    expect(screen.getByText('The newest first.')).toBeInTheDocument();
    expect(props.setSearchQuery).toHaveBeenCalledWith('');
  });

  it('pages through a long list', async () => {
    server.summary = () => answer(summary({ open: 51 }));
    server.list = (path) => answer(path.includes('offset=50')
      ? [incident({ id: 'inc-51', issue_type: 'OOMKilled' })]
      : Array.from({ length: 50 }, (_, i) => incident({ id: `inc-${i}`, issue_type: `Error ${i}` })));
    mount();
    expect(await screen.findByText('1 to 50 of 51')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('51 to 51 of 51')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  });

  it('goes back a page when the last one emptied meanwhile', async () => {
    let total = 51;
    server.summary = () => answer(summary({ open: total }));
    server.list = (path) => answer(path.includes('offset=50') && total === 50 ? [] : [incident()]);
    mount();
    fireEvent.click(await screen.findByRole('button', { name: 'Next' }));
    await waitFor(() => expect(lastList().get('offset')).toBe('50'));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled());
    total = 50;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() => expect(lastList().get('offset')).toBe('0'));
    await row('Keeps crashing');
  });

  it('searches for what the header search says, once the typing pauses', async () => {
    const view = mount();
    await row('Keeps crashing');
    const before = requests().length;
    view.update({ searchQuery: 'ca' });
    view.update({ searchQuery: 'cart & co' });
    expect(await screen.findByText('Matching “cart & co”.')).toBeInTheDocument();
    await waitFor(() => expect(lastList().get('q')).toBe('cart & co'));
    expect(requests().length).toBe(before + 2); // one list and one summary
  });

  it('finds an error by the words the list shows for it', async () => {
    mount({ searchQuery: "ran out of MEMORY" });
    await waitFor(() => expect(lastList().getAll('q_types')).toEqual(['OOMKilled']));
    expect(lastList().get('q')).toBe('ran out of MEMORY');
    expect(requests().filter((r) => r.startsWith('GET /summary')).pop()).toContain('q_types=OOMKilled'); // the counts agree with the rows
  });

  it('says that a resolved one is over, how serious it was and until when', async () => {
    server.list = () => answer([incident({ issue_type: 'SomethingNew', severity: 'WARNING', status: 'RESOLVED', resolved_at: ago(4.5) })]);
    mount({}, '/incidents?status=resolved');
    const cells = within(await row('SomethingNew')); // an error without words of its own keeps its name, once
    for (const text of ['Resolved', 'Was a warning', 'Lasted 2 h', /^Until /, 'No fix was run']) expect(cells.getByText(text)).toBeInTheDocument();
    expect(cells.getAllByText('SomethingNew')).toHaveLength(1);
    expect(cells.queryByText(/Open for/)).toBeNull();
  });

  it('shows the fix, and one that failed also when another is suggested', async () => {
    server.list = () => answer([incident({
      latest_fix: { action_type: 'restart', runbook_name: null, status: 'FAILED' },
      planned_fix: { action_type: 'scale_memory', measuring: false, out_of_date: true },
    })]);
    mount();
    const cells = within(await row('Keeps crashing'));
    for (const text of ['Raise the memory limit', 'Suggested, from an old report', 'Before: Restart, fix failed']) expect(cells.getByText(text)).toBeInTheDocument();
  });

  it.each([['ana@example.com', 'Yours'], ['bo@example.com', 'With bo@example.com']])('says who has it: %s', async (assigned_to, text) => {
    server.list = () => answer([incident({ assigned_to }), incident({ id: 'inc-2', issue_type: 'OOMKilled' })]);
    mount();
    expect(within(await row('Keeps crashing')).getByText(text)).toBeInTheDocument();
    expect(within(await row('Ran out of memory')).queryByText(/Yours|With |Unassigned/)).toBeNull();
  });

  it.each([
    [{ open: 0, resolved: 4 }, 'No open incidents. Earlier ones are under Resolved.'],
    [{ open: 0, resolved: 0 }, 'No incidents. One opens when a connected cluster reports a problem.'],
  ])('says why it is empty: %o', async (counts, text) => {
    server.list = () => answer([]);
    server.summary = () => answer(summary(counts));
    mount();
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it('never shows a failure as "no incidents", and keeps the last list', async () => {
    server.list = () => answer({ detail: 'Database is busy' }, 503);
    mount();
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load the incidents: Database is busy");
    expect(screen.queryByText(/No incidents|No open incidents/)).toBeNull();

    server.list = () => answer([incident()]);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await row('Keeps crashing');
    expect(screen.queryByRole('alert')).toBeNull();

    apiFetch.mockRejectedValue(new TypeError('network'));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("the server can't be reached. The list below may be out of date.");
    await row('Keeps crashing');
  });

  it('shows the latest request’s answer when an earlier one arrives after it', async () => {
    let release;
    server.list = (path) => (path.includes('status=ACTIVE')
      ? new Promise((resolve) => { release = () => resolve(answer([incident({ issue_type: 'Late' })])); })
      // Half a minute over two hours: the two times are read one after the other, perhaps a millisecond apart.
      : answer([incident({ issue_type: 'Wanted', status: 'RESOLVED', resolved_at: ago(4.5) })]));
    mount();
    fireEvent.click(screen.getByRole('button', { name: /^Resolved/ }));
    await row('Wanted');
    await act(async () => release());
    expect(screen.queryByText('Late')).toBeNull();
    expect(within(await row('Wanted')).getAllByText('Lasted 2 h')).not.toHaveLength(0);
  });

  it('refreshes by itself and when a fix reports', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mount();
    await row('Keeps crashing');
    const lists = () => requests().filter((r) => r.startsWith('GET ?')).length;
    expect(lists()).toBe(1);
    await act(async () => { vi.advanceTimersByTime(30_000); });
    expect(lists()).toBe(2);
    await act(async () => { window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT)); });
    expect(lists()).toBe(3);
  });

  it('asks nothing of the server when nobody is signed in', () => {
    mount({ user: null });
    expect(screen.getByText(/Sign in to see/)).toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
  });
});

describe('the owner', () => {
  it.each([
    ['unassigned', 'Claim', 'ana@example.com', 'Unassigned'],
    ['bo@example.com', 'Take over', 'ana@example.com', 'bo@example.com'],
    ['ana@example.com', 'Release', 'unassigned', 'You'],
  ])('of an incident held by %s can be changed with "%s"', async (assigned_to, button, sent, shown) => {
    server.detail = () => answer(detail({ assigned_to }));
    mount({}, '/incidents?incident=inc-1');
    expect(within(await screen.findByRole('article')).getByText(shown)).toBeInTheDocument();
    server.detail = () => answer(detail({ assigned_to: sent }));
    fireEvent.click(screen.getByRole('button', { name: `${button} the incident on cart-0` }));
    await waitFor(() => expect(requests()).toContain('PATCH /inc-1/assign'));
    const [, init] = apiFetch.mock.calls.find(([, i]) => i?.method === 'PATCH');
    expect(JSON.parse(init.body)).toEqual({ assigned_to: sent });
    expect(await screen.findByRole('button', { name: `${sent === 'unassigned' ? 'Claim' : 'Release'} the incident on cart-0` })).toBeInTheDocument();
  });

  it('cannot be changed by a viewer', async () => {
    mount({ user: { ...OPERATOR, role: 'viewer' } }, '/incidents?incident=inc-1');
    await screen.findByRole('article');
    expect(screen.queryByRole('button', { name: /the incident on/ })).toBeNull();
  });

  it('is reported when the change is refused', async () => {
    server.assign = () => answer({ detail: 'Not allowed' }, 403);
    mount({}, '/incidents?incident=inc-1');
    fireEvent.click(await screen.findByRole('button', { name: 'Claim the incident on cart-0' }));
    await waitFor(() => expect(props.triggerToast).toHaveBeenCalledWith("Couldn't change the owner: Not allowed", 'error'));
  });
});

describe('one incident', () => {
  const timeline = [
    { id: 'e1', event_type: 'CHANGE_TRACKED', details: 'image cart:1 -> cart:2', ts: ago(130) },
    { id: 'e2', event_type: 'DETECTED', details: 'status=CrashLoopBackOff, restarts=4', ts: ago(125) },
    { id: 'e3', event_type: 'ASSIGNED', details: 'assigned_to=bo@example.com (by bo@example.com)', ts: ago(120) },
    { id: 'e4', event_type: 'PENDING_APPROVAL', details: 'restart', ts: ago(119) },
  ];
  const withTimeline = (events, over = {}) => { server.detail = () => answer(detail({ timeline: events, ...over })); };

  it('opens from its row, and the list comes back as it was', async () => {
    withTimeline(timeline);
    mount();
    fireEvent.change(await screen.findByLabelText('Namespace'), { target: { value: 'shop' } });
    fireEvent.click(within(await row('Keeps crashing')).getByRole('link'));
    expect(await screen.findByRole('article', { name: 'Keeps crashing' })).toBeInTheDocument();
    expect(screen.getByTestId('url')).toHaveTextContent('/incidents?incident=inc-1');
    expect(screen.queryByRole('table')).toBeNull();

    fireEvent.click(screen.getByRole('link', { name: 'All incidents' }));
    await row('Keeps crashing');
    expect(screen.queryByRole('article')).toBeNull();
    expect(screen.getByLabelText('Namespace')).toHaveValue('shop');
  });

  it('shows what happened, in order and in words', async () => {
    withTimeline(timeline);
    mount({}, '/?tab=incidents&incident=inc-1'); // the link the API gives
    const page = within(await screen.findByRole('article'));
    expect(page.getByText('Workload changed')).not.toBeVisible();
    fireEvent.click(page.getByText('Timeline (4)'));
    expect(page.getByText('Workload changed')).toBeVisible();
    expect(within(page.getByRole('list', { name: 'Timeline' })).getAllByRole('listitem').map((li) => li.querySelector('strong').textContent)).toEqual([
      'Workload changed', 'Detected', 'Claimed by bo@example.com', 'Fix waiting for approval',
    ]);
    expect(page.getByText('image cart:1 -> cart:2')).toBeInTheDocument();
    expect(page.getByText('The database password is wrong')).toBeInTheDocument();
    expect(page.getByText('Back-off restarting')).toBeInTheDocument();
    expect(requests().filter((r) => r.startsWith('GET ?'))).toEqual([]); // the list waits until it is shown
  });

  it('says how serious, what, where and since when before anything else', async () => {
    mount({}, '/incidents?incident=inc-1');
    const head = (await screen.findByRole('heading', { name: 'Keeps crashing' })).closest('header');
    expect(head).toHaveTextContent(/^Critical ?Keeps crashing ?CrashLoopBackOff ?cart-0 in shop on prod-eu\. Open for 2 h 5 min, since .+\. ?Owner: ?Unassigned/);
  });

  it.each([
    [{ status: 'RESOLVED', severity: 'WARNING', resolved_at: ago(4.5) }, /^Resolved Was a warning.*cart-0 in shop on prod-eu\. Lasted 2 h, until /],
    [{ status: 'RESOLVED', resolved_at: null }, /Resolved\. When isn’t known\./],
    [{ created_at: null }, /Open\. When it started isn’t known\./],
    [{ issue_type: 'JobFailed', pod_name: 'nightly' }, /Job nightly in shop on prod-eu\./],
    [{ issue_type: 'HighLatency', pod_name: null }, /HighLatency ?shop on prod-eu\./],
    [{ issue_type: 'HighLatency', pod_name: null, namespace: null }, /The whole cluster prod-eu\./],
  ])('heads it with what is known: %o', async (over, text) => {
    server.detail = () => answer(detail(over));
    mount({}, '/incidents?incident=inc-1');
    expect((await screen.findByRole('heading', { level: 2 })).closest('header')).toHaveTextContent(text);
  });

  it('starts the copilot when somebody opens it, and keeps the conversation when it is folded', async () => {
    mount({}, '/incidents?incident=inc-1');
    const fold = await screen.findByText('Ask the copilot about this incident');
    expect(screen.queryByRole('region', { name: 'Ask the copilot' })).toBeNull();
    expect(apiFetch.mock.calls.some(([url]) => url.includes('copilot'))).toBe(false); // nothing is asked for it before
    fireEvent.click(fold);
    const box = await screen.findByRole('textbox', { name: 'Ask about this incident' });
    fireEvent.change(box, { target: { value: 'half a question' } });
    const folded = new Promise((done) => { fold.closest('details').addEventListener('toggle', done, { once: true }); });
    fireEvent.click(fold);
    await act(() => folded); // the browser tells the page a moment after the click
    expect(box).not.toBeVisible();
    fireEvent.click(fold);
    expect(screen.getByRole('textbox', { name: 'Ask about this incident' })).toHaveValue('half a question');
  });

  it('leads to the cluster, unless it is gone', async () => {
    withTimeline(timeline);
    const view = mount({}, '/incidents?incident=inc-1');
    fireEvent.click(await screen.findByRole('button', { name: 'Open the cluster' }));
    expect(props.setSelectedCluster).toHaveBeenCalledWith(props.clusters[0]);
    view.update({ clusters: [] });
    expect(screen.queryByRole('button', { name: 'Open the cluster' })).toBeNull();
  });

  it('says so when the incident cannot be loaded, with a way back', async () => {
    server.detail = () => answer({ detail: "Incident 'inc-9' not found." }, 404);
    mount({}, '/incidents?incident=inc-9');
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load this incident: Incident 'inc-9' not found.");
    expect(screen.getByRole('link', { name: 'All incidents' })).toHaveAttribute('href', '/incidents');
  });

  it('downloads the postmortem the server wrote', async () => {
    const saved = [];
    const { createObjectURL, revokeObjectURL } = URL;
    URL.createObjectURL = (blob) => { saved.push(blob); return 'blob:x'; };
    URL.revokeObjectURL = () => {};
    const click = vi.spyOn(window.HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    try {
      mount({}, '/incidents?incident=inc-1');
      fireEvent.click(await screen.findByRole('button', { name: 'Download postmortem' }));
      expect(click.mock.contexts[0].download).toBe('postmortem-inc-1.md');
      expect(saved[0].size).toBe('# Postmortem'.length);
    } finally {
      Object.assign(URL, { createObjectURL, revokeObjectURL });
      click.mockRestore();
    }
  });
});

describe('the wording', () => {
  it('gives durations in at most two units', () => {
    const minute = 60_000;
    expect([30_000, 45 * minute, 60 * minute, 125 * minute, 1440 * minute, 4560 * minute, -5, NaN].map(formatDuration)).toEqual(
      ['under a minute', '45 min', '1 h', '2 h 5 min', '1 d', '3 d 4 h', 'under a minute', 'under a minute']);
  });

  it('claims no duration it does not know', () => {
    expect(incidentDuration(incident({ status: 'RESOLVED', resolved_at: null }))).toBeNull();
    expect(incidentDuration(incident({ created_at: null }))).toBeNull();
  });

  it('separates the likely cause from the message', () => {
    expect(splitMessage('boom [1] [AI Root Cause: a [b] c]')).toEqual({ message: 'boom [1]', cause: 'a [b] c' });
    expect(splitMessage('boom [AI Root Cause: None]')).toEqual({ message: 'boom', cause: '' });
    expect(splitMessage(null)).toEqual({ message: '', cause: '' });
  });

  it('names who claimed, assigned and released, and shows an unknown event as it is', () => {
    const label = (details) => describeEvent({ event_type: 'ASSIGNED', details }).label;
    expect(label('assigned_to=a@x (by a@x)')).toBe('Claimed by a@x');
    expect(label('assigned_to=b@x (by a@x)')).toBe('Assigned to b@x by a@x');
    expect(label('assigned_to=unassigned (by a@x)')).toBe('Released by a@x');
    expect(label('something else')).toBe('Owner changed');
    expect(describeEvent({ event_type: 'NEW_KIND', details: 'x' })).toEqual({ label: 'NEW_KIND', tone: 'info', details: 'x' });
  });

  it('puts what the server recorded in words', () => {
    const words = (event_type, details) => describeEvent({ event_type, details }).details;
    expect(words('DETECTED', 'status=OOMKilled, restarts=1')).toBe('OOMKilled, 1 restart');
    expect(words('DETECTED', 'status=JobFailed, restarts=0')).toBe('JobFailed');
    expect(words('DIAGNOSED', 'provider=Claude, action=scale_memory, root_cause=Out of memory, looked up: logs')).toBe('Out of memory, looked up: logs (Claude)');
    expect(words('PENDING_APPROVAL', 'action=scale_memory, mode=approve, cmd=kubectl set resources x')).toBe('Raise the memory limit: kubectl set resources x');
    expect(words('QUEUED', 'action=restart, mode=auto, cmd=None')).toBe('Restart');
    expect(words('DISPATCHED', 'action_id=act-1, action_type=clear_finalizers')).toBe('Clear finalizers');
    expect(words('APPROVED', 'Approved by bo@example.com (scale_memory)')).toBe('Approved by bo@example.com (Raise the memory limit)');
    expect(words('REJECTED', 'Rejected by bo@example.com (Restart)')).toBe('Rejected by bo@example.com (Restart)');
    expect(words('FAILED', 'action_id=act-1, no answer from the agent')).toBe('no answer from the agent');
    expect(words('REGRESSED', 'action=restart, it failed again')).toBe('it failed again');
    expect(words('VERIFIED', '[Before -> After: Error -> COMPLETED] Went back to revision 1.')).toBe('Went back to revision 1.');
    expect(words('FAILED', 'action_id=act-1, [Before -> After: Error -> FAILED] Not allowed.')).toBe('Not allowed.');
    expect(words('RESOLVED', 'Resolved by healthy telemetry push')).toBe('The last report no longer shows this error.');
    expect(words('CHANGE_TRACKED', 'image_update: web:1 -> web:2')).toBe('New image: web:1 -> web:2');
    expect(words('CHANGE_TRACKED', 'deployment_revision: rev 3 -> rev 4 (rev 4)')).toBe('New revision: rev 3 -> rev 4');
    expect(words('CHANGE_TRACKED', 'configmap_update: configmap/web sha256:ab -> sha256:cd')).toBe('New contents of configmap/web');
    expect(words('CHANGE_TRACKED', 'spec_template_update: sha256:ab -> sha256:cd')).toBe('New pod settings');
    expect(words('DETECTED', 'Alertmanager firing: high latency')).toBe('Alertmanager firing: high latency');
  });

  it('adds the start and end an incident without events lacks', () => {
    const inc = incident({ status: 'RESOLVED', resolved_at: ago(5) });
    expect(completeTimeline(inc, []).map((e) => e.event_type)).toEqual(['DETECTED', 'RESOLVED']);
    expect(completeTimeline(incident(), [])).toHaveLength(1);
  });
});
