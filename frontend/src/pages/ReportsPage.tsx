import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Copy, Download, RefreshCw } from 'lucide-react';
import { apiFetch } from '../api/client';
import Bar from '../components/Bar';
import FleetTable, { InCluster } from '../components/FleetTable';
import type { Column } from '../components/FleetTable';
import IncidentChart from '../components/IncidentChart';
import type { IncidentDay } from '../components/IncidentChart';
import StateBadge from '../components/StateBadge';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import type { ClusterHealth } from '../utils/clusterHealth';
import { clusterState } from '../utils/clusterState';
import { formatDuration } from '../utils/incidents';
import { usd } from '../utils/money';
import { LIMITED } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import { count } from '../utils/words';
import Placeholder, { BoxShape, TilesShape } from '../components/Placeholder';
import '../styles/reports.css';

interface ReportSummary {
  incident_free_pct: number | null;
  active_incidents: number;
  incidents_resolved: number;
  incidents_unmeasured: number;
  remediations_completed: number;
  remediations_failed: number;
  remediation_success_rate_pct: number | null;
  /** Null when no incident with usable times ended. */
  mean_time_to_recover_seconds: number | null;
}

interface ReportCluster {
  cluster_id: string;
  cluster_name: string;
  provider: string;
  overall_status: string;
  incident_free_pct: number | null;
  health_score: number | null;
  incidents_active: number;
  incidents_resolved: number;
  incidents_unmeasured?: number;
  mean_time_to_recover_seconds: number | null;
  remediations_completed: number;
  remediations_failed: number;
  idle_cost_detected_usd: number;
  /** False when nothing was checked: then no idle cost found means nothing. */
  idle_cost_measured: boolean;
  idle_cost_unmeasured_namespaces: number;
}

interface FleetReport {
  generated_at?: string;
  window_days?: number;
  methodology?: string;
  /** False: only the clusters that an admin chose for who is signed in. */
  covers_all_clusters?: boolean;
  executive_summary: ReportSummary;
  incidents_per_day?: IncidentDay[];
  clusters_breakdown: ReportCluster[];
}

export interface ReportsPageProps {
  clusters: FleetCluster[];
  setSelectedCluster: (cluster: FleetCluster) => void;
  triggerToast?: TriggerToast;
}

const REPORT_URL = '/api/v1/reports/fleet-summary';
const NONE = 'Not measured';
const NO_ROWS: ReportCluster[] = [];

const percent = (value: number | null | undefined) => (value == null ? NONE : `${value}%`);
const duration = (seconds: number | null | undefined) => (seconds == null ? NONE : formatDuration(seconds * 1000));
const Muted = ({ children }: { children: string }) => <span className="zq-inc-muted">{children}</span>;

/** The cluster's state now: its score, in the colour the cluster has everywhere. No score without a current report. */
function healthNow({ cluster_id: id, overall_status: status, health_score: score }: ReportCluster, clusters: FleetCluster[]): [ClusterHealth, string] {
  if (status === 'Offline') return ['offline', 'Offline'];
  if (score == null) return ['offline', 'No data'];
  const cluster = clusters.find((c) => (c.cluster_id || c.id) === id);
  return [cluster ? clusterState(cluster).health : score >= 90 ? 'healthy' : score >= 70 ? 'warning' : 'critical', `${score} of 100`];
}

const idleCost = (row: ReportCluster) => (row.idle_cost_measured ? row.idle_cost_detected_usd : null);

const SORT_BY: Record<string, (row: ReportCluster) => SortValue> = {
  cluster: (r) => r.cluster_name,
  health: (r) => (r.overall_status === 'Offline' ? null : r.health_score),
  free: (r) => r.incident_free_pct,
  incidents: (r) => r.incidents_active + r.incidents_resolved,
  recover: (r) => r.mean_time_to_recover_seconds,
  fixes: (r) => r.remediations_completed + r.remediations_failed,
  cost: idleCost,
};

/** The clusters beside each other, by the figures of the report. */
function ClusterComparison({ rows, clusters, onOpen }: { rows: ReportCluster[] | null; clusters: FleetCluster[]; onOpen: (cluster: FleetCluster) => void }) {
  const { sort, onSort, page } = useLocalTable(rows, SORT_BY, { key: 'free', desc: false }, 50, { sort: 'sort', page: 'page' });
  const highest = Math.max(0, ...(rows || []).map((r) => idleCost(r) || 0));
  const columns: Column<ReportCluster>[] = [
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (r) => <InCluster id={r.cluster_id} name={r.cluster_name} clusters={clusters} onOpen={onOpen} /> },
    { key: 'health', title: 'Health now', sort: 'asc', cell: (r) => { const [health, words] = healthNow(r, clusters); return <StateBadge health={health}>{words}</StateBadge>; } },
    {
      key: 'free', title: 'Incident-free time', sort: 'asc',
      cell: (r) => (r.incident_free_pct == null ? <Muted>{NONE}</Muted> : <div>{percent(r.incident_free_pct)}<Bar value={r.incident_free_pct} max={100} /></div>),
    },
    {
      key: 'incidents', title: 'Incidents', sort: 'desc', cell: (r) => (
        <div>
          {r.incidents_active} open, {r.incidents_resolved}&nbsp;resolved
          {Boolean(r.incidents_unmeasured) && <div className="zq-inc-muted">{r.incidents_unmeasured} without usable times</div>}
        </div>
      ),
    },
    { key: 'recover', title: 'Average time to recover', sort: 'desc', cell: (r) => (r.mean_time_to_recover_seconds == null ? <Muted>{NONE}</Muted> : duration(r.mean_time_to_recover_seconds)) },
    { key: 'fixes', title: 'Fixes', sort: 'desc', cell: (r) => (r.remediations_completed + r.remediations_failed ? `${r.remediations_completed} worked, ${r.remediations_failed} failed` : 'None') },
    {
      key: 'cost', title: 'Idle cost, estimated', sort: 'desc', cell: (r) => (
        <div>
          {r.idle_cost_measured ? <>{usd(r.idle_cost_detected_usd)} a&nbsp;month<Bar value={r.idle_cost_detected_usd} max={highest} /></> : <Muted>{NONE}</Muted>}
          {r.idle_cost_measured && r.idle_cost_unmeasured_namespaces > 0 && (
            <div className="zq-inc-muted">{count(r.idle_cost_unmeasured_namespaces, 'namespace', 'namespaces')} not measured</div>
          )}
        </div>
      ),
    },
  ];
  return (
    <FleetTable
      title="Clusters compared" name="clusters" clusters={clusters} list={{ ...page, error: '', reload: () => {} }} columns={columns} rowKey={(r) => r.cluster_id}
      sort={sort} onSort={onSort} empty="No cluster is connected, so there is nothing to report yet." expected={4}
    />
  );
}

/** The fleet's measured incidents, recovery times and fixes, per cluster. */
export default function ReportsPage({ clusters, setSelectedCluster, triggerToast }: ReportsPageProps) {
  const [report, setReport] = useState<FleetReport | null>(null);
  const [markdown, setMarkdown] = useState('');
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);
  const newest = useRef(0);

  const load = useCallback(async () => {
    const id = ++newest.current;
    setLoading(true);
    try {
      const [data, text] = await Promise.all([
        apiFetch(`${REPORT_URL}?format=json`, { cache: 'no-store' }).then((res) => (res.ok ? res.json() : null)),
        apiFetch(`${REPORT_URL}?format=markdown`, { cache: 'no-store' }).then((res) => (res.ok ? res.text() : '')),
      ]);
      if (id !== newest.current) return;
      setFailed(!data?.executive_summary);
      if (data?.executive_summary) {
        setReport(data);
        setMarkdown(text);
      }
    } catch {
      // The report shown before stays; the message says that it may be out of date.
      if (id === newest.current) setFailed(true);
    } finally {
      if (id === newest.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    return () => { newest.current += 1; };
  }, [load, clusters.length]);

  const copy = async () => {
    soundFx.playClick();
    try {
      await navigator.clipboard.writeText(markdown);
    } catch {
      triggerToast?.("The browser didn't allow copying. Download the report instead.", 'error');
      return;
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  const download = () => {
    soundFx.playClick();
    const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `zelqora-fleet-report-${new Date().toISOString().slice(0, 10)}.md`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const summary = report?.executive_summary;
  const rows = report && (report.clusters_breakdown || NO_ROWS);

  return (
    <div className="zq-stack-lg">
      <section className="zq-page-card" aria-labelledby="fleet-report-title">
        <div className="zq-between zq-section-head">
          <div className="zq-panel-title">
            <h2 id="fleet-report-title" className="zq-page-title">Fleet report</h2>
            <p className="zq-section-note">
              Pod incidents, recovery times and fixes of the last {report?.window_days ?? 30} days
              {report?.generated_at && `, as of ${report.generated_at}`}
            </p>
            {report?.covers_all_clusters === false && <p className="zq-section-note">{LIMITED} The report and its download cover no others.</p>}
          </div>
          <div className="zq-row-wrap">
            <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>
              <RefreshCw size={15} aria-hidden="true" /> Refresh
            </button>
            <button type="button" className="btn btn-secondary" onClick={copy} disabled={!markdown}>
              {copied ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />} {copied ? 'Copied' : 'Copy as Markdown'}
            </button>
            <button type="button" className="btn btn-primary" onClick={download} disabled={!markdown}>
              <Download size={15} aria-hidden="true" /> Download
            </button>
          </div>
        </div>

        {failed && (
          <div className="zq-approvals-error" role="alert">
            <span>Couldn’t load the report.{report && ' What is shown may be out of date.'}</span>
            <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>Try again</button>
          </div>
        )}
        {!report && loading && <Placeholder text="Loading the report…"><TilesShape tiles={4} /><BoxShape tall /></Placeholder>}

        {summary && (
          <>
            <div className="zq-tiles">
              <div className="zq-tile">
                <div className="zq-tile-title">Incident-free time</div>
                <div className="zq-tile-value">{percent(summary.incident_free_pct)}</div>
                <div className="zq-tile-note">Share of the time without an open pod incident. Not an SLA.</div>
              </div>
              <div className="zq-tile">
                <div className="zq-tile-title">Incidents</div>
                <div className="zq-tile-value">{summary.active_incidents} open</div>
                <div className="zq-tile-note">
                  {summary.incidents_resolved} resolved
                  {summary.incidents_unmeasured > 0 && `, ${summary.incidents_unmeasured} without usable times`}
                </div>
              </div>
              <div className="zq-tile">
                <div className="zq-tile-title">Average time to recover</div>
                <div className="zq-tile-value">{duration(summary.mean_time_to_recover_seconds)}</div>
                <div className="zq-tile-note">From detecting an incident to its end</div>
              </div>
              <div className="zq-tile">
                <div className="zq-tile-title">Fixes that worked</div>
                <div className="zq-tile-value">{percent(summary.remediation_success_rate_pct)}</div>
                <div className="zq-tile-note">{summary.remediations_completed} completed, {summary.remediations_failed} failed</div>
              </div>
            </div>

            {report.incidents_per_day && <IncidentChart days={report.incidents_per_day} />}

            {report.methodology && (
              <details className="zq-method">
                <summary>How these figures are measured</summary>
                <p>{report.methodology}</p>
              </details>
            )}
          </>
        )}
      </section>

      {(report || loading) && <ClusterComparison rows={rows} clusters={clusters} onOpen={setSelectedCluster} />}
    </div>
  );
}
