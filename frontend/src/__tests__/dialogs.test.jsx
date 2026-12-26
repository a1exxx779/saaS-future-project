// UI item 13: the dialogs say only what was reported, and send only the fix that was planned.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import AddClusterModal from '../components/AddClusterModal';
import BranchCombobox from '../components/BranchCombobox';
import ClusterDetailModal from '../components/ClusterDetailModal';
import { ClusterEventsTab, ClusterNamespacesTab, ClusterNodesTab } from '../components/cluster-detail/ClusterDetailTabs';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';
import SecurityAuditModal from '../components/SecurityAuditModal';
import { copyText } from '../utils/clipboard';

const json = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
const plan = (extra) => ({ kind: 'oom', problem: 'It ran out of memory.', action: 'scale_memory', automatic: true, fix: 'Raise its memory limit.', command: 'kubectl set resources x', needs_approval: false, ...extra });
const pod = (extra) => ({ namespace: 'shop', pod_name: 'web-1', ready: '1/1', status: 'Running', memory_pct: null, restart_count: 0, ...extra });
const rowOf = (name) => screen.getByText(name).closest('tr');

beforeEach(() => {
  vi.clearAllMocks();
});

describe('the pods of a cluster', () => {
  const show = (cluster, view = 'all') => {
    const onFix = vi.fn();
    render(<ClusterIssuesTab cluster={{ cluster_id: 'c1', issues: [], workloads: [], ...cluster }} workloadView={view} setWorkloadView={vi.fn()} workloadSearch="" setWorkloadSearch={vi.fn()} handleSelfHeal={onFix} />);
    return onFix;
  };

  it('sends the planned fix from the list of all pods, and none where none is planned', () => {
    const onFix = show({ issues: [
      { pod_name: 'db-0', namespace: 'shop', status: 'OOMKilled', restart_count: 4, fix_plan: plan() },
      { pod_name: 'job-1', namespace: 'shop', status: 'Pending', restart_count: 0, fix_plan: plan({ action: null, automatic: false }) },
    ] });
    fireEvent.click(within(rowOf('db-0')).getByRole('button', { name: 'Raise Memory Limit (+50%)' }));
    expect(onFix).toHaveBeenCalledExactlyOnceWith('db-0', 'shop', 'scale_memory');
    expect(within(rowOf('job-1')).getByRole('button')).toHaveAccessibleName('kubectl describe: copy the command for job-1');
  });

  it('shows the state each pod reported, not "Running" for all', () => {
    show({ workloads: [
      pod({ pod_name: 'fine' }), pod({ pod_name: 'done', status: 'Succeeded', ready: '0/1' }), pod({ pod_name: 'starting', ready: '0/1' }),
      pod({ pod_name: 'full', status: 'Warning', isWarning: true, memory_pct: 91 }),
    ] });
    expect(rowOf('fine')).toHaveTextContent('Running');
    expect(rowOf('done')).toHaveTextContent('Finished');
    expect(rowOf('starting')).toHaveTextContent('Running, not ready');
    expect(rowOf('full')).toHaveTextContent('Memory nearly full');
    expect(rowOf('full')).toHaveTextContent('91% of what it asks for');
    expect(rowOf('fine')).toHaveTextContent('Not measured');
  });

  it('says when the list leaves pods out', () => {
    show({ total_pods: 120, workloads: [pod()] });
    expect(screen.getByText(/The cluster has 120 pods/)).toHaveTextContent('the first 50 of the others');
  });

  it("doesn't count a silent agent as a failing pod", () => {
    show({ issues: [{ pod_name: 'outbound-daemon', namespace: 'zelqora-agent', status: 'Offline', message: 'No report for an hour.' }] }, 'failing');
    expect(screen.getByRole('button', { name: 'Failing pods (0)' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'ZELQORA gets no data from this cluster' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /automatic fix/ })).toBeNull();
    expect(screen.queryByText('No failing pods')).toBeNull();
  });

  it('marks in violet only what an AI wrote', () => {
    const { container } = render(<ClusterIssuesTab
      cluster={{ cluster_id: 'c1', issues: [
        { pod_name: 'a', namespace: 'x', status: 'OOMKilled', ai_provider: 'Built-in diagnosis, seen before (2x)' },
        { pod_name: 'b', namespace: 'x', status: 'OOMKilled', ai_provider: 'Groq', root_cause: 'A leak', blast_radius: ['checkout', 'cart'] },
      ] }}
      workloadView="failing" setWorkloadView={vi.fn()} workloadSearch="" setWorkloadSearch={vi.fn()} handleSelfHeal={vi.fn()}
    />);
    expect([...container.querySelectorAll('.zq-issue-card')].map((card) => Boolean(card.querySelector('.zq-diagnosis--ai')))).toEqual([false, true]);
    expect(screen.getByText('checkout, cart', { exact: false })).toBeInTheDocument();
  });

  it.each([
    [{ enabled: false }, /Prometheus and Loki are off/],
    [{ enabled: true, prometheus: { ok: true, cpu_cores_rate: 0.2 }, loki: { lines: [] } }, /CPU 0.2 cores, memory not measured, restarts not measured/],
    [{ enabled: true, prometheus: { ok: false, error: 'timed out' }, loki: { line_count: 1, lines: ['boom'] } }, /timed out/],
  ])('shows what Prometheus and Loki answered: %o', async (answer, text) => {
    apiFetch.mockImplementation(() => json(answer));
    show({ issues: [{ pod_name: 'db-0', namespace: 'shop', status: 'OOMKilled' }] }, 'failing');
    fireEvent.click(screen.getByRole('button', { name: /Metrics and logs/ }));
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it('says why the metrics could not be loaded', async () => {
    apiFetch.mockImplementation(() => json({ detail: 'Not allowed' }, 403));
    show({ issues: [{ pod_name: 'db-0', namespace: 'shop', status: 'OOMKilled' }] }, 'failing');
    fireEvent.click(screen.getByRole('button', { name: /Metrics and logs/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not allowed');
  });
});

describe('the other tabs of a cluster', () => {
  it('tells its history in words, without the problems the server adds with the time of asking', () => {
    render(<ClusterEventsTab events={[
      { id: 7, reason: 'DETECTED', object: 'pod/web-1', namespace: 'shop', message: 'status=OOMKilled, restarts=1', timestamp: '2026-12-20T10:00:00Z' },
      { id: 6, reason: 'RESOLVED', object: 'pod/web-1', namespace: 'shop', message: 'RESOLVED', timestamp: '2026-12-20T09:00:00Z' },
      { reason: 'OOMKilled', object: 'pod/web-1', message: 'now', timestamp: '2026-12-26 10:00:00 UTC' },
    ]} />);
    const items = screen.getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Detected');
    expect(items[0]).toHaveTextContent('OOMKilled, 1 restart');
    expect(items[1]).not.toHaveTextContent('RESOLVED');
  });

  it('says when there is no history, when it is loading, and when it could not load', () => {
    const { rerender } = render(<ClusterEventsTab events={[{ reason: 'Nominal', message: 'Nominal' }]} />);
    expect(screen.getByText('No incident was recorded for this cluster.')).toBeInTheDocument();
    rerender(<ClusterEventsTab events={null} />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading');
    rerender(<ClusterEventsTab events={null} failed />);
    expect(screen.getByRole('alert')).toHaveTextContent('Couldn\'t load');
  });

  it('says when no nodes or namespaces were reported', () => {
    render(<><ClusterNodesTab nodes={[]} /><ClusterNamespacesTab namespaces={[]} /></>);
    expect(screen.getByText('The last report has no list of nodes.')).toBeInTheDocument();
    expect(screen.getByText('The last report has no list of namespaces.')).toBeInTheDocument();
  });

  it("shows when the cluster last reported, and says when its history can't be loaded", async () => {
    apiFetch.mockImplementation((url) => (String(url).endsWith('/events') ? json({}, 500) : json({ actions: [] })));
    render(<ClusterDetailModal onClose={vi.fn()} cluster={{
      cluster_id: 'c1', name: 'prod', provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 1, ready_nodes: 1, total_pods: 1,
      problematic_pods_count: 0, last_checked_at: new Date(Date.now() - 5 * 60_000).toISOString(), nodes: [], issues: [], namespaces: [], workloads: [],
    }} />);
    expect(screen.getByText('Last report 5 min ago')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'History' }));
    expect(screen.getByRole('button', { name: 'History' })).toHaveAttribute('aria-pressed', 'true');
    expect(await screen.findByRole('alert')).toHaveTextContent('history');
  });
});

describe('the security checks', () => {
  it('names the cluster of a finding, and says once what is true for several clusters', async () => {
    const old = { reported: false };
    apiFetch.mockImplementation(() => json({
      security_score: 70, security_grade: 'C', high_risks: 1,
      findings: [{ id: '1', severity: 'HIGH', category: 'Pod health', resource: 'pod/web-1', namespace: 'shop', cluster_name: 'prod', title: 'It crashes', description: '', remediation: 'Look at it: `kubectl describe pod web-1`' }],
      trivy_operator: [{ cluster_name: 'prod', ...old }, { cluster_name: 'staging', ...old }],
    }));
    render(<SecurityAuditModal clusterCount={2} onClose={vi.fn()} />);
    const table = await screen.findByRole('table', { name: 'Findings' });
    expect(table).toHaveTextContent('in shop on prod');
    expect(within(table).getByText('kubectl describe pod web-1').tagName).toBe('CODE');
    expect(within(screen.getByRole('list', { name: 'Trivy Operator' })).getAllByRole('listitem')).toHaveLength(1);
    expect(screen.getByText('prod, staging')).toBeInTheDocument();
  });
});

describe('connecting a cluster with a kubeconfig', () => {
  const open = async (validation) => {
    apiFetch.mockImplementation((url) => {
      if (String(url).endsWith('/connection-options')) return json({ kubeconfig_clusters: true });
      if (String(url).endsWith('/discover')) return json({ discovered_clusters: [{ context_name: 'kind-dev', provider: 'Docker Desktop / Kind' }] });
      if (String(url).endsWith('/validate')) return validation();
      return json({});
    });
    render(<AddClusterModal onClose={vi.fn()} onSubmit={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Direct Kubeconfig' }));
    fireEvent.click(await screen.findByRole('button', { name: 'kind-dev' }));
    expect(screen.getByLabelText('Cluster name')).toHaveValue('kind-dev');
    fireEvent.change(screen.getByLabelText('Kubeconfig of a read-only service account'), { target: { value: 'apiVersion: v1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test the connection' }));
  };

  it.each([
    [() => json({ ok: true, message: 'Kubernetes v1.31' }), /It works\./],
    [() => json({ ok: false, code: 'UNREACHABLE', error: 'Timed out.', suggestion: 'Use the agent.' }), /The connection failed\./],
    [() => Promise.reject(new Error('offline')), /The connection failed\./],
  ])('says whether the connection works (%#)', async (validation, text) => {
    await open(validation);
    expect(await screen.findByText(text)).toBeInTheDocument();
  });
});

it('offers a typed branch that is not in the list', () => {
  const onSelectBranch = vi.fn();
  render(<BranchCombobox activeBranch="main" availableBranches={['main']} onSelectBranch={onSelectBranch} />);
  fireEvent.click(screen.getByRole('button', { name: 'main' }));
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search branches' }), { target: { value: 'hotfix' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare with hotfix' }));
  expect(onSelectBranch).toHaveBeenCalledWith('hotfix');
});

describe('copyText', () => {
  const refuse = () => Object.defineProperty(navigator, 'clipboard', { value: { writeText: () => Promise.reject(new Error('denied')) }, configurable: true });
  afterEach(() => {
    delete document.execCommand;
  });

  it('copies the older way when the browser has no clipboard, and gives the focus back', async () => {
    refuse();
    let copied;
    document.execCommand = vi.fn(() => {
      copied = document.activeElement.value;
      return true;
    });
    render(<button type="button">Copy</button>);
    screen.getByRole('button').focus();
    await expect(copyText('a token')).resolves.toBe(true);
    expect(copied).toBe('a token');
    expect(document.querySelector('textarea')).toBeNull();
    expect(screen.getByRole('button')).toHaveFocus();
  });

  it("says so when it couldn't copy", async () => {
    refuse();
    await expect(copyText('a token')).resolves.toBe(false);
    await waitFor(() => expect(document.querySelector('textarea')).toBeNull());
  });
});
