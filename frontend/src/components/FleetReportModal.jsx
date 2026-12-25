import React, { useState, useEffect, useCallback, useRef } from 'react';
import { apiFetch } from '../api/client';
import { FileText, Download, ShieldCheck, DollarSign, Clock, Zap, CheckCircle2, Copy, RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';

/**
 * @param {{
 *   clusters?: Array<object>,
 *   onClose: () => void,
 * }} props
 */
export default function FleetReportModal({ clusters = [], onClose }) {
  const [activeView, setActiveView] = useState('dashboard'); // 'dashboard' | 'finops_radar' | 'markdown'
  const [loading, setLoading] = useState(true);
  const [reportData, setReportData] = useState(null);
  const [costRadarData, setCostRadarData] = useState(null);
  const [rawMarkdown, setRawMarkdown] = useState('');
  const [copied, setCopied] = useState(false);
  const clustersRef = useRef(clusters);
  clustersRef.current = clusters;

  const fetchReport = useCallback(async () => {
    const currentClusters = clustersRef.current;
    setLoading(true);
    try {
      // Fetch JSON summary
      const resJson = await apiFetch(`/api/v1/reports/fleet-summary?format=json&_t=${Date.now()}`, { cache: 'no-store' });
      if (resJson.ok) {
        const data = await resJson.json();
        setReportData(data);
      } else {
        setReportData(getFallbackReportData(currentClusters));
      }

      // Fetch Raw Markdown
      const resMd = await apiFetch(`/api/v1/reports/fleet-summary?format=markdown&_t=${Date.now()}`, { cache: 'no-store' });
      if (resMd.ok) {
        const text = await resMd.text();
        setRawMarkdown(text);
      } else {
        setRawMarkdown(generateFallbackMarkdown(getFallbackReportData(currentClusters), currentClusters));
      }
    } catch (e) {
      console.warn("Report API offline, using fallback:", e);
      setReportData(getFallbackReportData(currentClusters));
      setRawMarkdown(generateFallbackMarkdown(getFallbackReportData(currentClusters), currentClusters));
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchCostRadar = useCallback(async () => {
    try {
      const res = await apiFetch('/api/v1/cost-radar');
      if (res.ok) {
        const data = await res.json();
        setCostRadarData(data);
      } else {
        setCostRadarData(getFallbackCostReport());
      }
    } catch {
      setCostRadarData(getFallbackCostReport());
    }
  }, []);

  useEffect(() => {
    fetchReport();
    fetchCostRadar();
  }, [clusters.length, fetchReport, fetchCostRadar]);

  const handleDownload = () => {
    soundFx.playClick();
    const content = rawMarkdown || generateFallbackMarkdown(reportData, clusters);
    const blob = new Blob([content], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `zelqora-executive-fleet-report-${new Date().toISOString().slice(0, 10)}.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    soundFx.playSuccess();
  };

  const handleCopyMarkdown = () => {
    soundFx.playClick();
    navigator.clipboard.writeText(rawMarkdown || generateFallbackMarkdown(reportData, clusters));
    setCopied(true);
    soundFx.playSuccess();
    setTimeout(() => setCopied(false), 2500);
  };

  const summary = reportData?.executive_summary || {
    incident_free_pct: null,
    mean_time_to_detect_seconds: null,
    mean_time_to_remediation_mttr: 'N/A',
    idle_cost_detected_usd: null,
    remediation_success_rate_pct: null,
    remediations_completed: null,
    total_clusters_monitored: clusters.length
  };

  const breakdown = reportData?.clusters_breakdown || clusters.map((c) => ({
    cluster_id: c.cluster_id || c.id,
    cluster_name: c.name,
    provider: c.provider || 'Kubernetes Cluster',
    overall_status: c.overall_status,
    incident_free_pct: null,
    health_score: null,
    incidents_resolved: null,
    remediations_completed: null,
    idle_cost_detected_usd: null
  }));

  const costReport = costRadarData || getFallbackCostReport();

  return (
    <Modal
      onClose={onClose}
      maxWidth="900px"
      contentStyle={{ width: '95%', maxHeight: '88vh', display: 'flex', flexDirection: 'column' }}
      ariaLabelledBy="fleet-report-modal-title"
      headerStyle={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '16px', marginBottom: '16px' }}
      headerContent={(
        <div className="zq-row-md">
          <div style={{
            width: '42px',
            height: '42px',
            borderRadius: 'var(--radius-lg)',
            background: 'rgba(var(--rgb-cyan-500), 0.3)',
            border: '1px solid rgba(var(--rgb-cyan-500), 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
            <FileText size={22} color="var(--accent-cyan)" />
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <h2 id="fleet-report-modal-title" style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>Executive Fleet Health & FinOps Report</h2>
              <span className="badge" style={{ background: 'rgba(var(--rgb-emerald-500), 0.2)', border: '1px solid rgba(var(--rgb-emerald-500), 0.4)', color: 'var(--color-emerald-400)', fontSize: 'var(--text-2xs)' }}>
                Measured data
              </span>
            </div>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
              Measured pod incidents, MTTR, remediation results and idle-cost estimates
            </p>
          </div>
        </div>
      )}
    >

        {/* View Switcher & Action Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap', gap: '10px' }}>
          <div style={{
            display: 'flex',
            background: 'rgba(var(--rgb-slate-900), 0.6)',
            padding: '4px',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border-color)',
            gap: '4px'
          }}>
            <button
              onClick={() => { soundFx.playClick(); setActiveView('dashboard'); }}
              style={{
                background: activeView === 'dashboard' ? 'var(--accent-cyan)' : 'transparent',
                color: activeView === 'dashboard' ? 'var(--color-slate-900)' : 'var(--text-muted)',
                border: 'none',
                padding: '6px 14px',
                borderRadius: 'var(--radius-sm)',
                fontWeight: 700,
                fontSize: 'var(--text-xs)',
                cursor: 'pointer',
                transition: 'all 0.2s ease',
                display: 'flex',
                alignItems: 'center',
                gap: '6px'
              }}
            >
              <ShieldCheck size={14} />
              <span>Reliability</span>
            </button>

            <button
              onClick={() => { soundFx.playClick(); setActiveView('finops_radar'); }}
              style={{
                background: activeView === 'finops_radar' ? 'var(--color-amber-500)' : 'transparent',
                color: activeView === 'finops_radar' ? 'var(--color-slate-900)' : 'var(--text-muted)',
                border: 'none',
                padding: '6px 14px',
                borderRadius: 'var(--radius-sm)',
                fontWeight: 700,
                fontSize: 'var(--text-xs)',
                cursor: 'pointer',
                transition: 'all 0.2s ease',
                display: 'flex',
                alignItems: 'center',
                gap: '6px'
              }}
            >
              <DollarSign size={14} />
              <span>FinOps Cost Radar</span>
            </button>

            <button
              onClick={() => { soundFx.playClick(); setActiveView('markdown'); }}
              style={{
                background: activeView === 'markdown' ? 'var(--accent-cyan)' : 'transparent',
                color: activeView === 'markdown' ? 'var(--color-slate-900)' : 'var(--text-muted)',
                border: 'none',
                padding: '6px 14px',
                borderRadius: 'var(--radius-sm)',
                fontWeight: 700,
                fontSize: 'var(--text-xs)',
                cursor: 'pointer',
                transition: 'all 0.2s ease',
                display: 'flex',
                alignItems: 'center',
                gap: '6px'
              }}
            >
              <FileText size={14} />
              <span>Markdown Export</span>
            </button>
          </div>

          <div style={{ display: 'flex', gap: '8px' }}>
            <button
              className="btn btn-secondary"
              onClick={handleCopyMarkdown}
              style={{ padding: '6px 12px', fontSize: 'var(--text-xs)', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              {copied ? <CheckCircle2 size={14} color="var(--color-emerald-500)" /> : <Copy size={14} />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
            <button
              className="btn btn-primary"
              onClick={handleDownload}
              style={{ padding: '6px 12px', fontSize: 'var(--text-xs)', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <Download size={14} />
              <span>Export .md</span>
            </button>
          </div>
        </div>

        {/* Loading State */}
        {loading && (
          <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--accent-cyan)' }}>
            <RefreshCw size={22} className="spin" aria-hidden="true" />
            <div>Aggregating multi-cluster telemetry and calculating MTTR / FinOps ROI...</div>
          </div>
        )}

        <div style={{ overflowY: 'auto', flex: 1, paddingRight: '4px' }}>
          {/* ========================================================================= */}
          {/* VIEW 1: MEASURED RELIABILITY */}
          {/* ========================================================================= */}
          {!loading && activeView === 'dashboard' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
              {/* KPI Cards Grid */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '12px' }}>
                <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <ShieldCheck size={14} color="var(--accent-green)" />
                    <span>Incident-free time</span>
                  </div>
                  <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--accent-green)', margin: '4px 0' }}>
                    {summary.incident_free_pct != null ? `${summary.incident_free_pct}%` : 'N/A'}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>Last 30 days, pod incidents (not an SLA)</div>
                </div>

                <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <DollarSign size={14} color="var(--color-amber-400)" />
                    <span>Idle Cost Detected</span>
                  </div>
                  <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-amber-400)', margin: '4px 0' }}>
                    {summary.idle_cost_detected_usd != null ? `$${Number(summary.idle_cost_detected_usd).toLocaleString()}` : 'N/A'}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>Estimated monthly over-provisioning</div>
                </div>

                <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <Clock size={14} color="var(--accent-cyan)" />
                    <span>Mean Time Remediate</span>
                  </div>
                  <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--accent-cyan)', margin: '4px 0' }}>
                    {summary.mean_time_to_remediation_mttr || 'N/A'}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>
                    MTTD: {summary.mean_time_to_detect_seconds != null ? `${summary.mean_time_to_detect_seconds}s` : 'N/A'}
                  </div>
                </div>

                <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <Zap size={14} color="var(--accent-purple)" />
                    <span>Remediation Success</span>
                  </div>
                  <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-purple-400)', margin: '4px 0' }}>
                    {summary.remediation_success_rate_pct != null ? `${summary.remediation_success_rate_pct}%` : 'N/A'}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>{summary.remediations_completed != null ? `${summary.remediations_completed} completed, 30 days` : 'Completed vs failed actions'}</div>
                </div>
              </div>

              {/* Breakdown Table */}
              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
                <div style={{ fontSize: 'var(--text-base)', fontWeight: 700, color: 'var(--color-white)', marginBottom: '12px' }}>
                  Multi-Cluster Fleet Performance Breakdown ({breakdown.length})
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Cluster Name</th>
                      <th>Cloud Provider</th>
                      <th>Incident-free time</th>
                      <th>Health Score</th>
                      <th>Incidents Resolved</th>
                      <th>Idle Cost (est.)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {breakdown.map((row) => (
                      <tr key={row.cluster_id || row.cluster_name}>
                        <td style={{ fontWeight: 600, color: 'var(--color-white)' }}>{row.cluster_name}</td>
                        <td className="zq-text-muted">{row.provider}</td>
                        <td style={{ color: row.incident_free_pct == null ? 'var(--text-muted)' : (row.incident_free_pct >= 99.9 ? 'var(--accent-green)' : (row.incident_free_pct >= 98.0 ? 'var(--accent-amber)' : 'var(--accent-red)')), fontWeight: 700 }}>
                          {row.incident_free_pct != null ? `${row.incident_free_pct}%` : (row.overall_status === 'Offline' ? 'Offline' : '—')}
                        </td>
                        <td>
                          <span className={`badge ${row.health_score == null ? 'badge-offline' : (row.health_score >= 90 ? 'badge-healthy' : (row.health_score >= 70 ? 'badge-warning' : 'badge-critical'))}`}>
                            {row.health_score != null ? `${row.health_score}/100` : (row.overall_status === 'Offline' ? 'Offline' : '—')}
                          </span>
                        </td>
                        <td style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>{row.incidents_resolved != null ? `${row.incidents_resolved} (${row.remediations_completed ?? 0} remediated)` : '—'}</td>
                        <td style={{ color: 'var(--accent-green)', fontWeight: 700 }}>{row.idle_cost_detected_usd != null ? `$${Number(row.idle_cost_detected_usd).toLocaleString()}/mo` : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ========================================================================= */}
          {/* VIEW 2: FINOPS COST LEAKAGE RADAR (MERGED FROM COSTRADARMODAL) */}
          {/* ========================================================================= */}
          {!loading && activeView === 'finops_radar' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
              {/* Total Waste Banner */}
              <div style={{
                background: 'rgba(var(--rgb-amber-500), 0.15)',
                border: '1px solid rgba(var(--rgb-amber-500), 0.35)',
                borderRadius: 'var(--radius-lg)',
                padding: '18px 22px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center'
              }}>
                <div>
                  <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    Total Monthly Cloud Waste Detected
                  </span>
                  <div style={{ fontSize: 'var(--text-3xl)', fontWeight: 700, color: 'var(--color-amber-500)', fontFamily: 'var(--font-heading)', marginTop: '2px' }}>
                    ${costReport.total_monthly_waste_usd} / month
                  </div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <span className="badge badge-warning" style={{ fontSize: 'var(--text-sm)', padding: '4px 10px' }}>
                    {costReport.total_leaks_found} Resource Leaks Active
                  </span>
                </div>
              </div>

              {/* Resource Leaks Table */}
              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
                <div style={{ fontSize: 'var(--text-base)', fontWeight: 700, color: 'var(--color-white)', marginBottom: '12px' }}>
                  Identified Cost Leaks & 1-Click Cleanups
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Resource Leak</th>
                      <th>Cluster</th>
                      <th>Monthly Waste</th>
                      <th>Recommendation & command</th>
                    </tr>
                  </thead>
                  <tbody>
                    {costReport.leaks.map((leak) => (
                      <tr key={leak.id}>
                        <td>
                          <div style={{ fontWeight: 600, color: 'var(--color-slate-50)' }}>{leak.resource_name}</div>
                          <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--color-amber-500)' }}>{leak.resource_type}</span>
                        </td>
                        <td>{leak.cluster_name}</td>
                        <td style={{ color: 'var(--color-red-500)', fontWeight: 700 }}>${leak.monthly_waste_usd} / mo</td>
                        <td>
                          <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                            {leak.recommendation}
                          </div>
                          <code style={{ background: 'rgba(var(--rgb-black), 0.6)', padding: '4px 8px', borderRadius: 'var(--radius-sm)', fontSize: 'var(--text-2xs)', color: 'var(--color-emerald-200)', display: 'block' }}>
                            {leak.kubectl_cleanup_cmd}
                          </code>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ========================================================================= */}
          {/* VIEW 3: RAW MARKDOWN EXPORT */}
          {/* ========================================================================= */}
          {!loading && activeView === 'markdown' && (
            <div style={{
              background: 'var(--color-ink-950)',
              border: '1px solid var(--border-color)',
              borderRadius: 'var(--radius-lg)',
              padding: '16px',
              fontFamily: 'var(--font-mono)',
              fontSize: 'var(--text-xs)',
              color: 'var(--color-slate-200)',
              maxHeight: '400px',
              overflowY: 'auto',
              whiteSpace: 'pre-wrap'
            }}>
              {rawMarkdown || generateFallbackMarkdown(reportData, clusters)}
            </div>
          )}
        </div>
    </Modal>
  );
}

// Fallback Generators (no fabricated numbers when API data is unavailable)
function getFallbackReportData(clusters) {
  return {
    executive_summary: {
      incident_free_pct: null,
      mean_time_to_detect_seconds: null,
      mean_time_to_remediation_mttr: 'N/A',
      idle_cost_detected_usd: null,
      remediation_success_rate_pct: null,
      remediations_completed: null,
      total_clusters_monitored: clusters.length
    },
    clusters_breakdown: clusters.map((c) => ({
      cluster_name: c.name,
      provider: c.provider || 'Kubernetes',
      overall_status: c.overall_status,
      incident_free_pct: null,
      health_score: null,
      incidents_resolved: null,
      remediations_completed: null,
      idle_cost_detected_usd: null
    }))
  };
}

function getFallbackCostReport() {
  return {
    total_monthly_waste_usd: 0,
    total_leaks_found: 0,
    leaks: []
  };
}

function generateFallbackMarkdown(data) {
  const sum = data?.executive_summary || {};
  const na = (v, suffix = '') => (v != null ? `${v}${suffix}` : 'N/A');
  const usd = (v) => (v != null ? `$${Number(v).toLocaleString()}/mo` : 'N/A');
  return `# ZELQORA Executive Fleet Report
**Generated at:** ${new Date().toISOString()}
_The report API is unavailable, so no figures could be measured._

**Incident-free time (30 days):** ${na(sum.incident_free_pct, '%')}
**Mean Time to Remediate (MTTR):** ${sum.mean_time_to_remediation_mttr || 'N/A'}
**Idle cloud cost detected (estimate):** ${usd(sum.idle_cost_detected_usd)}
**Remediation success rate:** ${na(sum.remediation_success_rate_pct, '%')}

---

## Monitored Fleet
| Cluster Name | Provider | Incident-free time | Health Score | Incidents Resolved | Idle Cost (est.) |
| :--- | :--- | :--- | :--- | :--- | :--- |
${(data?.clusters_breakdown || []).map(r => `| **${r.cluster_name}** | ${r.provider} | ${na(r.incident_free_pct, '%')} | ${na(r.health_score, '/100')} | ${na(r.incidents_resolved)} | ${usd(r.idle_cost_detected_usd)} |`).join('\n')}
`;
}
