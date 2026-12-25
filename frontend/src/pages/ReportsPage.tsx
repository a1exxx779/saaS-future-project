import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Copy, Download, RefreshCw } from 'lucide-react';
import { apiFetch } from '../api/client';
import IdleCosts from '../components/IdleCosts';
import { soundFx } from '../utils/audioFx';
import { usd } from '../utils/money';
import type { TriggerToast } from '../hooks/useToast';
import type { UserResponse } from '../types/api';

interface ReportSummary {
  incident_free_pct: number | null;
  active_incidents: number;
  incidents_resolved: number;
  incidents_unmeasured: number;
  remediations_completed: number;
  remediations_failed: number;
  remediation_success_rate_pct: number | null;
  mean_time_to_remediation_mttr: string;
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
  mean_time_to_remediation_mttr?: string;
  remediations_completed: number;
  idle_cost_detected_usd: number | null;
}

interface FleetReport {
  generated_at?: string;
  window_days?: number;
  methodology?: string;
  executive_summary: ReportSummary;
  clusters_breakdown: ReportCluster[];
}

export interface ReportsPageProps {
  clusterCount: number;
  user?: Pick<UserResponse, 'role'> | null;
  triggerToast?: TriggerToast;
}

const REPORT_URL = '/api/v1/reports/fleet-summary';
const NONE = 'Not measured';

const percent = (value: number | null | undefined) => (value == null ? NONE : `${value}%`);
const duration = (value: string | null | undefined) => (!value || value === 'N/A' ? NONE : value);

function healthBadge(cluster: ReportCluster): [string, string] {
  if (cluster.overall_status === 'Offline') return ['badge-offline', 'Offline'];
  if (cluster.health_score == null) return ['badge-offline', NONE];
  const tone = cluster.health_score >= 90 ? 'healthy' : cluster.health_score >= 70 ? 'warning' : 'critical';
  return [`badge-${tone}`, `${cluster.health_score} of 100`];
}

/** The fleet's measured incidents, recovery times and fixes, per cluster, and what idle capacity costs. */
export default function ReportsPage({ clusterCount, user = null, triggerToast }: ReportsPageProps) {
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
  }, [load, clusterCount]);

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
  const rows = report?.clusters_breakdown || [];

  return (
    <div className="zq-stack-lg">
      <section className="zq-page-card" aria-labelledby="fleet-report-title">
        <div className="zq-between zq-section-head">
          <div>
            <h3 id="fleet-report-title" className="zq-page-title">Fleet report</h3>
            <p className="zq-section-note">
              Pod incidents, recovery times and fixes of the last {report?.window_days ?? 30} days
              {report?.generated_at && `, as of ${report.generated_at}`}
            </p>
          </div>
          <div className="zq-row-wrap">
            <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>
              <RefreshCw size={15} className={loading ? 'spin' : ''} aria-hidden="true" /> Refresh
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
        {!report && loading && <p className="zq-empty-cell" role="status">Loading the report…</p>}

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
                <div className="zq-tile-value">{duration(summary.mean_time_to_remediation_mttr)}</div>
                <div className="zq-tile-note">From detecting an incident to its end</div>
              </div>
              <div className="zq-tile">
                <div className="zq-tile-title">Fixes that worked</div>
                <div className="zq-tile-value">{percent(summary.remediation_success_rate_pct)}</div>
                <div className="zq-tile-note">{summary.remediations_completed} completed, {summary.remediations_failed} failed</div>
              </div>
            </div>

            <table className="data-table zq-stack-table">
              <thead>
                <tr>
                  <th>Cluster</th>
                  <th>Health</th>
                  <th>Incident-free time</th>
                  <th>Incidents</th>
                  <th>Average time to recover</th>
                  <th>Fixes completed</th>
                  <th>Idle cost (estimate)</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr><td colSpan={7} className="zq-empty-cell">No cluster is connected, so there is nothing to report yet.</td></tr>
                )}
                {rows.map((row) => {
                  const [tone, health] = healthBadge(row);
                  return (
                    <tr key={row.cluster_id}>
                      <td className="zq-cell-name">{row.cluster_name}<div className="zq-tile-note">{row.provider}</div></td>
                      <td data-label="Health"><span className={`badge ${tone}`}>{health}</span></td>
                      <td data-label="Incident-free time">{percent(row.incident_free_pct)}</td>
                      <td data-label="Incidents">
                        <span>
                          {row.incidents_active} open, {row.incidents_resolved} resolved
                          {Boolean(row.incidents_unmeasured) && `, ${row.incidents_unmeasured} without usable times`}
                        </span>
                      </td>
                      <td data-label="Time to recover">{duration(row.mean_time_to_remediation_mttr)}</td>
                      <td data-label="Fixes completed">{row.remediations_completed}</td>
                      <td data-label="Idle cost">
                        {row.idle_cost_detected_usd == null ? NONE : `${usd(row.idle_cost_detected_usd)} a month`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {report.methodology && (
              <details className="zq-method">
                <summary>How these figures are measured</summary>
                <p>{report.methodology}</p>
              </details>
            )}
          </>
        )}
      </section>

      <IdleCosts clusterCount={clusterCount} user={user} />
    </div>
  );
}
