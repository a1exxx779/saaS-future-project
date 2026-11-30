import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ShowcasePage from '../pages/ShowcasePage';
import NodesPage from '../pages/NodesPage';
import PodsPage from '../pages/PodsPage';
import ClusterDetailModal from '../components/ClusterDetailModal';
import { classifyRemediationAction } from '../utils/remediationClassifier';
import { useQueryCache, invalidateQueryCache } from '../hooks/useQueryCache';
import type { ClusterOverview } from '../types/api';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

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
    expect(screen.getByText(/checkout 🔴 \(AFFECTED\)/i)).toBeInTheDocument();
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
    expect(classifyRemediationAction(null).action).toBe('restart');

    const { unmount: uNodes } = render(<NodesPage clusters={[SAMPLE_CLUSTER]} />);
    expect(screen.getByText('ip-10-0-1-12')).toBeInTheDocument();
    uNodes();

    const { unmount: uPods } = render(<PodsPage clusters={[SAMPLE_CLUSTER]} />);
    expect(screen.getByText('checkout-api-6d9f')).toBeInTheDocument();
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
});
