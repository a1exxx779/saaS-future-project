import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import RestartImpactNote from '../components/RestartImpactNote';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';
import { inferDeploymentName } from '../utils/deploymentName';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

const single = {
  level: 'interruption_possible',
  deployment: 'payment-api',
  namespace: 'prod',
  replicas: 1,
  ready_replicas: 1,
  strategy: 'RollingUpdate',
  summary: 'Only 1 copy is ready.',
};

describe('RestartImpactNote', () => {
  it.each([
    ['no_interruption_expected', 'No interruption expected'],
    ['interruption_possible', 'Brief interruption possible'],
    ['interruption_expected', 'Brief outage expected'],
    ['already_down', 'App is already down'],
    ['unknown', 'Impact unknown'],
    ['something_new', 'Impact unknown'],
  ])('labels %s', (level, label) => {
    render(<RestartImpactNote impact={{ ...single, level }} />);
    expect(screen.getByRole('note')).toHaveTextContent(label);
    expect(screen.getByRole('note')).toHaveTextContent('Only 1 copy is ready.');
  });

  it('renders nothing without an impact', () => {
    const { container } = render(<RestartImpactNote impact={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('inferDeploymentName matches the backend rule', () => {
  // Same cases as backend/tests/test_pre_p3_pr_g_push_agent.py and test_two_way_remediation.py.
  it.each([
    ['payment-api-7b89f5d69-x92kl', 'payment-api'],
    ['payment-processor-7b89f5d69-x92kl', 'payment-processor'],
    ['web-7f8d9b4c5d-abcde', 'web'],
    ['web-abcde', 'web'],
    ['db-0', 'db'],
    ['auth-service-0', 'auth-service'],
    ['standalone', 'standalone'],
    ['coredns', 'coredns'],
  ])('%s -> %s', (pod, dep) => {
    expect(inferDeploymentName(pod)).toBe(dep);
  });
});

describe('ClusterIssuesTab', () => {
  const baseProps = {
    workloadView: 'failing',
    setWorkloadView: vi.fn(),
    workloadSearch: '',
    setWorkloadSearch: vi.fn(),
    copiedCmd: null,
    handleCopyCmd: vi.fn(),
    handleSelfHeal: vi.fn(),
  };
  const issue = {
    pod_name: 'payment-api-7b89f5d69-x92kl',
    namespace: 'prod',
    status: 'CrashLoopBackOff',
    restart_count: 3,
    restart_impact: single,
    fix_plan: {
      kind: 'crash_loop', problem: 'The container keeps crashing on start.', action: 'restart', automatic: true,
      fix: 'Restart the pods.', command: 'kubectl rollout restart deployment/payment-api -n prod',
      needs_approval: false, may_not_help: true,
    },
  };

  it('shows the restart impact next to the heal button', () => {
    render(<ClusterIssuesTab {...baseProps} cluster={{ cluster_id: 'c1', is_mock: false, issues: [issue] }} />);
    expect(screen.getByRole('note', { name: /Restart impact/ })).toHaveTextContent('Brief interruption possible');
  });

  it('shows no made-up pods for a demo cluster', () => {
    const { container } = render(<ClusterIssuesTab {...baseProps} workloadView="all" cluster={{ cluster_id: 'demo', is_mock: true, total_pods: 34, issues: [], workloads: [] }} />);
    expect(screen.getByText('The demo data has no list of pods.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'All workloads (0)' })).toBeInTheDocument();
    expect(container.querySelector('table')).toBeNull();
  });

  it('says when no pod matches the search, or none was reported', () => {
    const pods = { cluster_id: 'c1', issues: [], workloads: [{ namespace: 'shop', pod_name: 'web-1', ready: '1/1', status: 'Running', restart_count: 0 }] };
    const { rerender } = render(<ClusterIssuesTab {...baseProps} workloadView="all" workloadSearch="nope" cluster={pods} />);
    expect(screen.getByText('No pods match “nope”.')).toBeInTheDocument();
    rerender(<ClusterIssuesTab {...baseProps} workloadView="all" cluster={pods} />);
    expect(screen.getByText('web-1')).toBeInTheDocument();
    rerender(<ClusterIssuesTab {...baseProps} workloadView="all" cluster={{ ...pods, workloads: [] }} />);
    expect(screen.getByText('The last report has no list of pods.')).toBeInTheDocument();
  });

  it('offers the list of all pods only when there is one', () => {
    const setWorkloadView = vi.fn();
    const healthy = { cluster_id: 'c1', issues: [], workloads: [{ namespace: 'shop', pod_name: 'web-1' }] };
    const { rerender } = render(<ClusterIssuesTab {...baseProps} setWorkloadView={setWorkloadView} cluster={healthy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Show all pods (1)' }));
    expect(setWorkloadView).toHaveBeenCalledWith('all');
    rerender(<ClusterIssuesTab {...baseProps} cluster={{ ...healthy, workloads: [] }} />);
    expect(screen.queryByRole('button', { name: /Show all pods/ })).toBeNull();
  });

  it('shows no invented numbers or sample pods for a real cluster', () => {
    render(
      <ClusterIssuesTab
        {...baseProps}
        workloadView="all"
        cluster={{ cluster_id: 'c1', is_mock: undefined, issues: [{ ...issue, restart_count: undefined }], workloads: [] }}
      />,
    );
    expect(screen.queryByText('redis-cache-master-0')).not.toBeInTheDocument(); // demo sample list
    expect(screen.queryByText('98%')).not.toBeInTheDocument();
    expect(screen.queryByText('78%')).not.toBeInTheDocument();
    expect(screen.queryByText('12')).not.toBeInTheDocument(); // old default restart count
  });
});
