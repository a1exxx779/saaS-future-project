// v5 item 4: the cluster list has a summary per cluster. Failing pods, nodes and namespaces load where they are shown,
// one page at a time, and a cluster's own when it is opened.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import AiChatWindow from '../components/AiChatWindow';
import ClusterQuickFix from '../components/ClusterQuickFix';
import OpenCluster from '../components/OpenCluster';
import PodsPage from '../pages/PodsPage';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const PLAN = {
  kind: 'crash_loop', problem: 'It keeps crashing.', action: 'restart', automatic: true, fix: 'Restart the pods.',
  command: 'kubectl rollout restart deployment/api -n shop', needs_approval: false, may_not_help: true,
};
const pod = (n, over = {}) => ({
  cluster_id: 'c-1', cluster_name: 'prod-eu', namespace: 'shop', pod_name: `api-${n}`, status: 'CrashLoopBackOff',
  last_reason: 'Error', restart_count: n, ...over,
});

/** Answers each request with the first route whose start matches; records what was asked. */
let asked;
function server(routes) {
  asked = [];
  vi.mocked(apiFetch).mockImplementation(async (url, init) => {
    asked.push(init?.method === 'POST' ? `POST ${url}` : url);
    const route = Object.keys(routes).find((start) => asked.at(-1).startsWith(start));
    const answer = route ? routes[route] : {};
    return typeof answer === 'function' ? answer(url) : json(answer);
  });
}
/** A server with `total` failing pods that pages through them. */
const pods = (total) => (url) => {
  const q = new URL(url, 'http://x').searchParams;
  const all = Array.from({ length: total }, (_, i) => pod(i + 1)).filter((p) => p.pod_name.includes(q.get('q') || ''));
  const offset = Number(q.get('offset') || 0);
  return json({ total: all.length, items: all.slice(offset, offset + Number(q.get('limit'))) });
};
const FAILING = '/api/v1/fleet/failing-pods';
const FLEET = [{ cluster_id: 'c-1', name: 'prod-eu', overall_status: 'Critical' }, { cluster_id: 'c-2', name: 'prod-us', overall_status: 'Healthy' }];
const podsPage = (count, searchQuery = '') => (
  <PodsPage clusters={FLEET.slice(0, count)} searchQuery={searchQuery} setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()} />
);

beforeEach(() => {
  vi.clearAllMocks();
  window.HTMLElement.prototype.scrollIntoView = vi.fn(); // jsdom has none
});
afterEach(() => vi.useRealTimers());

describe('the fleet lists', () => {
  it('shows failing pods one page at a time', async () => {
    server({ [FAILING]: pods(120) });
    render(podsPage(2));
    const pager = await screen.findByRole('navigation', { name: 'Pages of failures' });
    expect(within(pager).getByText('1 to 50 of 120')).toBeInTheDocument();
    expect(within(pager).getByRole('button', { name: 'Previous' })).toBeDisabled();
    fireEvent.click(within(pager).getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('api-51')).toBeInTheDocument();
    expect(screen.queryByText('api-50')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('101 to 120 of 120')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  });

  it('searches the whole fleet from the first page, and says when nothing matches', async () => {
    server({ [FAILING]: pods(120) });
    const { rerender } = render(podsPage(2));
    fireEvent.click(await screen.findByRole('button', { name: 'Next' }));
    await screen.findByText('api-51');
    rerender(podsPage(2, 'api-117'));
    expect(await screen.findByText('api-117')).toBeInTheDocument();
    expect(asked.at(-1)).toBe(`${FAILING}?q=api-117&sort=state&order=asc&limit=50`);
    rerender(podsPage(2, 'nope'));
    expect(await screen.findByText('No failures match “nope”.')).toBeInTheDocument();
    expect(screen.queryByText(/Nothing is failing in any/)).toBeNull();
  });

  it('never says all is well when the list could not be loaded', async () => {
    let up = false;
    server({ [FAILING]: () => (up ? json({ total: 1, items: [pod(1)] }) : json({ detail: 'Database is busy' }, 503)) });
    render(podsPage(2));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the failures: Database is busy');
    expect(screen.queryByText(/Nothing is failing in any/)).toBeNull();
    up = true;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('api-1')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('asks for nothing without clusters, and loads when the first one appears', async () => {
    server({ [FAILING]: pods(1) });
    const { rerender } = render(podsPage(0));
    expect(await screen.findByText('No cluster is connected yet.')).toBeInTheDocument();
    expect(asked).toEqual([]);
    rerender(podsPage(1));
    expect(await screen.findByText('api-1')).toBeInTheDocument();
  });

  it('refreshes while it is shown', async () => {
    vi.useFakeTimers();
    let total = 1;
    server({ [FAILING]: (url) => pods(total)(url) });
    render(podsPage(1));
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.queryByText('api-2')).toBeNull();
    total = 2;
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    expect(screen.getByText('api-2')).toBeInTheDocument();
  });
});

describe('the fix in the table of clusters', () => {
  it('acts on the failing pod the server picked', async () => {
    server({});
    render(<ClusterQuickFix cluster={{ cluster_id: 'c-1', name: 'prod-eu' }} issue={{ ...pod(7), fix_plan: PLAN }} triggerToast={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Try a restart/ }));
    await waitFor(() => expect(asked).toEqual([expect.stringContaining('POST /api/v1/clusters/c-1/self-heal?pod_name=api-7&namespace=shop&action=restart')]));
  });
});

describe('an open cluster', () => {
  const SUMMARY = { cluster_id: 'c-1', name: 'prod-eu', provider: 'EKS', overall_status: 'Critical', total_nodes: 1, ready_nodes: 1, total_pods: 9, problematic_pods_count: 1, last_checked_at: 'now', top_issue: null };
  const detail = (over = {}) => ({
    ...SUMMARY, nodes: [{ name: 'node-a', status: 'Ready' }], namespaces: [{ namespace: 'shop', pod_count: 9 }], workloads: [],
    issues: [{ ...pod(1), fix_plan: PLAN }], ...over,
  });
  const show = (summary = SUMMARY, role = 'operator') => <OpenCluster user={{ id: 'u1', email: 'a@example.com', role }} summary={summary} onClose={vi.fn()} onDeleteCluster={vi.fn()} onNavigateApprovals={vi.fn()} />;
  const loads = () => asked.filter((url) => url === '/api/v1/clusters/c-1').length;

  it('shows its summary at once and its pods, nodes and namespaces when they have loaded', async () => {
    let answer;
    server({ '/api/v1/clusters/c-1/': [], '/api/v1/clusters/c-1': () => new Promise((resolve) => { answer = () => resolve(json(detail())); }) });
    render(show());
    expect(screen.getByRole('heading', { name: /prod-eu/ })).toBeInTheDocument();
    expect(screen.getByText('Loading this cluster\'s pods…')).toBeInTheDocument();
    expect(screen.queryByText('Nothing is failing')).toBeNull(); // not known yet
    await act(async () => answer());
    expect(await screen.findByText('api-1')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /Try a restart/ })).toHaveLength(1); // beside its pod, not in the header as well
    expect(screen.getByRole('button', { name: /Namespaces \(1\)/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Nodes \(1\)/ }));
    expect(screen.getByText('node-a')).toBeInTheDocument();
  });

  it.each([
    ['admin', ['Diagnose and fix', 'Remove cluster', 'Try a restart', 'Replace the token']],
    ['operator', ['Diagnose and fix', 'Remove cluster', 'Try a restart']],
    ['viewer', []],
  ])('shows an %s only the buttons that work', async (role, expected) => {
    server({ '/api/v1/clusters/c-1/': [], '/api/v1/clusters/c-1': detail() });
    render(show(SUMMARY, role));
    const found = [];
    const look = () => ['Diagnose and fix', 'Remove cluster', 'Try a restart', 'Replace the token'].forEach((name) => { if (screen.queryByRole('button', { name }) && !found.includes(name)) found.push(name); });
    await screen.findByText('api-1');
    look();
    // A viewer still reads what is wrong and what would fix it, and who can send that.
    expect(screen.getByRole('note', { name: 'Self-heal plan' })).toHaveTextContent('What the fix does:');
    expect(screen.queryAllByText('An operator or an admin can send it.')).toHaveLength(role === 'viewer' ? 1 : 0);
    fireEvent.click(screen.getByRole('button', { name: /All pods/ }));
    look();
    expect(screen.queryAllByRole('button', { name: 'kubectl describe: copy the command for api-1' })).toHaveLength(role === 'viewer' ? 1 : 0);
    fireEvent.click(screen.getByRole('button', { name: 'Agent and token' }));
    look();
    expect(found).toEqual(expected);
    expect(screen.queryAllByText(/Only an admin can replace it\./)).toHaveLength(role === 'admin' ? 0 : 1);
    // The server refuses the token's details to everybody else, so they aren't asked for.
    expect(asked.some((url) => url.endsWith('/token'))).toBe(role === 'admin');
  });

  it('loads again when a live event changes its summary', async () => {
    let current = detail();
    server({ '/api/v1/clusters/c-1/': [], '/api/v1/clusters/c-1': () => json(current) });
    const { rerender } = render(show());
    await screen.findByText('api-1');
    current = detail({ issues: [{ ...pod(2), fix_plan: PLAN }] });
    rerender(show({ ...SUMMARY, last_checked_at: 'later' }));
    expect(await screen.findByText('api-2')).toBeInTheDocument();
    expect(screen.queryByText('api-1')).toBeNull();
    expect(loads()).toBe(2);
  });

  it('asks once more after a change that arrives while it loads, and never twice at a time', async () => {
    const answers = [];
    server({ '/api/v1/clusters/c-1/': [], '/api/v1/clusters/c-1': () => new Promise((resolve) => answers.push(resolve)) });
    const { rerender } = render(show());
    await waitFor(() => expect(loads()).toBe(1));
    rerender(show({ ...SUMMARY }));
    rerender(show({ ...SUMMARY }));
    expect(loads()).toBe(1);
    await act(async () => answers[0](json(detail())));
    await waitFor(() => expect(loads()).toBe(2));
    await act(async () => answers[1](json(detail({ issues: [{ ...pod(3), fix_plan: PLAN }] }))));
    expect(await screen.findByText('api-3')).toBeInTheDocument();
    expect(loads()).toBe(2);
  });

  it('says so when its pods could not be loaded, and keeps those it had', async () => {
    let up = false;
    server({ '/api/v1/clusters/c-1/': [], '/api/v1/clusters/c-1': () => (up ? json(detail()) : json({ detail: 'Busy' }, 503)) });
    const { rerender } = render(show());
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load this cluster's pods, nodes and namespaces: Busy");
    expect(screen.queryByText('Nothing is failing')).toBeNull();
    up = true;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await screen.findByText('api-1');
    up = false;
    rerender(show({ ...SUMMARY, overall_status: 'Offline' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Those shown may be out of date.');
    expect(screen.getByText('api-1')).toBeInTheDocument();
    expect(screen.getByText('Offline')).toBeInTheDocument(); // the newer of the two
  });
});

describe('a fix the copilot proposes', () => {
  const CLUSTERS = [{ cluster_id: 'c-1', name: 'east', overall_status: 'Critical' }, { cluster_id: 'c-2', name: 'west', overall_status: 'Critical' }];
  async function propose(failing, sent = { status: 'QUEUED', message: 'sent' }) {
    server({
      '/api/v1/settings/ai-config': {},
      'POST /api/v1/copilot/chat': { content: 'Do this:\n```bash\nkubectl rollout restart deployment/api -n shop\n```' },
      'POST /api/v1/clusters/': sent,
      [FAILING]: failing,
      '/api/v1/clusters/c-2': { issues: [{ ...pod(1), pod_name: 'api-7c9d8f6b5-abcde', fix_plan: { ...PLAN, action: 'rollback', fix: 'Roll back.' } }] },
    });
    render(<AiChatWindow clusters={CLUSTERS} triggerToast={vi.fn()} view="open" onViewChange={vi.fn()} />);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'fix api' } });
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    fireEvent.submit(screen.getByRole('textbox').closest('form') || screen.getByRole('textbox'));
    return screen.findByRole('button', { name: /Approve and send the fix/ });
  }
  const sent = () => asked.filter((url) => url.includes('/self-heal'));

  it('goes to the cluster where the workload is failing, and shows when the diagnosis differs', async () => {
    const approve = await propose({ total: 1, items: [pod(1, { cluster_id: 'c-2' })] });
    expect(await screen.findByText(/Roll back\./)).toBeInTheDocument();
    fireEvent.click(approve);
    await waitFor(() => expect(sent()).toEqual(['POST /api/v1/clusters/c-2/self-heal?pod_name=api&namespace=shop&action=restart']));
    expect(asked).toContain(`${FAILING}?workload=api&namespace=shop&limit=200`);
  });

  it.each([
    ['QUEUED', {}, 'Approved. The fix was sent.'],
    ['PENDING_APPROVAL', {}, 'Sent for approval. It waits on the Approvals page.'],
    ['QUEUED', { verification_state: 'SIMULATED' }, 'Approved. This is a demo cluster, so the fix was simulated.'],
  ])('says what happened to it: %s %o', async (status, more, message) => {
    const approve = await propose({ total: 1, items: [pod(1, { cluster_id: 'c-2' })] }, { status, message: 'ok', ...more });
    fireEvent.click(approve);
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it.each([
    ['it fails in two clusters', { total: 2, items: [pod(1), pod(1, { cluster_id: 'c-2' })] }, /failing in more than one cluster/],
    ['no cluster reports it', { total: 0, items: [] }, /Couldn't tell which cluster runs api/],
    ['the check fails', () => json({ detail: 'Busy' }, 503), /Nothing was sent: couldn't check which cluster runs api. Busy/],
  ])('is not sent when %s', async (_, failing, message) => {
    fireEvent.click(await propose(failing));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(sent()).toEqual([]);
  });
});
