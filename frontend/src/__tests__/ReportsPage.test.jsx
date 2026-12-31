// UI item 4: the Reports page has the fleet report, each cluster's figures and the idle costs. It shows measured values
// only, and says when something wasn't measured or couldn't be loaded.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import ReportsPage from '../pages/ReportsPage';
import CostsPage from '../pages/CostsPage';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const json = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body), text: () => Promise.resolve('# ZELQORA Fleet Report') });
const COSTS = { total_monthly_waste_usd: 0, total_leaks_found: 0, pricing_source: 'CLOUD_LIST_RATES', measured_namespaces: 3, leaks: [] };
const FLEET = { clusters: [{ id: 'c-1', cluster_id: 'c-1', name: 'prod-eu', cluster_name: 'prod-eu', is_mock: false }], setSelectedCluster: () => {} };
const CLUSTER = {
  cluster_id: 'c-1', cluster_name: 'prod-eu', provider: 'EKS', overall_status: 'Healthy', incident_free_pct: 99.5, health_score: 99,
  incidents_active: 0, incidents_resolved: 2, incidents_unmeasured: 0, mean_time_to_recover_seconds: 240, remediations_completed: 1,
  remediations_failed: 0, idle_cost_detected_usd: 12.5, idle_cost_measured: true, idle_cost_unmeasured_namespaces: 0,
};
const report = (summary = {}, clusters = [CLUSTER]) => ({
  generated_at: '2026-12-25', window_days: 30, methodology: 'From stored incidents.',
  executive_summary: {
    incident_free_pct: 99.5, active_incidents: 0, incidents_resolved: 2, incidents_unmeasured: 0, remediations_completed: 1,
    remediations_failed: 0, remediation_success_rate_pct: 100, mean_time_to_recover_seconds: 240, ...summary,
  },
  clusters_breakdown: clusters,
});
const serve = (answers) => apiFetch.mockImplementation((url, options = {}) => {
  const key = `${options.method || 'GET'} ${String(url).split('?')[0]}`;
  return answers[key] ? answers[key](options) : json({}, false);
});
const REPORT = 'GET /api/v1/reports/fleet-summary';
const COST = 'GET /api/v1/cost-radar';
const PRICES = '/api/v1/cost-radar/pricing/config';

beforeEach(() => vi.clearAllMocks());

describe('the fleet report', () => {
  it('shows the measured figures of the fleet and of each cluster', async () => {
    serve({ [REPORT]: () => json(report()), [COST]: () => json(COSTS) });
    render(<ReportsPage {...FLEET} />);
    const row = (await screen.findByText('prod-eu')).closest('tr');
    expect(within(row).getByText('99 of 100')).toBeInTheDocument();
    expect(within(row).getByText('99.5%')).toBeInTheDocument();
    expect(within(row).getByText('0 open, 2 resolved')).toBeInTheDocument();
    expect(within(row).getByText('4 min')).toBeInTheDocument();
    expect(within(row).getByText('1 worked, 0 failed')).toBeInTheDocument();
    expect(within(row).getByText('$12.50 a month')).toBeInTheDocument();
    expect(screen.getByText('From stored incidents.')).toBeInTheDocument();
  });

  it('shows the score in the colour the cluster has on the other pages', async () => {
    serve({ [REPORT]: () => json(report({}, [{ ...CLUSTER, health_score: 92 }])), [COST]: () => json(COSTS) });
    const crashing = { ...FLEET.clusters[0], overall_status: 'Warning', problematic_pods_count: 1, critical_pods_count: 1, ready_nodes: 2, total_nodes: 2 };
    render(<ReportsPage {...FLEET} clusters={[crashing]} />);
    expect((await screen.findByText('92 of 100')).className).toContain('badge-critical');
  });

  it('says "Not measured" instead of a figure when nothing was measured, and makes no SLA claim', async () => {
    const none = { incident_free_pct: null, health_score: null, mean_time_to_recover_seconds: null, idle_cost_detected_usd: 0, idle_cost_measured: false, incidents_active: 2, incidents_resolved: 0, incidents_unmeasured: 1 };
    serve({
      [REPORT]: () => json(report(
        { incident_free_pct: null, remediation_success_rate_pct: null, mean_time_to_recover_seconds: null, active_incidents: 2, incidents_resolved: 0, incidents_unmeasured: 1 },
        [{ ...CLUSTER, ...none }],
      )),
      [COST]: () => json(COSTS),
    });
    const { container } = render(<ReportsPage {...FLEET} />);
    const row = (await screen.findByText('prod-eu')).closest('tr');
    expect(within(row).getAllByText('Not measured')).toHaveLength(3);
    expect(within(row).getByText('No data')).toBeInTheDocument();
    expect(within(row).getByText('2 open, 0 resolved')).toBeInTheDocument();
    expect(within(row).getByText('1 without usable times')).toBeInTheDocument();
    expect(screen.getByText('2 open')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/null|N\/A|SLA verified|100(\.00)?%/i);
    expect(row.textContent).not.toMatch(/\$0/);
  });

  it('labels an offline cluster instead of scoring it', async () => {
    serve({ [REPORT]: () => json(report({}, [{ ...CLUSTER, overall_status: 'Offline', incident_free_pct: null }])), [COST]: () => json(COSTS) });
    render(<ReportsPage {...FLEET} />);
    const row = (await screen.findByText('prod-eu')).closest('tr');
    expect(within(row).getByText('Offline')).toBeInTheDocument();
    expect(within(row).queryByText('99 of 100')).toBeNull();
  });

  it('shows no cluster figures without a cluster', async () => {
    serve({ [REPORT]: () => json(report({ incident_free_pct: null }, [])), [COST]: () => json(COSTS) });
    render(<ReportsPage {...FLEET} />);
    expect(await screen.findByText('No cluster is connected, so there is nothing to report yet.')).toBeInTheDocument();
  });

  it('puts the cluster with the least incident-free time first, and those without a figure last', async () => {
    const other = (cluster_name, figures) => ({ ...CLUSTER, cluster_id: cluster_name, cluster_name, ...figures });
    serve({
      [REPORT]: () => json(report({}, [CLUSTER, other('silent', { incident_free_pct: null }), other('busy', { incident_free_pct: 80, idle_cost_detected_usd: 99 })])),
      [COST]: () => json(COSTS),
    });
    render(<ReportsPage {...FLEET} />);
    await screen.findByText('prod-eu');
    const names = () => within(screen.getByRole('region', { name: 'Clusters compared' })).getAllByRole('row').slice(1).map((r) => r.querySelector('td').textContent);
    expect(names()).toEqual(['busy', 'prod-eu', 'silent']);
    fireEvent.click(screen.getByRole('button', { name: /Cluster$/ }));
    expect(names()).toEqual(['busy', 'prod-eu', 'silent'].sort());
  });

  it('says when it could not be loaded, and loads on request', async () => {
    let up = false;
    serve({ [REPORT]: () => (up ? json(report()) : json({}, false)), [COST]: () => json(COSTS) });
    render(<ReportsPage {...FLEET} />);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Couldn’t load the report.');
    expect(screen.getByRole('button', { name: 'Download' })).toBeDisabled();
    up = true;
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('prod-eu')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();

    up = false;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('What is shown may be out of date.');
    expect(screen.getByText('prod-eu')).toBeInTheDocument();
  });

  it('copies the report as Markdown, and says when the browser refuses', async () => {
    const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('denied'));
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const toast = vi.fn();
    serve({ [REPORT]: () => json(report()), [COST]: () => json(COSTS) });
    render(<ReportsPage {...FLEET} triggerToast={toast} />);
    await screen.findByText('prod-eu');
    fireEvent.click(screen.getByRole('button', { name: 'Copy as Markdown' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Copied' }));
    expect(writeText).toHaveBeenCalledWith('# ZELQORA Fleet Report');
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringMatching(/didn't allow copying/), 'error'));
  });
});

describe('the idle costs', () => {
  it('shows where the prices come from, each provider rate and what was found', async () => {
    const rate = (label) => ({ label, cpu_core_usd: 26.28, mem_gb_usd: 2.19, source: 'LIVE_API' });
    serve({
      [COST]: () => json({
        total_monthly_waste_usd: 215.4, total_leaks_found: 1, pricing_source: 'LIVE_CLOUD_PRICING_API',
        rate_catalog: { aws: rate('AWS EKS'), aks: rate('Azure AKS'), gke: rate('Google GKE') },
        leaks: [{
          id: 'leak-1', kind: 'cpu', cluster_id: 'c-1', cluster_name: 'prod-eu', namespace: 'analytics', resource_name: 'analytics-workload-pool', requested: 9, used: 0.8,
          monthly_waste_usd: 215.4, recommendation: 'Lower the CPU requests.', kubectl_cleanup_cmd: 'kubectl top pods -n analytics --sort-by=cpu',
        }],
      }),
    });
    render(<CostsPage {...FLEET} />);
    const row = (await screen.findByText('analytics')).closest('tr');
    expect(within(row).getByText('Unused CPU')).toBeInTheDocument();
    expect(within(row).getByText('0.8 of 9 cores')).toBeInTheDocument();
    expect(within(row).getByText('$215.40 a month')).toBeInTheDocument();
    expect(within(row).getByText('kubectl top pods -n analytics --sort-by=cpu')).toBeInTheDocument();
    expect(screen.queryByText(/workload-pool/)).toBeNull(); // no such workload exists: the finding is for the namespace
    expect(screen.getByText('1 finding')).toBeInTheDocument();
    expect(screen.getByText(/These are current prices from your cloud providers/)).toBeInTheDocument();
    expect(screen.getAllByText(/\$26\.28 per CPU core, \$2\.19 per GiB of memory \(current price\)/)).toHaveLength(3);
  });

  it('says how much of the estimate is from demo data, and names a storage claim', async () => {
    const leak = (id, cluster_id, monthly_waste_usd) => ({
      id, cluster_id, cluster_name: cluster_id, monthly_waste_usd, kind: 'storage', namespace: 'data', resource_name: `old-${id}`, requested: 50, used: null,
      recommendation: 'Check that nobody needs it first.', kubectl_cleanup_cmd: `kubectl delete pvc -n data -- old-${id}`,
    });
    serve({ [COST]: () => json({ ...COSTS, total_monthly_waste_usd: 12, total_leaks_found: 2, leaks: [leak('a', 'c-1', 4), leak('b', 'demo', 8)] }) });
    render(<CostsPage {...FLEET} clusters={[...FLEET.clusters, { id: 'demo', cluster_id: 'demo', name: 'demo', cluster_name: 'demo', is_mock: true }]} />);
    const row = (await screen.findByText('data/old-b')).closest('tr');
    expect(within(row).getByText('50 GiB')).toBeInTheDocument();
    expect(within(row).getByText('Demo data')).toBeInTheDocument();
    expect(screen.getByText('2 findings, $8.00 of it from demo data')).toBeInTheDocument();
  });

  it('says which namespaces it could not check because their usage was not measured', async () => {
    serve({
      [COST]: () => json({ ...COSTS, measured_namespaces: 0, unmeasured_namespaces: [{ cluster_name: 'c1', namespace: 'shop' }, { cluster_name: 'c1', namespace: 'batch' }] }),
    });
    render(<CostsPage {...FLEET} />);
    expect(await screen.findByTestId('cost-unmeasured')).toHaveTextContent('2 namespaces not checked');
    expect(screen.queryByText('Nothing idle was found.')).toBeNull();
    expect(screen.getByText('Not measured')).toBeInTheDocument();
    expect(screen.queryByText(/\$0/)).toBeNull();
  });

  it('claims nothing when they could not be loaded', async () => {
    serve({});
    render(<CostsPage {...FLEET} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the idle costs.');
    expect(screen.queryByText(/Nothing idle|\$0/)).toBeNull();
  });

  it('offers each role what the server lets it do', async () => {
    serve({ [COST]: () => json(COSTS), 'POST /api/v1/cost-radar/pricing/refresh': () => json(COSTS) });
    const { rerender } = render(<CostsPage {...FLEET} user={{ role: 'Viewer' }} />);
    await screen.findByText('Nothing idle was found.');
    expect(within(screen.getByRole('region', { name: 'Idle costs' })).queryByRole('button')).toBeNull();
    rerender(<CostsPage {...FLEET} user={{ role: 'Operator' }} />);
    expect(screen.queryByRole('button', { name: 'Price settings' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh prices' }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/cost-radar/pricing/refresh', { method: 'POST' }));
  });

  it("lets an admin change the prices' sources, and keeps a masked secret", async () => {
    const saved = [];
    serve({
      [COST]: () => json(COSTS),
      [`GET ${PRICES}`]: () => json({ live_pricing_enabled: true, aws_access_key_id: 'AKIA1', masked_aws_secret_key: 'abc...xyz' }),
      [`PUT ${PRICES}`]: ({ body }) => { saved.push(JSON.parse(body)); return json({}); },
    });
    render(<CostsPage {...FLEET} user={{ role: 'Admin' }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Price settings' }));
    const form = await screen.findByRole('form', { name: 'Price settings' });
    fireEvent.change(within(form).getByLabelText('AWS region'), { target: { value: 'eu-west-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save price settings' }));
    expect(await within(form).findByRole('status')).toHaveTextContent('Price settings saved.');
    expect(saved).toEqual([expect.objectContaining({ live_pricing_enabled: true, aws_region: 'eu-west-1', aws_access_key_id: 'AKIA1', aws_secret_access_key: null })]);
  });

  it('has no form to save when the saved price settings could not be loaded', async () => {
    serve({ [COST]: () => json(COSTS) });
    render(<CostsPage {...FLEET} user={{ role: 'Admin' }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Price settings' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the price settings.');
    expect(screen.queryByRole('form')).toBeNull();
  });
});
