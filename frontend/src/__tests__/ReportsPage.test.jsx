// UI item 4: the Reports page has the fleet report, each cluster's figures and the idle costs. It shows measured values
// only, and says when something wasn't measured or couldn't be loaded.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import ReportsPage from '../pages/ReportsPage';
import IdleCosts from '../components/IdleCosts';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const json = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body), text: () => Promise.resolve('# ZELQORA Fleet Report') });
const COSTS = { total_monthly_waste_usd: 0, total_leaks_found: 0, pricing_source: 'CLOUD_LIST_RATES', leaks: [] };
const CLUSTER = {
  cluster_id: 'c-1', cluster_name: 'prod-eu', provider: 'EKS', overall_status: 'Healthy', incident_free_pct: 99.5, health_score: 99,
  incidents_active: 0, incidents_resolved: 2, incidents_unmeasured: 0, mean_time_to_remediation_mttr: '4m 0s', remediations_completed: 1,
  idle_cost_detected_usd: 12.5,
};
const report = (summary = {}, clusters = [CLUSTER]) => ({
  generated_at: '2026-12-25', window_days: 30, methodology: 'From stored incidents.',
  executive_summary: {
    incident_free_pct: 99.5, active_incidents: 0, incidents_resolved: 2, incidents_unmeasured: 0, remediations_completed: 1,
    remediations_failed: 0, remediation_success_rate_pct: 100, mean_time_to_remediation_mttr: '4m 0s', ...summary,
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
    render(<ReportsPage clusterCount={1} />);
    const row = (await screen.findByText('prod-eu')).closest('tr');
    expect(within(row).getByText('99 of 100')).toBeInTheDocument();
    expect(within(row).getByText('99.5%')).toBeInTheDocument();
    expect(within(row).getByText('0 open, 2 resolved')).toBeInTheDocument();
    expect(within(row).getByText('4m 0s')).toBeInTheDocument();
    expect(within(row).getByText('$12.50 a month')).toBeInTheDocument();
    expect(screen.getByText('From stored incidents.')).toBeInTheDocument();
  });

  it('says "Not measured" instead of a figure when nothing was measured, and makes no SLA claim', async () => {
    const none = { incident_free_pct: null, health_score: null, mean_time_to_remediation_mttr: 'N/A', idle_cost_detected_usd: null, incidents_active: 2, incidents_resolved: 0, incidents_unmeasured: 1 };
    serve({
      [REPORT]: () => json(report(
        { incident_free_pct: null, remediation_success_rate_pct: null, mean_time_to_remediation_mttr: 'N/A', active_incidents: 2, incidents_resolved: 0, incidents_unmeasured: 1 },
        [{ ...CLUSTER, ...none }],
      )),
      [COST]: () => json(COSTS),
    });
    const { container } = render(<ReportsPage clusterCount={1} />);
    const row = (await screen.findByText('prod-eu')).closest('tr');
    expect(within(row).getAllByText('Not measured')).toHaveLength(4);
    expect(within(row).getByText('2 open, 0 resolved, 1 without usable times')).toBeInTheDocument();
    expect(screen.getByText('2 open')).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/null|N\/A|SLA verified|100(\.00)?%/i);
  });

  it('labels an offline cluster instead of scoring it', async () => {
    serve({ [REPORT]: () => json(report({}, [{ ...CLUSTER, overall_status: 'Offline', incident_free_pct: null }])), [COST]: () => json(COSTS) });
    render(<ReportsPage clusterCount={1} />);
    const row = (await screen.findByText('prod-eu')).closest('tr');
    expect(within(row).getByText('Offline')).toBeInTheDocument();
    expect(within(row).queryByText('99 of 100')).toBeNull();
  });

  it('shows no cluster figures without a cluster', async () => {
    serve({ [REPORT]: () => json(report({ incident_free_pct: null }, [])), [COST]: () => json(COSTS) });
    render(<ReportsPage clusterCount={0} />);
    expect(await screen.findByText('No cluster is connected, so there is nothing to report yet.')).toBeInTheDocument();
  });

  it('says when it could not be loaded, and loads on request', async () => {
    let up = false;
    serve({ [REPORT]: () => (up ? json(report()) : json({}, false)), [COST]: () => json(COSTS) });
    render(<ReportsPage clusterCount={1} />);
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
    render(<ReportsPage clusterCount={1} triggerToast={toast} />);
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
          id: 'leak-1', resource_name: 'analytics-workload-pool', resource_type: 'Over-Provisioned CPU Allocation', cluster_name: 'aks-analytics',
          monthly_waste_usd: 215.4, recommendation: 'Right-size CPU', kubectl_cleanup_cmd: 'kubectl set resources deployment -n analytics --requests=cpu=1.2',
        }],
      }),
    });
    render(<IdleCosts clusterCount={1} />);
    expect(await screen.findByText('analytics-workload-pool')).toBeInTheDocument();
    expect(screen.getByText(/1 finding, using current prices from your cloud providers/)).toBeInTheDocument();
    expect(screen.getAllByText('Current price, per month')).toHaveLength(3);
    expect(screen.getByText(/--requests=cpu=1\.2/)).toBeInTheDocument();
  });

  it('says which namespaces it could not check because their usage was not measured', async () => {
    serve({
      [COST]: () => json({ ...COSTS, unmeasured_namespaces: [{ cluster_name: 'c1', namespace: 'shop' }, { cluster_name: 'c1', namespace: 'batch' }] }),
    });
    render(<IdleCosts clusterCount={1} />);
    expect(await screen.findByTestId('cost-unmeasured')).toHaveTextContent('2 namespaces not checked');
    expect(screen.queryByText('Nothing idle was found.')).toBeNull();
  });

  it('claims nothing when they could not be loaded', async () => {
    serve({});
    render(<IdleCosts clusterCount={1} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the idle costs.');
    expect(screen.queryByText(/Nothing idle|\$0/)).toBeNull();
  });

  it('offers each role what the server lets it do', async () => {
    serve({ [COST]: () => json(COSTS), 'POST /api/v1/cost-radar/pricing/refresh': () => json(COSTS) });
    const { rerender } = render(<IdleCosts clusterCount={1} user={{ role: 'Viewer' }} />);
    await screen.findByText('Nothing idle was found.');
    expect(screen.queryByRole('button')).toBeNull();
    rerender(<IdleCosts clusterCount={1} user={{ role: 'Operator' }} />);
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
    render(<IdleCosts clusterCount={1} user={{ role: 'Admin' }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Price settings' }));
    const form = await screen.findByRole('form', { name: 'Price settings' });
    fireEvent.change(within(form).getByLabelText('AWS region'), { target: { value: 'eu-west-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save price settings' }));
    expect(await within(form).findByRole('status')).toHaveTextContent('Price settings saved.');
    expect(saved).toEqual([expect.objectContaining({ live_pricing_enabled: true, aws_region: 'eu-west-1', aws_access_key_id: 'AKIA1', aws_secret_access_key: null })]);
  });

  it('has no form to save when the saved price settings could not be loaded', async () => {
    serve({ [COST]: () => json(COSTS) });
    render(<IdleCosts clusterCount={1} user={{ role: 'Admin' }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Price settings' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the price settings.');
    expect(screen.queryByRole('form')).toBeNull();
  });
});
