import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ShowcasePage from '../pages/ShowcasePage';
import NodesPage from '../pages/NodesPage';
import PodsPage from '../pages/PodsPage';
import Sidebar from '../components/Sidebar';
import FleetHoneycombHeatmap from '../components/FleetHoneycombHeatmap';
import ClusterDetailModal from '../components/ClusterDetailModal';
import { classifyRemediationAction } from '../utils/remediationClassifier';
import { useQueryCache, invalidateQueryCache } from '../hooks/useQueryCache';
import type { ClusterOverview } from '../types/api';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

const OOM_PLAN = {
  kind: 'oom_killed',
  problem: 'The container used more memory than its limit and was killed (OOMKilled, exit code 137).',
  action: 'scale_memory',
  automatic: true,
  fix: 'Raise the memory limit by 50% of its current value, then replace the pods one at a time.',
  command: 'kubectl set resources deployment/checkout-api -n payments --limits=memory=<current limit x 1.5>',
  needs_approval: false,
  may_not_help: false,
};

const SAMPLE_CLUSTER: ClusterOverview = {
  cluster_id: 'eks-prod-01',
  name: 'EKS Production',
  provider: 'AWS EKS',
  overall_status: 'Critical',
  total_nodes: 2,
  ready_nodes: 2,
  total_pods: 12,
  problematic_pods_count: 1,
  last_checked_at: '2026-11-30T19:00:00Z',
  nodes: [
    {
      name: 'ip-10-0-1-12',
      status: 'Ready',
      role: 'worker',
      kubelet_version: 'v1.31.2',
      cpu_capacity: '8 cores',
      memory_capacity: '32Gi',
      container_runtime: 'containerd',
    },
  ],
  issues: [
    {
      pod_name: 'checkout-api-6d9f',
      namespace: 'payments',
      status: 'OOMKilled',
      restart_count: 5,
      message: 'Exit code 137 out of memory',
      root_cause: 'Container exceeded 512Mi memory limit under checkout spike',
      suggested_action: 'Increase memory limit to 1024Mi',
      fix_plan: OOM_PLAN,
    },
  ],
  namespaces: [
    {
      namespace: 'payments',
      pod_count: 4,
      cpu_request_cores: 1.5,
      memory_request_mb: 1024,
      cpu_usage_cores: 0.9,
      memory_usage_mb: 780,
    },
  ],
  workloads: [],
};

const inSampleCluster = { cluster_id: SAMPLE_CLUSTER.cluster_id, cluster_name: SAMPLE_CLUSTER.name };
const fleetPage = (items: object[]) =>
  Promise.resolve(new Response(JSON.stringify({ total: items.length, items: items.map((i) => ({ ...inSampleCluster, ...i })) })));

describe('P2-FE3 — /showcase route, decomposed ClusterDetailModal, and TypeScript modules', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    invalidateQueryCache();
    vi.mocked(apiFetch).mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/events')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith('/token')) {
        return Promise.resolve(new Response(JSON.stringify({ token_prefix: 'zqa_1234' }), { status: 200 }));
      }
      if (url.endsWith('/remediation-status')) {
        return Promise.resolve(new Response(JSON.stringify({ actions: [] }), { status: 200 }));
      }
      if (url.startsWith('/api/v1/fleet/nodes')) return fleetPage(SAMPLE_CLUSTER.nodes);
      if (url.startsWith('/api/v1/fleet/failing-pods')) return fleetPage(SAMPLE_CLUSTER.issues);
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    });
  });

  it('renders dedicated ShowcasePage with 3D Fleet Universe topology and tour trigger', () => {
    const onOpenPresentation = vi.fn();
    const onBackToOverview = vi.fn();

    render(
      <ShowcasePage
        filteredClusters={[SAMPLE_CLUSTER]}
        searchQuery=""
        setSelectedCluster={vi.fn()}
        onOpenPresentation={onOpenPresentation}
        onBackToOverview={onBackToOverview}
      />
    );

    expect(screen.getByText(/3D Fleet Universe & Topology Showcase/i)).toBeInTheDocument();
    expect(screen.getByText('Fleet Universe')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Launch Guided Tour/i }));
    expect(onOpenPresentation).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Operational Overview/i }));
    expect(onBackToOverview).toHaveBeenCalledTimes(1);
  });

  it('renders decomposed ClusterDetailModal banners, issues tab, and tab switching', async () => {
    render(
      <ClusterDetailModal
        cluster={SAMPLE_CLUSTER}
        onClose={vi.fn()}
        onDeleteCluster={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/EKS Production — Fleet Telemetry Inspector/i)).toBeInTheDocument();
    });

    // Blast radius banner & decomposed ClusterIssuesTab content
    expect(screen.getByText(/checkout-api-6d9f \(AFFECTED\)/i)).toBeInTheDocument();
    expect(screen.getByText('checkout-api-6d9f')).toBeInTheDocument();
    expect(screen.getByText(/Container exceeded 512Mi memory limit/i)).toBeInTheDocument();

    // Switch to All Fleet Workloads inside ClusterIssuesTab
    fireEvent.click(screen.getByRole('button', { name: /All Fleet Workloads/i }));
    expect(screen.getByLabelText('Search workloads')).toBeInTheDocument();

    // Switch to Nodes tab
    fireEvent.click(screen.getByRole('button', { name: /Nodes \(2\)/i }));
    expect(screen.getByText('ip-10-0-1-12')).toBeInTheDocument();
  });

  it('renders typed NodesPage, PodsPage, classifyRemediationAction, and useQueryCache<T>', async () => {
    expect(classifyRemediationAction(SAMPLE_CLUSTER.issues[0]).action).toBe('scale_memory');
    // No plan from the backend: no guessed action, the button stays disabled.
    expect(classifyRemediationAction(null).action).toBeNull();
    expect(classifyRemediationAction({ ...SAMPLE_CLUSTER.issues[0], fix_plan: null }).automatic).toBe(false);
    expect(classifyRemediationAction({ ...SAMPLE_CLUSTER.issues[0], fix_plan: { ...OOM_PLAN, action: null, automatic: false } }).action).toBeNull();

    const { unmount: uNodes } = render(<NodesPage clusterCount={1} />);
    expect(await screen.findByText('ip-10-0-1-12')).toBeInTheDocument();
    uNodes();

    const { unmount: uPods } = render(<PodsPage clusterCount={1} />);
    expect(await screen.findByText('checkout-api-6d9f')).toBeInTheDocument();
    uPods();

    function CacheConsumer() {
      const { data, loading } = useQueryCache<string>('typed-key', async () => 'cached-ok');
      return <div>{loading ? 'loading' : data}</div>;
    }

    render(<CacheConsumer />);
    await waitFor(() => {
      expect(screen.getByText('cached-ok')).toBeInTheDocument();
    });
  });

  it('handles non-2xx AI scan & self-heal errors and partial workload telemetry without crashing', async () => {
    vi.mocked(apiFetch).mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/ai-scan')) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: 'Operator role required for AI scan' }), { status: 403 })
        );
      }
      if (url.includes('/self-heal')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ status: 'SUCCESS', detail: 'Rate limit exceeded on remediation' }),
            { status: 429 }
          )
        );
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
    });

    const partialCluster = {
      ...SAMPLE_CLUSTER,
      issues: [{ pod_name: 'worker-1', namespace: 'payments', status: 'CrashLoopBackOff', restart_count: 3,
        fix_plan: { ...OOM_PLAN, kind: 'crash_loop', action: 'restart', may_not_help: true } }],
      workloads: [{ namespace: '', pod_name: '', ready: undefined as unknown as string, status: '', memory_pct: 10, restart_count: 0, age: '1m' }],
    };

    render(<ClusterDetailModal cluster={partialCluster} onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: /AI Scan & Heal/i }));
    await waitFor(() => {
      expect(screen.getByText('Autonomous AI Scan Failed')).toBeInTheDocument();
      expect(screen.getByText('Operator role required for AI scan')).toBeInTheDocument();
    });

    // Non-2xx self-heal must force status='FAILED' even if error payload contained a misleading status field
    fireEvent.click(screen.getAllByRole('button', { name: /Try a Restart/i })[0]);
    await waitFor(() => {
      expect(screen.getByText(/Fix not sent: HTTP 429/i)).toBeInTheDocument();
      expect(screen.getByText('Rate limit exceeded on remediation')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /All Fleet Workloads/i }));
    const search = screen.getByLabelText('Search workloads');
    fireEvent.change(search, { target: { value: 'payments' } });
    expect(screen.getByText('payments')).toBeInTheDocument();
  });

  it('prevents stale out-of-order useQueryCache responses and supports keyboard Sidebar navigation', async () => {
    let resolveSlowA!: (val: string) => void;
    const slowPromiseA = new Promise<string>((r) => {
      resolveSlowA = r;
    });

    function KeySwitchHarness({ cacheKey }: { cacheKey: string }) {
      const { data } = useQueryCache<string>(
        cacheKey,
        () => (cacheKey === 'key-a' ? slowPromiseA : Promise.resolve('fast-b'))
      );
      return <div data-testid="cache-val">{data ?? 'empty'}</div>;
    }

    const { rerender, unmount } = render(<KeySwitchHarness cacheKey="key-a" />);
    rerender(<KeySwitchHarness cacheKey="key-b" />);

    await waitFor(() => {
      expect(screen.getByTestId('cache-val')).toHaveTextContent('fast-b');
    });

    // Resolve slow key-a AFTER key-b is active; must not overwrite key-b
    resolveSlowA('stale-a');
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByTestId('cache-val')).toHaveTextContent('fast-b');
    unmount();

    // PodsPage preserves true 0 restart count & the Sidebar entry for the 3D Showcase is a link, which the keyboard opens
    vi.mocked(apiFetch).mockImplementation(() =>
      fleetPage([{ pod_name: 'init-job-1', namespace: 'batch', status: 'ImagePullBackOff', restart_count: 0 }]));
    const { unmount: uPods } = render(<PodsPage clusterCount={1} />);
    expect(await screen.findByText('0')).toBeInTheDocument();
    uPods();

    const setActiveTab = vi.fn();
    render(<Sidebar activeTab="overview" setActiveTab={setActiveTab} />);
    const showcaseNav = screen.getByRole('link', { name: '3D Showcase' });
    expect(showcaseNav).toHaveAttribute('href', '/showcase');
    fireEvent.click(showcaseNav); // what Enter does on a link
    expect(setActiveTab).toHaveBeenCalledWith('showcase');

    // FleetHoneycombHeatmap empty state & accessible tile aria-label
    const { rerender: rerenderHoney } = render(
      <FleetHoneycombHeatmap clusters={[]} onSelectCluster={vi.fn()} />
    );
    expect(screen.getByText(/No clusters connected or matching the active filter/i)).toBeInTheDocument();

    rerenderHoney(<FleetHoneycombHeatmap clusters={[SAMPLE_CLUSTER]} onSelectCluster={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'EKS Production (Critical)' })).toBeInTheDocument();
  });
});
