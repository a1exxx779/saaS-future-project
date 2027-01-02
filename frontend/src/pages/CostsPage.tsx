import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw, Settings } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { UserResponse } from '../types/api';
import { usd } from '../utils/money';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { LIMITED } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import { formatCores, formatMemory } from '../utils/usage';
import { count } from '../utils/words';
import AppsToLower from '../components/AppsToLower';
import type { AppsReport } from '../components/AppsToLower';
import Bar from '../components/Bar';
import FleetTable, { InCluster } from '../components/FleetTable';
import type { Column } from '../components/FleetTable';
import Placeholder, { TilesShape } from '../components/Placeholder';
import '../styles/reports.css';

const PricingSettings = lazy(() => import('../components/PricingSettings'));

interface ProviderRate {
  label: string;
  cpu_core_usd: number;
  mem_gb_usd: number;
  source: string;
}

type Kind = 'cpu' | 'memory' | 'storage';

interface CostLeak {
  id: string;
  kind: Kind;
  cluster_id: string;
  cluster_name: string;
  namespace: string;
  /** For storage the name of its claim. */
  resource_name: string;
  /** In cores, MiB or GiB, by the kind. Null: how much is used isn't measured. */
  requested: number;
  used: number | null;
  monthly_waste_usd: number;
  recommendation: string;
  kubectl_cleanup_cmd: string;
}

interface CostReport extends AppsReport {
  total_monthly_waste_usd: number;
  total_leaks_found: number;
  pricing_source?: string;
  last_refreshed_at?: string | null;
  rate_catalog?: Record<string, ProviderRate>;
  measured_namespaces?: number;
  unmeasured_namespaces?: unknown[];
  leaks?: CostLeak[];
}

export interface CostsPageProps {
  clusters: FleetCluster[];
  setSelectedCluster: (cluster: FleetCluster) => void;
  user?: Pick<UserResponse, 'role' | 'limited_to_clusters'> | null;
}

const PRICE_SOURCES: Record<string, string> = {
  LIVE_CLOUD_PRICING_API: 'current prices from your cloud providers',
  CLOUD_LIST_RATES: 'typical list prices',
};
const round = (value: number) => Number(value.toFixed(2));
const KINDS: { kind: Kind; title: string; finding: string; amount: (value: number) => string }[] = [
  { kind: 'cpu', title: 'CPU', finding: 'Unused CPU', amount: (cores) => formatCores(round(cores)) },
  { kind: 'memory', title: 'Memory', finding: 'Unused memory', amount: formatMemory },
  { kind: 'storage', title: 'Storage', finding: 'Storage no pod uses', amount: (gib) => formatMemory(gib * 1024) },
];
const kindOf = (leak: CostLeak) => KINDS.find((k) => k.kind === leak.kind) || KINDS[0];
const sum = (leaks: CostLeak[]) => leaks.reduce((total, leak) => total + leak.monthly_waste_usd, 0);
const NO_LEAKS: CostLeak[] = [];

const SORT_BY: Record<string, (leak: CostLeak) => SortValue> = {
  finding: (l) => `${kindOf(l).finding} ${l.namespace}`,
  cluster: (l) => l.cluster_name,
  cost: (l) => l.monthly_waste_usd,
};

/** What unused CPU, memory and storage costs, estimated from what the agents report, and what to do about it. */
export default function CostsPage({ clusters, setSelectedCluster, user = null }: CostsPageProps) {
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

  // Also when a fix's status changed on the server: an app that was lowered, or whose fix was undone.
  useEffect(() => {
    const reload = () => { load(); };
    reload();
    window.addEventListener(REMEDIATION_UPDATE_EVENT, reload);
    return () => {
      newest.current += 1;
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, reload);
    };
  }, [load, clusters.length]);

  const leaks = report?.leaks || NO_LEAKS;
  const { sort, onSort, page } = useLocalTable(leaks, SORT_BY, { key: 'cost', desc: true }, 50, { sort: 'costs_sort', page: 'costs_page' });
  const measured = leaks.length > 0 || Boolean(report?.measured_namespaces);
  const demo = new Set(clusters.filter((c) => c.is_mock).map((c) => c.cluster_id || c.id));
  const demoCost = sum(leaks.filter((l) => demo.has(l.cluster_id)));
  const highest = Math.max(0, ...leaks.map((l) => l.monthly_waste_usd));
  const unmeasured = report?.unmeasured_namespaces?.length || 0;
  const rates = ['opencost', 'aws', 'aks', 'gke']
    .map((key) => report?.rate_catalog?.[key])
    .filter((rate): rate is ProviderRate => Boolean(rate?.label));

  const columns: Column<CostLeak>[] = [
    {
      key: 'finding', title: 'Finding', sort: 'asc', cell: (l) => (
        <div>{kindOf(l).finding}<div className="zq-inc-muted">{l.namespace}{l.kind === 'storage' && `/${l.resource_name}`}</div></div>
      ),
    },
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (l) => <div><InCluster id={l.cluster_id} name={l.cluster_name} clusters={clusters} onOpen={setSelectedCluster} /></div> },
    {
      key: 'used', title: 'Used of requested', cell: (l) => (l.used === null
        ? kindOf(l).amount(l.requested)
        : <div>{l.kind === 'cpu' ? round(l.used) : kindOf(l).amount(l.used)} of {kindOf(l).amount(l.requested)}<Bar value={l.used} max={l.requested} /></div>),
    },
    { key: 'cost', title: 'Cost, estimated', sort: 'desc', cell: (l) => <div>{usd(l.monthly_waste_usd)} a&nbsp;month<Bar value={l.monthly_waste_usd} max={highest} /></div> },
    { key: 'todo', title: 'What to do', className: 'zq-table-wide', cell: (l) => <div>{l.recommendation}<code className="zq-command">{l.kubectl_cleanup_cmd}</code></div> },
  ];

  return (
    <div className="zq-stack-lg">
      <section className="zq-page-card" aria-labelledby="idle-costs-title">
        <div className="zq-between zq-section-head">
          <div className="zq-panel-title">
            <h2 id="idle-costs-title" className="zq-page-title">Idle costs</h2>
            <p className="zq-section-note">An estimate of what CPU, memory and storage that nothing uses costs each month</p>
            {user?.limited_to_clusters && <p className="zq-section-note">{LIMITED} The costs of others aren&apos;t in this estimate.</p>}
            {(isAdmin || role === 'operator') && <p id="refresh-prices-does" className="zq-section-note">“Refresh prices” looks up the current cloud prices for this estimate. It changes nothing in your clusters.</p>}
          </div>
          <div className="zq-row-wrap">
            {isAdmin && (
              <button type="button" className="btn btn-secondary" aria-expanded={showSettings} onClick={() => setShowSettings(!showSettings)}>
                <Settings size={15} aria-hidden="true" /> Price settings
              </button>
            )}
            {(isAdmin || role === 'operator') && (
              <button type="button" className="btn btn-secondary" aria-describedby="refresh-prices-does" onClick={() => load(true)} disabled={loading}>
                <RefreshCw size={15} aria-hidden="true" /> Refresh prices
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
        {!report && loading && <Placeholder text="Loading the idle costs…"><TilesShape tiles={4} /></Placeholder>}

        {report && (
          <>
            <div className="zq-tiles">
              <div className="zq-tile">
                <div className="zq-tile-title">Estimated idle cost</div>
                <div className="zq-tile-value">{measured ? `${usd(report.total_monthly_waste_usd)} a\u00a0month` : 'Not measured'}</div>
                <div className="zq-tile-note">
                  {count(report.total_leaks_found, 'finding', 'findings')}{demoCost > 0 && `, ${usd(demoCost)} of it from demo data`}
                </div>
              </div>
              {measured && KINDS.map(({ kind, title }) => {
                const cost = sum(leaks.filter((l) => l.kind === kind));
                return (
                  <div key={kind} className="zq-tile">
                    <div className="zq-tile-title">{title}</div>
                    <div className="zq-tile-value">{usd(cost)}</div>
                    <Bar value={cost} max={report.total_monthly_waste_usd} />
                  </div>
                );
              })}
            </div>

            {unmeasured > 0 && (
              <div className="zq-banner zq-banner--info" data-testid="cost-unmeasured">
                {count(unmeasured, 'namespace', 'namespaces')} not checked for unused CPU and memory: their usage isn&apos;t
                measured. Install metrics-server in the cluster to include them.
              </div>
            )}

            <details className="zq-method">
              <summary>The prices behind the estimate</summary>
              <p>
                These are {PRICE_SOURCES[report.pricing_source || ''] || 'list prices'}
                {report.last_refreshed_at && `, read ${report.last_refreshed_at}`}. Your own bill can differ. The cost is what is requested and
                not used, at these prices for a month.
              </p>
              <ul className="zq-price-list">
                {rates.map((rate) => (
                  <li key={rate.label}>
                    <strong>{rate.label}</strong>: {usd(rate.cpu_core_usd)} per CPU core, {usd(rate.mem_gb_usd)} per GiB of memory
                    {' '}({rate.source === 'LIVE_API' ? 'current price' : 'list price'})
                  </li>
                ))}
              </ul>
            </details>
          </>
        )}
      </section>

      {report && <AppsToLower report={report} clusters={clusters} setSelectedCluster={setSelectedCluster} canPropose={isAdmin || role === 'operator'} reload={load} />}

      {report && (
        <FleetTable
          title="Idle cost findings" name="findings" clusters={clusters} list={{ ...page, error: '', reload: () => {} }} columns={columns} rowKey={(l) => l.id}
          sort={sort} onSort={onSort}
          empty={!measured ? 'Nothing could be measured, so nothing was checked.' : unmeasured > 0 ? 'Nothing idle was found in what could be measured.' : 'Nothing idle was found.'}
        />
      )}
    </div>
  );
}
