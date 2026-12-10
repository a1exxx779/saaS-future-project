// Issue #75, item 26 part E: usage that wasn't measured shows as "Not measured", never as an invented figure.
import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import NamespacesView from '../components/NamespacesView';
import HealthMatrix from '../components/HealthMatrix';
import { ClusterNamespacesTab } from '../components/cluster-detail/ClusterDetailTabs';
import { formatUsage, withoutRequestsNote, NOT_MEASURED } from '../utils/usage';

const UNMEASURED = {
  namespace: 'shop',
  pod_count: 3,
  cpu_request_cores: 0.5,
  memory_request_mb: 512,
  cpu_usage_cores: null,
  memory_usage_mb: null,
  pods_without_requests: 1,
};
const MEASURED = { namespace: 'web', pod_count: 2, cpu_request_cores: 2, memory_request_mb: 1024, cpu_usage_cores: 0.4, memory_usage_mb: 300 };

describe('usage formatting', () => {
  it('shows a measured value and says when there is none', () => {
    expect(formatUsage(0.4, 'cores')).toBe('0.4 cores');
    expect(formatUsage(0, 'cores')).toBe('0 cores'); // measured zero is a value, not "not measured"
    expect(formatUsage(null, 'cores')).toBe(NOT_MEASURED);
    expect(formatUsage(undefined, 'MiB')).toBe(NOT_MEASURED);
    expect(withoutRequestsNote(0)).toBe('');
    expect(withoutRequestsNote(2)).toBe(' (2 pods without requests)');
  });
});

describe('namespace views', () => {
  it('the cluster tab shows "Not measured" and the pods without requests', () => {
    render(<ClusterNamespacesTab namespaces={[UNMEASURED]} />);
    expect(screen.getByText(/Not measured \/ 0.5 requested \(1 pod without requests\)/)).toBeInTheDocument();
    expect(screen.getByText(/Not measured \/ 512 MB requested/)).toBeInTheDocument();
  });

  it('the namespaces page invents no usage or requests', () => {
    render(<NamespacesView clusters={[{ name: 'c1', namespaces: [{ ...UNMEASURED, cpu_request_cores: 0, memory_request_mb: 0 }] }]} />);
    expect(screen.getAllByText('Not measured')).toHaveLength(2);
    expect(screen.queryByText(/0\.1 Cores/)).toBeNull();
    expect(screen.queryByText(/256 MiB/)).toBeNull();
    expect(screen.getByText(/Requested: 0 Cores/)).toBeInTheDocument();
  });

  it('the top consumers list only measured namespaces, highest first', () => {
    const busy = { ...MEASURED, namespace: 'busy', cpu_usage_cores: 1.5 };
    render(<HealthMatrix clusters={[{ name: 'c1', namespaces: [UNMEASURED, MEASURED, busy] }]} />);
    const names = screen.getAllByText(/-workloads/).map((el) => el.textContent);
    expect(names[0]).toMatch(/^busy-workloads/);
    expect(names[1]).toMatch(/^web-workloads/);
    expect(screen.queryByText(/shop-workloads/)).toBeNull();
  });

  it('without any measured usage the top consumers say how to get it', () => {
    render(<HealthMatrix clusters={[{ name: 'c1', namespaces: [UNMEASURED] }]} />);
    expect(screen.getByText(/install it in a cluster/)).toBeInTheDocument();
  });
});
