// Issue #75, item 26 part E: usage that wasn't measured shows as "Not measured", never as an invented figure.
import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import HealthMatrix from '../components/HealthMatrix';
import NamespacesPage from '../pages/NamespacesPage';
import { ClusterNamespacesTab } from '../components/cluster-detail/ClusterDetailTabs';
import { formatUsage, withoutRequestsNote, NOT_MEASURED } from '../utils/usage';
import { apiFetch } from '../api/client';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

/** The server's answer: these namespaces, of one cluster. */
const reported = (...namespaces) => vi.mocked(apiFetch).mockImplementation(async () => new Response(JSON.stringify({
  total: namespaces.length, items: namespaces.map((ns) => ({ cluster_id: 'c1', cluster_name: 'c1', ...ns })),
})));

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

  it('the namespaces page invents no usage or requests', async () => {
    reported({ ...UNMEASURED, cpu_request_cores: 0, memory_request_mb: 0 });
    render(<NamespacesPage clusters={[{ cluster_id: 'c1', name: 'c1' }]} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()} />);
    const row = (await screen.findByRole('cell', { name: 'shop' })).closest('tr');
    expect([...row.cells].slice(2).map((c) => c.textContent)).toEqual(['Not measured', 'Not measured']);
    fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
    expect([...row.cells].slice(2).map((c) => c.textContent)).toEqual(['31 without requests', 'Not measured', 'None', 'Not measured', 'None']);
  });

  it('the namespaces page draws how much of the request is used, and nothing where one of the two is missing', async () => {
    reported(MEASURED, UNMEASURED, { ...MEASURED, namespace: 'free', cpu_request_cores: 0 });
    render(<NamespacesPage clusters={[{ cluster_id: 'c1', name: 'c1' }]} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()} />);
    const bars = (name) => [...screen.getByRole('cell', { name }).closest('tr').querySelectorAll('.zq-bar rect')].map((bar) => Math.round(parseFloat(bar.getAttribute('width'))));
    await screen.findByRole('cell', { name: 'web' });
    fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
    expect([bars('web'), bars('shop'), bars('free')]).toEqual([[20, 29], [], [29]]);
  });

  it('the top consumers list only measured namespaces, highest first', async () => {
    const busy = { ...MEASURED, namespace: 'busy', cpu_usage_cores: 1.5 };
    reported(busy, MEASURED, UNMEASURED); // the order the server gives for sort=cpu
    render(<HealthMatrix clusterCount={1} />);
    const names = (await screen.findAllByRole('listitem')).map((el) => el.textContent);
    expect(apiFetch).toHaveBeenLastCalledWith('/api/v1/fleet/namespaces?sort=cpu&limit=4');
    expect(names[0]).toMatch(/^busy /);
    expect(names[1]).toMatch(/^web /);
    expect(screen.queryByText('shop')).toBeNull();
  });

  it('without any measured usage the top consumers say how to get it', async () => {
    reported(UNMEASURED);
    render(<HealthMatrix clusterCount={1} />);
    expect(await screen.findByText(/install it in a cluster/)).toBeInTheDocument();
  });
});
