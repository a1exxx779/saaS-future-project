import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import AddClusterModal from '../components/AddClusterModal';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '../api/client';

const ok = (body) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });

function serverWith(kubeconfigClusters) {
  apiFetch.mockImplementation((input) => {
    const url = String(input);
    if (url === '/api/v1/clusters/connection-options') return ok({ kubeconfig_clusters: kubeconfigClusters });
    if (url === '/api/v1/clusters/discover') return ok({ discovered_clusters: [] });
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) });
  });
}

const calledUrls = () => apiFetch.mock.calls.map(([url]) => String(url));

// Issue #75, item 27: on the hosted service the agent is the only way to connect a real cluster.
describe('Add Cluster onboarding: agent first, kubeconfig only where the server allows it', () => {
  beforeEach(() => vi.clearAllMocks());

  it('offers the agent and the demo sandbox only when kubeconfig clusters are off', async () => {
    serverWith(false);
    render(<AddClusterModal onClose={vi.fn()} onSubmit={vi.fn()} onOpenDocs={vi.fn()} />);
    await waitFor(() => expect(calledUrls()).toContain('/api/v1/clusters/connection-options'));
    // The agent tab is open from the start.
    expect(screen.getByRole('button', { name: /Register & Issue Agent Token/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Outbound Agent' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Demo Sandbox' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Direct Kubeconfig' })).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Kubeconfig YAML/i)).not.toBeInTheDocument();
    // Nothing asks the server to read its own kubeconfig.
    expect(calledUrls()).not.toContain('/api/v1/clusters/discover');
  });

  it('also offers the kubeconfig option where the server allows it, still opening on the agent', async () => {
    serverWith(true);
    render(<AddClusterModal onClose={vi.fn()} onSubmit={vi.fn()} onOpenDocs={vi.fn()} />);
    expect(await screen.findByRole('button', { name: 'Direct Kubeconfig' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Register & Issue Agent Token/i })).toBeInTheDocument();
    await waitFor(() => expect(calledUrls()).toContain('/api/v1/clusters/discover'));
  });

  it('hides the kubeconfig option when the server can not be asked', async () => {
    apiFetch.mockImplementation(() => Promise.reject(new Error('offline')));
    render(<AddClusterModal onClose={vi.fn()} onSubmit={vi.fn()} onOpenDocs={vi.fn()} />);
    await waitFor(() => expect(calledUrls()).toContain('/api/v1/clusters/connection-options'));
    expect(screen.queryByRole('button', { name: 'Direct Kubeconfig' })).not.toBeInTheDocument();
  });
});
