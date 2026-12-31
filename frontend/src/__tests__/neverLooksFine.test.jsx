// UX item 1: without data nothing looks fine, and nothing is called missing before it was looked for.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import App from '../App';
import AttentionPanel from '../components/AttentionPanel';
import ClusterChoice from '../components/ClusterChoice';
import ClusterDetailModal from '../components/ClusterDetailModal';
import ClusterStates from '../components/ClusterStates';
import FixRules from '../components/FixRules';
import RunbookRunForm from '../components/RunbookRunForm';
import SecurityAuditModal from '../components/SecurityAuditModal';
import { ClusterLoadContext } from '../hooks/useClusterLoad';
import ClustersPage from '../pages/ClustersPage';
import NamespacesPage from '../pages/NamespacesPage';
import NodesPage from '../pages/NodesPage';
import PodsPage from '../pages/PodsPage';
import ResourcesPage from '../pages/ResourcesPage';
import ShowcasePage from '../pages/ShowcasePage';
import { describeFreshness, reportedAgo } from '../utils/clusterState';

const agoText = (seconds) => new Date(Date.now() - seconds * 1000).toISOString();
const cluster = (name, over = {}) => ({
  cluster_id: `c-${name}`, name, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 3, ready_nodes: 3, total_pods: 20,
  problematic_pods_count: 0, last_checked_at: agoText(5), connection_mode: 'agent-push', ...over,
});
const NEW = cluster('new', { total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' });
const SILENT_POD = { namespace: 'zelqora-agent', pod_name: 'outbound-daemon' };
const OVERDUE = cluster('late', { overall_status: 'Warning', problematic_pods_count: 1, last_checked_at: agoText(50), top_issue: { ...SILENT_POD, status: 'HeartbeatLost' } });
const GONE = cluster('gone', { overall_status: 'Offline', last_checked_at: agoText(3 * 3600), top_issue: { ...SILENT_POD, status: 'Offline' } });

const answer = (body, status = 200) => new Response(JSON.stringify(body), { status });
const EMPTY = { total: 0, items: [], changes: [], counts: {}, actions: [], approvals: [] };
const quiet = async (url) => answer(/\/incidents\?/.test(String(url)) ? [] : EMPTY);
const as = (role) => ({ id: 'u1', email: 'a@example.com', role });
const onRetry = vi.fn();
const LOADING = { loaded: false, loadError: '', onRetry };
const FAILED = { loaded: false, loadError: 'the server can’t be reached.', onRetry };
const LOADED = { loaded: true, loadError: '', onRetry };
const during = (load, ui) => <ClusterLoadContext.Provider value={load}><MemoryRouter>{ui}</MemoryRouter></ClusterLoadContext.Provider>;
/** What only a list that was loaded can say. */
const FALSE_CLAIMS = /No clusters? (is|are) connected|Nothing is failing|No (nodes|namespaces) yet|Connect a cluster to|no cluster yet|isn’t measured|100 \/ 100/;

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiFetch).mockImplementation(quiet);
});

const page = { searchQuery: '', setSearchQuery: vi.fn(), setSelectedCluster: vi.fn() };
const PLACES = {
  Nodes: (clusters) => <NodesPage {...page} clusters={clusters} />,
  Pods: (clusters) => <PodsPage {...page} clusters={clusters} />,
  Namespaces: (clusters) => <NamespacesPage {...page} clusters={clusters} />,
  Resources: (clusters, load) => <ResourcesPage {...page} {...load} clusters={clusters} />,
  'the rules of a cluster': (clusters) => <FixRules clusters={clusters} user={as('admin')} />,
  'the 3D view': (clusters, load) => <ShowcasePage {...page} loaded={load.loaded} filteredClusters={clusters} clusterCount={clusters.length} />,
  'the clusters of an alert destination': (clusters) => <ClusterChoice all={false} ids={[]} clusters={clusters} onChange={vi.fn()} />,
  'running a runbook': (clusters) => <RunbookRunForm runbook={{ id: 'r1', name: 'Restart', version: 1 }} clusters={clusters} onClose={vi.fn()} />,
};
const settle = () => act(async () => { await new Promise((resolve) => { setTimeout(resolve, 0); }); });

describe.each(Object.keys(PLACES))('while the clusters are not known, %s', (name) => {
  it('says that they load', async () => {
    render(during(LOADING, PLACES[name]([], LOADING)));
    await settle();
    expect(screen.getByRole('status')).toHaveTextContent(/^Loading the /);
    expect(document.body.textContent).not.toMatch(FALSE_CLAIMS);
  });

  it('says that they could not be loaded, and tries again', async () => {
    render(during(FAILED, PLACES[name]([], FAILED)));
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent(/^Couldn’t load the .*: the server can’t be reached\./);
    expect(document.body.textContent).not.toMatch(FALSE_CLAIMS);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it('says that none is connected once that is known', async () => {
    render(during(LOADED, PLACES[name]([], LOADED)));
    await settle();
    expect(document.body.textContent).toMatch(/No clusters? (is|are) connected yet|Connect a cluster to set its rules|There is no cluster yet/);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('a list of the fleet', () => {
  it.each(['Nodes', 'Pods', 'Namespaces'])('of %s loads when the clusters arrive, and says nothing about it before the answer', async (name) => {
    let arrive;
    vi.mocked(apiFetch).mockImplementation(() => new Promise((resolve) => { arrive = () => resolve(answer(EMPTY)); }));
    const { rerender } = render(during(LOADING, PLACES[name]([], LOADING)));
    await settle();
    expect(apiFetch).not.toHaveBeenCalled();
    rerender(during(LOADED, PLACES[name]([cluster('prod')], LOADED)));
    await settle();
    expect(screen.getByRole('status')).toHaveTextContent(/^Loading the /);
    expect(document.body.textContent).not.toMatch(FALSE_CLAIMS);
    await act(async () => arrive());
    expect(document.body.textContent).toMatch(/Nothing is failing in any connected cluster|No (nodes|namespaces) yet/);
  });

  it.each([['Nodes', 'Nodes'], ['Pods', 'Failures'], ['Namespaces', 'Namespaces']])('of %s says when no cluster has reported', async (name, what) => {
    render(during(LOADED, PLACES[name]([NEW], LOADED)));
    expect(await screen.findByText(`No cluster has reported yet. ${what} appear here after the first report.`)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(FALSE_CLAIMS);
  });

  it('of failures speaks only for the clusters that reported', async () => {
    render(during(LOADED, PLACES.Pods([NEW, cluster('prod')], LOADED)));
    expect(await screen.findByText('Nothing is failing in the clusters that have reported.')).toBeInTheDocument();
  });

  it('of resources doesn’t blame metrics-server, or report "no changes", for a cluster that never reported', async () => {
    render(during(LOADED, PLACES.Resources([NEW], LOADED)));
    expect(await screen.findByText('CPU use appears here once a cluster has reported it.')).toBeInTheDocument();
    expect(await screen.findByText('Nothing is known about new until its first report.')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/metrics-server|No changes recorded/);
  });
});

describe('the app', () => {
  it('tells its pages that the clusters could not be loaded', async () => {
    localStorage.clear();
    localStorage.setItem('zelqora_hide_splash', 'true');
    localStorage.setItem('zelqora_token', 'session-token');
    localStorage.setItem('zelqora_user', JSON.stringify(as('admin')));
    vi.stubGlobal('EventSource', class { close() {} });
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    vi.mocked(apiFetch).mockImplementation(async (url) => (String(url).startsWith('/api/v1/clusters?') ? answer({ detail: 'Busy' }, 503) : quiet(url)));
    try {
      render(<MemoryRouter initialEntries={['/nodes']}><App /></MemoryRouter>);
      expect(await screen.findByText(/^Couldn’t load the nodes: .*503/, {}, { timeout: 4000 })).toBeInTheDocument();
      expect(screen.queryByText(/No cluster is connected/)).toBeNull();
    } finally {
      vi.unstubAllGlobals();
      localStorage.clear();
    }
  });
});

describe('the window of a cluster', () => {
  const open = async (over, props = {}) => {
    const view = render(<ClusterDetailModal cluster={{ issues: [], workloads: [], nodes: [], namespaces: [], ...over }} user={as('operator')} onClose={vi.fn()} {...props} />);
    await settle();
    return view;
  };
  const tab = (name) => fireEvent.click(within(screen.getByRole('group', { name: 'About this cluster' })).getByRole('button', { name }));
  const NODE = { name: 'node-a', status: 'Ready', role: 'worker', kubelet_version: 'v1.31', cpu_capacity: '4', memory_capacity: '16Gi' };
  const POD = { pod_name: 'web-1', namespace: 'shop', status: 'Running', ready: '1/1', memory_pct: null, restart_count: 0 };
  const badge = (word) => screen.getByText(word, { selector: '.badge' });

  it('that never reported says so on every tab that shows a report, and offers no diagnosis', async () => {
    const { container } = await open(NEW);
    for (const name of [/^Pods/, /^Nodes/, /^Namespaces/]) {
      tab(name);
      expect(screen.getByText('No report yet', { selector: 'strong' })).toBeInTheDocument();
      expect(document.body.textContent).not.toMatch(/Nothing is failing|The last report|\(0\)/);
    }
    expect(container.ownerDocument.querySelector('.zq-healthy-empty')).toHaveClass('is-unknown');
    expect(screen.queryByRole('button', { name: 'Diagnose and fix' })).toBeNull();
    tab('History');
    expect(screen.queryByText('No report yet', { selector: 'strong' })).toBeNull();
  });

  it('that never reported says so at once, also while its details load or could not be loaded', async () => {
    const { rerender } = await open(NEW, { detailLoaded: false });
    expect(screen.getByText('No report yet', { selector: 'strong' })).toBeInTheDocument();
    expect(screen.queryByText(/^Loading this cluster/)).toBeNull();
    rerender(<ClusterDetailModal cluster={NEW} user={as('operator')} detailLoaded={false} detailError="Busy" onClose={vi.fn()} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Busy');
    expect(screen.queryByText('Nothing is failing')).toBeNull();
  });

  it('that went offline shows nothing in green', async () => {
    await open({ ...GONE, nodes: [NODE], workloads: [POD] });
    expect(screen.getByText('What is failing now isn’t known')).toBeInTheDocument();
    expect(screen.queryByText('Nothing is failing')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Show all pods (1)' }));
    expect(screen.getByRole('columnheader', { name: 'State in the last report' })).toBeInTheDocument();
    expect(badge('Running')).toHaveClass('badge-offline');
    tab(/^Nodes/);
    expect(screen.getByRole('columnheader', { name: 'State in the last report' })).toBeInTheDocument();
    expect(badge('Ready')).toHaveClass('badge-offline');
  });

  it('whose report is overdue doesn’t call it just now', async () => {
    // As the server answers for one cluster: the entry is among its issues, not on top.
    await open({ ...OVERDUE, top_issue: undefined, issues: [{ ...SILENT_POD, status: 'HeartbeatLost', message: 'No telemetry received for 50s.' }] });
    expect(screen.getByText('Last report about a minute ago')).toBeInTheDocument();
    expect(screen.queryByText('Nothing is failing')).toBeNull();
  });

  it('that reports still says that nothing is failing', async () => {
    await open({ ...cluster('prod'), nodes: [NODE], workloads: [POD] });
    expect(screen.getByText('Nothing is failing')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Diagnose and fix' })).toBeInTheDocument();
    tab(/^Nodes/);
    expect(badge('Ready')).toHaveClass('badge-healthy');
  });
});

describe('the security checks', () => {
  const show = (load, clusterCount, silentCount) => {
    vi.mocked(apiFetch).mockImplementation(async () => answer({ security_score: 100, security_grade: 'A', findings: [] }));
    render(during(load, <SecurityAuditModal clusterCount={clusterCount} silentCount={silentCount} onClose={vi.fn()} />));
  };

  it('give no score when no cluster has reported', async () => {
    show(LOADED, 2, 2);
    expect(await screen.findByText('No cluster has reported yet, so nothing was checked.')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/100|Grade|No check found/);
  });

  it('say which clusters the score leaves out', async () => {
    show(LOADED, 3, 1);
    expect(await screen.findByText('1 cluster hasn’t reported yet and isn’t in this score.')).toBeInTheDocument();
    expect(screen.getByText(/100 \/ 100/)).toBeInTheDocument();
  });

  it('don’t say that no cluster is connected when that isn’t known', async () => {
    show(FAILED, 0, 0);
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the clusters');
    expect(document.body.textContent).not.toMatch(FALSE_CLAIMS);
  });
});

describe('the time of the last report', () => {
  it('never reads as just now beside "Report overdue"', async () => {
    const show = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);
    const { unmount } = show(<ClustersPage {...page} user={as('viewer')} clusters={[OVERDUE]} filteredClusters={[OVERDUE]} loaded loadError="" />);
    const row = screen.getByRole('button', { name: 'Open late' }).closest('tr');
    expect(row).toHaveTextContent('Report overdue');
    expect(row).toHaveTextContent('about a minute ago');
    expect(row).not.toHaveTextContent('Just now');
    unmount();

    show(<><AttentionPanel clusters={[OVERDUE]} clusterCount={1} searchQuery="" userEmail="" onOpenCluster={vi.fn()}>{(rows) => <ClusterStates clusters={[OVERDUE]} rows={rows} searchQuery="" onOpenCluster={vi.fn()} />}</AttentionPanel></>);
    expect(await screen.findByText('Report overdue')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'late is late with its report' })).toBeInTheDocument();
    expect(screen.getAllByText('Last report about a minute ago')).toHaveLength(2); // in the list and on its tile
    expect(document.body.textContent).not.toMatch(/less than a minute|in the last minute/);
  });

  it('is what it was for every other cluster', () => {
    const now = Date.now();
    expect(reportedAgo(cluster('ok'), now)).toBe('less than a minute ago');
    expect(reportedAgo(NEW, now)).toBeNull();
    expect(reportedAgo(GONE, now)).toBe('3 h ago');
    expect(describeFreshness([cluster('ok'), OVERDUE], now)).toBe('Oldest report: late, about a minute ago.');
    expect(describeFreshness([cluster('ok')], now)).toBe('ok reported in the last minute.');
  });
});
