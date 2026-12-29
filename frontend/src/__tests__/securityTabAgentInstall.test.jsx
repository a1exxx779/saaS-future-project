import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ClusterDetailModal from '../components/ClusterDetailModal';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '../api/client';

const json = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));

const KUBECONFIG_CLUSTER = {
  cluster_id: 'cluster-kc01',
  name: "eu prod's",
  provider: 'EKS',
  overall_status: 'Unreachable',
  total_nodes: 0,
  ready_nodes: 0,
  total_pods: 0,
  problematic_pods_count: 1,
  connection_mode: 'direct',
  is_mock: false,
  nodes: [],
  namespaces: [],
  issues: [],
};

function server({ rotateStatus = 200 } = {}) {
  apiFetch.mockImplementation((input) => {
    const url = String(input);
    if (url === '/api/v1/system/status') return json({ version: '1.14.1', ready: true });
    if (url.endsWith('/token/rotate')) {
      return rotateStatus === 200
        ? json({ cluster_id: 'cluster-kc01', token_prefix: 'zq_live_new...', agent_token: 'zq_live_new_secret', is_revoked: false })
        : json({ detail: 'Insufficient role' }, rotateStatus);
    }
    if (url.endsWith('/token')) return json({ cluster_id: 'cluster-kc01', token_prefix: 'zq_live_old...', is_revoked: false });
    return json([]);
  });
}

async function openSecurityTab() {
  render(<ClusterDetailModal user={{ id: 'u1', email: 'a@example.com', role: 'admin' }} cluster={KUBECONFIG_CLUSTER} onClose={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Agent and token' }));
  return screen.findByTestId('security-agent-install');
}

// Issue #75, item 28: the Security tab is where a kubeconfig cluster switches to the agent, so its commands must work.
describe('Security tab: installing the agent for an existing cluster', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
  });

  it('shows complete install commands: server URL, this cluster, the token at a hidden prompt', async () => {
    server();
    await openSecurityTab();
    const helm = screen.getByTestId('security-agent-helm-command').textContent;
    const cli = screen.getByTestId('security-agent-cli-command').textContent;
    const secret = screen.getByTestId('security-agent-secret-command').textContent;
    expect(helm).toContain(`--set-string saasUrl=${window.location.origin}`);
    expect(helm).toContain('--set-string clusterId=cluster-kc01');
    expect(helm).toContain("--set-string 'clusterName=eu prod'\\''s'");
    expect(helm).toContain('--set clusterTokenSecretName=zelqora-agent-token');
    await waitFor(() => expect(screen.getByTestId('security-agent-helm-command').textContent).toContain('--version 1.14.1'));
    expect(cli).toContain(`--url ${window.location.origin}`);
    expect(cli).toContain('--cluster-id cluster-kc01');
    expect(cli).toContain('read -r CLUSTER_TOKEN');
    expect(secret).toContain('stty -echo');
    // They name what a token starts with (to check the answer), never one or a part of one.
    for (const cmd of [helm, cli, secret]) expect(cmd).not.toMatch(/--token|zq_live_[\w-]/);
  });

  it('says why a rotation failed instead of doing nothing', async () => {
    server({ rotateStatus: 403 });
    await openSecurityTab();
    fireEvent.click(screen.getByRole('button', { name: 'Replace the token' }));
    expect(await screen.findByTestId('rotate-token-error')).toHaveTextContent(/Only an admin can replace the agent token/);
  });

  it('shows the new token once an admin rotates it', async () => {
    server();
    await openSecurityTab();
    fireEvent.click(screen.getByRole('button', { name: 'Replace the token' }));
    expect(await screen.findByText('zq_live_new_secret')).toBeInTheDocument();
    expect(screen.queryByTestId('rotate-token-error')).not.toBeInTheDocument();
  });
});
