import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw, Settings } from 'lucide-react';
import { apiFetch } from '../api/client';
import { usd } from '../utils/money';
import type { UserResponse } from '../types/api';

const PricingSettings = lazy(() => import('./PricingSettings'));

interface ProviderRate {
  label: string;
  cpu_core_usd: number;
  mem_gb_usd: number;
  source: string;
}

interface CostLeak {
  id: string;
  resource_name: string;
  resource_type: string;
  cluster_name: string;
  monthly_waste_usd: number;
  recommendation: string;
  kubectl_cleanup_cmd: string;
}

interface OrphanedPvc {
  cluster_name: string;
  namespace: string;
  name: string;
  capacity_gb: number;
  monthly_waste_usd: number;
}

interface CostReport {
  total_monthly_waste_usd: number;
  total_leaks_found: number;
  pricing_source?: string;
  last_refreshed_at?: string | null;
  rate_catalog?: Record<string, ProviderRate>;
  orphaned_pvcs?: OrphanedPvc[];
  unmeasured_namespaces?: unknown[];
  leaks?: CostLeak[];
}

export interface IdleCostsProps {
  clusterCount: number;
  user?: Pick<UserResponse, 'role'> | null;
}

const PRICE_SOURCES: Record<string, string> = {
  LIVE_CLOUD_PRICING_API: 'current prices from your cloud providers',
  CLOUD_LIST_RATES: 'typical list prices',
};
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What unused CPU, memory and storage costs, estimated from what the agents report, and what to do about it. */
export default function IdleCosts({ clusterCount, user = null }: IdleCostsProps) {
  const role = (user?.role || '').toLowerCase();
  const isAdmin = role === 'admin';
  const [report, setReport] = useState<CostReport | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [showSettings, setShowSettings] = useState(false);
  const newest = useRef(0);

  const load = useCallback(async (refreshPrices = false) => {
    const id = ++newest.current;
    setLoading(true);
    try {
      const res = await (refreshPrices
        ? apiFetch('/api/v1/cost-radar/pricing/refresh', { method: 'POST' })
        : apiFetch('/api/v1/cost-radar'));
      const data: CostReport | null = res.ok ? await res.json() : null;
      if (id !== newest.current) return;
      if (data) setReport(data);
      setError(data ? '' : refreshPrices ? 'Couldn’t refresh the prices.' : 'Couldn’t load the idle costs.');
    } catch {
      if (id === newest.current) setError(refreshPrices ? 'Couldn’t refresh the prices.' : 'Couldn’t load the idle costs.');
    } finally {
      if (id === newest.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    return () => { newest.current += 1; };
  }, [load, clusterCount]);

  const leaks = report?.leaks || [];
  const pvcs = report?.orphaned_pvcs || [];
  const unmeasured = report?.unmeasured_namespaces?.length || 0;
  const rates = ['opencost', 'aws', 'aks', 'gke']
    .map((key) => report?.rate_catalog?.[key])
    .filter((rate): rate is ProviderRate => Boolean(rate?.label));

  return (
    <section className="zq-page-card" aria-labelledby="idle-costs-title">
      <div className="zq-between zq-section-head">
        <div>
          <h3 id="idle-costs-title" className="zq-page-title">Idle costs</h3>
          <p className="zq-section-note">An estimate of what CPU, memory and storage that nothing uses costs each month</p>
        </div>
        <div className="zq-row-wrap">
          {isAdmin && (
            <button type="button" className="btn btn-secondary" aria-expanded={showSettings} onClick={() => setShowSettings(!showSettings)}>
              <Settings size={15} aria-hidden="true" /> Price settings
            </button>
          )}
          {(isAdmin || role === 'operator') && (
            <button type="button" className="btn btn-secondary" onClick={() => load(true)} disabled={loading}>
              <RefreshCw size={15} className={loading ? 'spin' : ''} aria-hidden="true" /> Refresh prices
            </button>
          )}
        </div>
      </div>

      {showSettings && <Suspense fallback={null}><PricingSettings onSaved={() => load()} /></Suspense>}

      {error && (
        <div className="zq-approvals-error" role="alert">
          <span>{error}{report && ' What is shown may be out of date.'}</span>
          <button type="button" className="btn btn-secondary" onClick={() => load()} disabled={loading}>Try again</button>
        </div>
      )}
      {!report && loading && <p className="zq-empty-cell" role="status">Loading the idle costs…</p>}

      {report && (
        <>
          <div className="zq-tiles">
            <div className="zq-tile">
              <div className="zq-tile-title">Estimated idle cost</div>
              <div className="zq-tile-value">{usd(report.total_monthly_waste_usd)} a month</div>
              <div className="zq-tile-note">
                {count(report.total_leaks_found, 'finding', 'findings')}, using {PRICE_SOURCES[report.pricing_source || ''] || 'list prices'}
                {report.last_refreshed_at && ` of ${report.last_refreshed_at}`}
              </div>
            </div>
            {rates.map((rate) => (
              <div key={rate.label} className="zq-tile">
                <div className="zq-tile-title">{rate.label}</div>
                <div className="zq-tile-rate">{usd(rate.cpu_core_usd)} per CPU core, {usd(rate.mem_gb_usd)} per GiB</div>
                <div className="zq-tile-note">{rate.source === 'LIVE_API' ? 'Current price' : 'List price'}, per month</div>
              </div>
            ))}
          </div>

          {unmeasured > 0 && (
            <div className="zq-banner zq-banner--info" data-testid="cost-unmeasured">
              {count(unmeasured, 'namespace', 'namespaces')} not checked for unused CPU and memory: their usage isn&apos;t
              measured. Install metrics-server in the cluster to include them.
            </div>
          )}

          {pvcs.length > 0 && (
            <div className="zq-banner zq-banner--warning">
              <strong>Storage no pod uses ({pvcs.length})</strong>
              <ul className="zq-banner__list">
                {pvcs.map((pvc) => (
                  <li key={`${pvc.cluster_name}/${pvc.namespace}/${pvc.name}`}>
                    {pvc.cluster_name}: {pvc.namespace}/{pvc.name}, {pvc.capacity_gb} GiB, {usd(pvc.monthly_waste_usd)} a month
                  </li>
                ))}
              </ul>
            </div>
          )}

          <table className="data-table zq-stack-table">
            <thead>
              <tr>
                <th>Finding</th>
                <th>Cluster</th>
                <th>Estimated cost</th>
                <th>What to do</th>
              </tr>
            </thead>
            <tbody>
              {leaks.length === 0 && (
                <tr>
                  <td colSpan={4} className="zq-empty-cell">
                    {unmeasured > 0 ? 'Nothing idle was found in what could be measured.' : 'Nothing idle was found.'}
                  </td>
                </tr>
              )}
              {leaks.map((leak) => (
                <tr key={leak.id}>
                  <td className="zq-cell-name">{leak.resource_name}<div className="zq-tile-note">{leak.resource_type}</div></td>
                  <td data-label="Cluster">{leak.cluster_name}</td>
                  <td data-label="Estimated cost">{usd(leak.monthly_waste_usd)} a month</td>
                  <td data-label="What to do" className="zq-cell-long">
                    <div>{leak.recommendation}<code className="zq-command">{leak.kubectl_cleanup_cmd}</code></div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
