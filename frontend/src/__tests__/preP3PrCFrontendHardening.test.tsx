import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { createApiClient } from '../api/client';
import { useQueryCache, invalidateQueryCache } from '../hooks/useQueryCache';
import Modal from '../components/Modal';
import AddClusterModal from '../components/AddClusterModal';
import { ClusterDetailBanners } from '../components/cluster-detail/ClusterDetailBanners';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';
import ClusterQuickFix from '../components/ClusterQuickFix';
import AlertsPage from '../pages/AlertsPage';
import IdleCosts from '../components/IdleCosts';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>();
  return {
    ...actual,
    apiFetch: vi.fn(),
  };
});

import { apiFetch } from '../api/client';

const mockedApiFetch = vi.mocked(apiFetch);

describe('Pre-P3 PR C Frontend Hardening & P2 UI Wiring', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    invalidateQueryCache();
  });

  it('C-2b: AddClusterModal sends connection_mode="agent-push", shows one-time token + Helm keys, and polls heartbeat', async () => {
    mockedApiFetch.mockImplementation((input) => {
      const url = String(input);
      if (url === '/api/v1/clusters/discover') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ discovered_clusters: [] }),
        } as Response);
      }
      if (url === '/api/v1/clusters/cluster-agent01/heartbeat-status') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ cluster_id: 'cluster-agent01', heartbeat_received: true }),
        } as Response);
      }
      return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) } as Response);
    });

    const onClose = vi.fn();
    const onSubmit = vi.fn().mockResolvedValue({
      success: true,
      cluster: {
        cluster_id: 'cluster-agent01',
        name: 'Private VNet AKS',
        agent_token: 'zq_live_secret_token_987654',
        connection_mode: 'agent-push',
      },
    });

    render(<AddClusterModal onClose={onClose} onSubmit={onSubmit} onOpenDocs={vi.fn()} />);

    fireEvent.click(screen.getByText('Agent'));
    fireEvent.change(screen.getByPlaceholderText(/Production EKS US-East/i), {
      target: { value: 'Private VNet AKS' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Register and get the token/i }));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Private VNet AKS',
          connection_mode: 'agent-push',
          kubeconfig_content: 'agent-push',
          is_mock: false,
        })
      );
    });

    // Modal must NOT close immediately — must show one-time token, canonical Helm keys, and live heartbeat status
    expect(onClose).not.toHaveBeenCalled();
    expect(await screen.findByTestId('issued-agent-token')).toHaveTextContent('zq_live_secret_token_987654');
    expect(screen.getByText(/--set-string saasUrl=/)).toBeInTheDocument();
    // v4 item 8: the published OCI chart, not a path into a repo checkout
    expect(screen.getByText(/oci:\/\/ghcr\.io\/.+\/charts\/zelqora-agent/)).toBeInTheDocument();
    // v4 item 8, part B: the token is read into a Secret at a hidden prompt, never put on a command line
    const helm = screen.getByTestId('agent-helm-command').textContent || '';
    expect(helm).toContain('--set clusterTokenSecretName=zelqora-agent-token');
    expect(screen.getByTestId('agent-secret-command')).toHaveTextContent('stty -echo');
    for (const id of ['agent-helm-command', 'agent-secret-command', 'agent-cli-command']) {
      expect(screen.getByTestId(id).textContent).not.toContain('zq_live_secret_token_987654');
    }
    expect(screen.getByTestId('agent-cli-command').textContent).not.toContain('--token');
    // Read-only is the default; fixing in chosen namespaces needs valid namespace names first
    expect(screen.getByRole('radio', { name: /Read-only \(recommended\)/ })).toBeChecked();
    expect(helm).toContain('--set rbac.profile=readonly');
    fireEvent.click(screen.getByRole('radio', { name: /Fix issues in chosen namespaces/ }));
    expect(screen.getByTestId('agent-helm-needs-namespaces')).toBeInTheDocument();
    expect(screen.queryByTestId('agent-helm-command')).not.toBeInTheDocument();
    const nsInput = screen.getByLabelText(/Namespaces the agent may fix in/);
    fireEvent.change(nsInput, { target: { value: 'payments, Bad_NS' } });
    expect(screen.getByRole('alert')).toHaveTextContent('Bad_NS');
    expect(screen.queryByTestId('agent-helm-command')).not.toBeInTheDocument();
    fireEvent.change(nsInput, { target: { value: 'payments, web' } });
    expect(screen.getByTestId('agent-helm-command')).toHaveTextContent(
      "--set rbac.profile=remediation-namespaced --set 'rbac.remediationNamespaces={payments,web}'",
    );
    fireEvent.click(screen.getByRole('radio', { name: /Fix issues in any namespace/ }));
    expect(screen.getByTestId('agent-helm-command').textContent).toMatch(/--set rbac\.profile=remediation$/);
    // v5 item 14: a cluster behind a proxy. An address the chart would refuse gives no command.
    const proxy = screen.getByLabelText(/Proxy address/);
    fireEvent.change(proxy, { target: { value: 'proxy.example.com:3128' } });
    expect(screen.getByRole('alert')).toHaveTextContent('The address starts with http://');
    expect(proxy).toHaveAccessibleDescription(/The address starts with http:/);
    expect(screen.queryByTestId('agent-helm-command')).not.toBeInTheDocument();
    expect(screen.getByTestId('agent-helm-needs-proxy')).toBeInTheDocument();
    fireEvent.change(proxy, { target: { value: ' http://proxy.example.com:3128 ' } });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByTestId('agent-helm-command').textContent).toMatch(/ --set-string proxyUrl=http:\/\/proxy\.example\.com:3128$/);
    expect(screen.queryByTestId('agent-proxy-command')).toBeNull();
    // One with a password gets a step of its own, and the password is in no command.
    fireEvent.change(proxy, { target: { value: 'http://me:s3cret@proxy.example.com:3128' } });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(proxy).toHaveAccessibleDescription(/^Step 2 stores this address in the cluster/);
    expect(screen.getByRole('heading', { name: /^2\. Store the proxy’s address/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '3. Install the agent' })).toBeInTheDocument();
    expect(screen.getByTestId('agent-proxy-command').textContent).toContain('create secret generic zelqora-agent-proxy');
    expect(screen.getByTestId('agent-helm-command').textContent).toMatch(/ --set proxyUrlSecretName=zelqora-agent-proxy$/);
    expect(document.body.textContent).not.toContain('s3cret');
    fireEvent.change(proxy, { target: { value: '' } });
    expect(screen.getByTestId('agent-helm-command').textContent).not.toContain('proxy');
    expect(screen.getByRole('heading', { name: '2. Install the agent' })).toBeInTheDocument();
    expect(await screen.findByText(/Connected: the first report arrived/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('C-6 & M-6: client.ts never retries or refreshes on /api/v1/auth/oidc/callback 401 and useQueryCache does not infinite-loop on inline rejecting fetcher', async () => {
    localStorage.setItem('zelqora_token', 'stale-access-jwt');

    const fetchSpy = vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      headers: new Headers({ 'content-type': 'application/json' }),
      json: () => Promise.resolve({ detail: 'Invalid OIDC code' }),
    });

    const client = createApiClient({ fetchImpl: fetchSpy as unknown as typeof fetch });
    const resp = await client.fetch('/api/v1/auth/oidc/callback', {
      method: 'POST',
      body: JSON.stringify({ code: 'c1', state: 's1' }),
    });

    expect(resp.status).toBe(401);
    // Called strictly once — never calls /api/v1/auth/refresh or retries single-use state
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const passedInit = fetchSpy.mock.calls[0][1] as RequestInit;
    const passedHeaders = new Headers(passedInit?.headers || {});
    expect(passedHeaders.has('Authorization')).toBe(false);

    // Inline arrow fetcher rejecting inside useQueryCache runs strictly once (no render loop)
    let callCount = 0;
    function FailingQueryProbe() {
      const { error, loading } = useQueryCache('inline-fail-key', async () => {
        callCount += 1;
        throw new Error('upstream boom');
      });
      return <div>{loading ? 'loading' : error ? 'errored' : 'idle'}</div>;
    }

    render(<FailingQueryProbe />);
    await waitFor(() => {
      expect(screen.getByText('errored')).toBeInTheDocument();
    });
    expect(callCount).toBe(1);
  });

  it('C-7 & H-1: PENDING_APPROVAL renders amber approval banner, ClusterQuickFix blocks fake heal on error/policy, and stacked Modals portal with ascending z-index', async () => {
    const onNavigateApprovals = vi.fn();
    render(
      <ClusterDetailBanners
        cluster={{ name: 'aks-prod', overall_status: 'Warning' }}
        healingLoading={false}
        aiScanResult={null}
        setAiScanResult={vi.fn()}
        remediationHistory={[{ namespace: 'prod', pod_name: 'api-1', action_type: 'restart', status: 'PENDING_APPROVAL' }]}
        fetchRemediationStatus={vi.fn()}
        healingResult={{ status: 'PENDING_APPROVAL', message: 'Action requires admin approval.' }}
        setHealingResult={vi.fn()}
        onNavigateApprovals={onNavigateApprovals}
      />
    );

    expect(screen.getByText('Fix waiting for approval')).toBeInTheDocument();
    expect(screen.queryByText(/Fix not sent/i)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open Approvals' }));
    expect(onNavigateApprovals).toHaveBeenCalledTimes(1);

    // ClusterQuickFix does not fake success on network failure or PENDING_APPROVAL
    mockedApiFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ status: 'PENDING_APPROVAL', message: 'Queued for approval' }),
    } as Response);

    const toastSpy = vi.fn();
    render(
      <ClusterQuickFix
        cluster={{
          cluster_id: 'cls-1',
          name: 'Prod Cluster',
          provider: 'AWS EKS',
          overall_status: 'Critical',
          ready_nodes: 3,
          total_nodes: 3,
          total_pods: 10,
          problematic_pods_count: 1,
          last_checked_at: 'now',
        }}
        issue={{
          pod_name: 'pay-api-1', namespace: 'prod', status: 'CrashLoopBackOff', restart_count: 2,
          fix_plan: {
            kind: 'crash_loop', problem: 'The container keeps crashing on start.', action: 'restart', automatic: true,
            fix: 'Restart the pods.', command: 'kubectl rollout restart deployment/pay-api -n prod',
            needs_approval: false, may_not_help: true,
          },
        }}
        triggerToast={toastSpy}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Try a restart/i }));
    await waitFor(() => {
      expect(screen.getByText('Waiting for approval')).toBeInTheDocument();
    });
    expect(screen.queryByText('Fix sent')).toBeNull();

    // Stacked modals portal directly under document.body with ascending z-index
    render(
      <div id="nested-wrapper">
        <Modal onClose={vi.fn()} title="First Modal">
          <p>First</p>
        </Modal>
        <Modal onClose={vi.fn()} title="Second Modal">
          <p>Second</p>
        </Modal>
      </div>
    );
    const backdrops = screen.getAllByTestId('modal-backdrop');
    expect(backdrops.length).toBe(2);
    expect(backdrops[0].parentElement).toBe(document.body);
    expect(backdrops[1].parentElement).toBe(document.body);
    expect(Number(backdrops[1].style.zIndex)).toBeGreaterThan(Number(backdrops[0].style.zIndex));
  });

  it('H-5, H-7 & H-8: AlertsPage issues inbound webhook tokens, ClusterIssuesTab queries pod observability context, and IdleCosts renders OpenCost + orphaned PVCs', async () => {
    mockedApiFetch.mockImplementation((input, init) => {
      const url = String(input);
      if (url === '/api/v1/integrations/configs' && (!init || !init.method || init.method === 'GET')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ configs: [] }),
        } as Response);
      }
      if (url === '/api/v1/integrations/configs' && init?.method === 'POST') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              id: 'intg-1',
              provider: 'pagerduty',
              name: 'Prod PD',
              webhook_token: 'zq_int_test_token_12345',
            }),
        } as Response);
      }
      if (url.startsWith('/api/v1/clusters/cls-obs/observability-context')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              enabled: true,
              prometheus: { ok: true, window_minutes: 15, cpu_cores_rate: 0.42, memory_working_set_mb: 512, restarts_delta: 3 },
              loki: { ok: true, line_count: 1, lines: ['ERROR OutOfMemory in worker'] },
            }),
        } as Response);
      }
      if (url === '/api/v1/cost-radar') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              total_monthly_waste_usd: 95.0,
              total_leaks_found: 1,
              pricing_source: 'LIVE_CLOUD_PRICING_API',
              last_refreshed_at: '2026-12-08T18:00:00Z',
              rate_catalog: {
                opencost: { label: 'OpenCost / Custom FinOps', cpu_core_usd: 11.5, mem_gb_usd: 1.4, source: 'LIVE_API' },
              },
              leaks: [{
                id: 'leak-pvc-01-01', kind: 'storage', cluster_id: 'aks-1', cluster_name: 'aks-1', namespace: 'data', resource_name: 'stale-pvc-0',
                requested: 50, used: null, monthly_waste_usd: 5.0, recommendation: 'No pod uses it.', kubectl_cleanup_cmd: 'kubectl delete pvc -n data -- stale-pvc-0',
              }],
            }),
        } as Response);
      }
      if (url === '/api/v1/cost-radar/pricing/config') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ live_pricing_enabled: true, opencost_enabled: true, opencost_url: 'https://opencost.test' }),
        } as Response);
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) } as Response);
    });

    // 1. AlertsPage inbound integration token creation
    const { unmount: uAlerts } = render(
      <AlertsPage
        alertPersona="devops_witty"
        setAlertPersona={vi.fn()}
        clusters={[]}
        handleSoundTest={vi.fn()}
        triggerToast={vi.fn()}
        user={{ role: 'admin' }}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Add a tool' }));
    fireEvent.change(screen.getByPlaceholderText('e.g. Prod PagerDuty'), { target: { value: 'Prod PD' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await screen.findByTestId('issued-integration-token')).toHaveTextContent('zq_int_test_token_12345');
    uAlerts();

    // 2. ClusterIssuesTab P2-6 badges + live Prometheus/Loki observability context fetch
    const { unmount: uIssues } = render(
      <ClusterIssuesTab
        cluster={{
          cluster_id: 'cls-obs',
          total_pods: 1,
          issues: [
            {
              pod_name: 'worker-1',
              namespace: 'prod',
              status: 'OOMKilled',
              restart_count: 3,
              deployment_revision: '7',
              configmap_refs: ['worker-cfg'],
            },
          ],
          workloads: [],
        }}
        workloadView="failing"
        setWorkloadView={vi.fn()}
        workloadSearch=""
        setWorkloadSearch={vi.fn()}
        handleSelfHeal={vi.fn()}
      />
    );
    expect(screen.getByText('in prod, 3 restarts, revision 7, uses worker-cfg')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Metrics and logs from Prometheus and Loki/i }));
    expect(await screen.findByText(/memory 512 MB/)).toBeInTheDocument();
    expect(screen.getByText(/ERROR OutOfMemory in worker/i)).toBeInTheDocument();
    uIssues();

    // 3. IdleCosts OpenCost + orphaned PVCs + last_refreshed_at
    render(<IdleCosts clusters={[]} setSelectedCluster={vi.fn()} />);
    expect(await screen.findByText('OpenCost / Custom FinOps')).toBeInTheDocument();
    expect(screen.getByText(/2026-12-08T18:00:00Z/)).toBeInTheDocument();
    expect(screen.getByText('data/stale-pvc-0')).toBeInTheDocument();
  });
});
