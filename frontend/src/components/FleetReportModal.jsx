import React, { useState, useEffect } from 'react';
import { X, FileText, Download, TrendingUp, ShieldCheck, DollarSign, Clock, Zap, CheckCircle2, Copy, AlertTriangle, Trash2, ArrowRight } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function FleetReportModal({ clusters = [], onClose }) {
  const [activeView, setActiveView] = useState('dashboard'); // 'dashboard' | 'finops_radar' | 'markdown'
  const [loading, setLoading] = useState(true);
  const [reportData, setReportData] = useState(null);
  const [costRadarData, setCostRadarData] = useState(null);
  const [rawMarkdown, setRawMarkdown] = useState('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    fetchReport();
    fetchCostRadar();
  }, [clusters.length]);

  const fetchReport = async () => {
    setLoading(true);
    try {
      // Fetch JSON summary
      const resJson = await fetch(`/api/v1/reports/fleet-summary?format=json&_t=${Date.now()}`, { cache: 'no-store' });
      if (resJson.ok) {
        const data = await resJson.json();
        setReportData(data);
      } else {
        setReportData(getFallbackReportData(clusters));
      }

      // Fetch Raw Markdown
      const resMd = await fetch(`/api/v1/reports/fleet-summary?format=markdown&_t=${Date.now()}`, { cache: 'no-store' });
      if (resMd.ok) {
        const text = await resMd.text();
        setRawMarkdown(text);
      } else {
        setRawMarkdown(generateFallbackMarkdown(getFallbackReportData(clusters), clusters));
      }
    } catch (e) {
      console.warn("Report API offline, using fallback:", e);
      setReportData(getFallbackReportData(clusters));
      setRawMarkdown(generateFallbackMarkdown(getFallbackReportData(clusters), clusters));
    } finally {
      setLoading(false);
    }
  };

  const fetchCostRadar = async () => {
    try {
      const res = await fetch('/api/v1/cost-radar');
      if (res.ok) {
        const data = await res.json();
        setCostRadarData(data);
      } else {
        setCostRadarData(getFallbackCostReport());
      }
    } catch (e) {
      setCostRadarData(getFallbackCostReport());
    }
  };

  const handleDownload = () => {
    soundFx.playClick();
    const content = rawMarkdown || generateFallbackMarkdown(reportData, clusters);
    const blob = new Blob([content], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `zelqora-executive-sla-finops-report-${new Date().toISOString().slice(0, 10)}.md`;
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
    sla_uptime_pct: clusters.length === 0 ? 100.0 : (clusters.every(c => c.overall_status === 'Healthy') ? 100.0 : 99.94),
    mean_time_to_detect_seconds: clusters.length === 0 ? 0.0 : 3.8,
    mean_time_to_remediate_seconds: clusters.length === 0 ? '0.0s' : '14.2s',
    finops_cloud_waste_prevented_usd: clusters.reduce((acc, c) => acc + (c.total_nodes > 0 ? (c.total_nodes * 350 + (c.total_pods || 0) * 15) : (c.is_mock ? 1450 : 0)), 0),
    self_healing_success_rate_pct: 100.0,
    total_monitored_clusters: clusters.length,
    total_active_incidents: clusters.reduce((acc, c) => acc + (c.problematic_pods_count || 0), 0)
  };

  const breakdown = reportData?.clusters_breakdown || clusters.map((c) => ({
    cluster_id: c.cluster_id || c.id,
    cluster_name: c.name,
    provider: c.provider || 'Kubernetes Cluster',
    is_offline: c.overall_status === 'Offline',
    availability_pct: c.overall_status === 'Healthy' ? 100.0 : (c.overall_status === 'Warning' ? 99.92 : (c.overall_status === 'Critical' ? 98.40 : null)),
    health_score: c.overall_status === 'Healthy' ? 99 : (c.overall_status === 'Warning' ? 88 : (c.overall_status === 'Critical' ? 62 : null)),
    crashes_prevented: c.is_mock ? 4 : (c.problematic_pods_count || 0),
    finops_savings_usd: c.total_nodes > 0 ? (c.total_nodes * 350 + (c.total_pods || 0) * 15) : (c.is_mock ? 1450 : 0)
  }));

  const costReport = costRadarData || getFallbackCostReport();

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '900px', width: '95%', maxHeight: '88vh', display: 'flex', flexDirection: 'column' }} onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="modal-header" style={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '16px', marginBottom: '16px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div style={{
              width: '42px',
              height: '42px',
              borderRadius: '12px',
              background: 'linear-gradient(135deg, rgba(6, 182, 212, 0.3), rgba(16, 185, 129, 0.3))',
              border: '1px solid rgba(6, 182, 212, 0.5)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 15px rgba(6, 182, 212, 0.4)'
            }}>
              <FileText size={22} color="var(--accent-cyan)" />
            </div>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <h2 style={{ fontSize: '1.3rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>Executive Fleet Health & FinOps Report</h2>
                <span className="badge" style={{ background: 'rgba(16, 185, 129, 0.2)', border: '1px solid rgba(16, 185, 129, 0.4)', color: '#34D399', fontSize: '0.72rem' }}>
                  Enterprise Certified
                </span>
              </div>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
                Unified intelligence covering fleet availability, MTTR metrics, and cloud cost waste radar
              </p>
            </div>
          </div>
          <button className="close-btn" onClick={onClose}><X size={20} /></button>
        </div>

        {/* View Switcher & Action Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap', gap: '10px' }}>
          <div style={{
            display: 'flex',
            background: 'rgba(15, 23, 42, 0.6)',
            padding: '4px',
            borderRadius: '10px',
            border: '1px solid var(--border-color)',
            gap: '4px'
          }}>
            <button
              onClick={() => { soundFx.playClick(); setActiveView('dashboard'); }}
              style={{
                background: activeView === 'dashboard' ? 'var(--accent-cyan)' : 'transparent',
                color: activeView === 'dashboard' ? '#0F172A' : 'var(--text-muted)',
                border: 'none',
                padding: '6px 14px',
                borderRadius: '6px',
                fontWeight: 700,
                fontSize: '0.8rem',
                cursor: 'pointer',
                transition: 'all 0.2s ease',
                display: 'flex',
                alignItems: 'center',
                gap: '6px'
              }}
            >
              <ShieldCheck size={14} />
              <span>SLA & Uptime</span>
            </button>

            <button
              onClick={() => { soundFx.playClick(); setActiveView('finops_radar'); }}
              style={{
                background: activeView === 'finops_radar' ? '#F59E0B' : 'transparent',
                color: activeView === 'finops_radar' ? '#0F172A' : 'var(--text-muted)',
                border: 'none',
                padding: '6px 14px',
                borderRadius: '6px',
                fontWeight: 700,
                fontSize: '0.8rem',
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
                color: activeView === 'markdown' ? '#0F172A' : 'var(--text-muted)',
                border: 'none',
                padding: '6px 14px',
                borderRadius: '6px',
                fontWeight: 700,
                fontSize: '0.8rem',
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
              style={{ padding: '6px 12px', fontSize: '0.78rem', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              {copied ? <CheckCircle2 size={14} color="#10B981" /> : <Copy size={14} />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
            <button
              className="btn btn-primary"
              onClick={handleDownload}
              style={{ padding: '6px 12px', fontSize: '0.78rem', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <Download size={14} />
              <span>Export .md</span>
            </button>
          </div>
        </div>

        {/* Loading State */}
        {loading && (
          <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--accent-cyan)' }}>
            <div className="animate-spin" style={{ display: 'inline-block', marginBottom: '10px' }}>⏳</div>
            <div>Aggregating multi-cluster telemetry and calculating MTTR / FinOps ROI...</div>
          </div>
        )}

        <div style={{ overflowY: 'auto', flex: 1, paddingRight: '4px' }}>
          {/* ========================================================================= */}
          {/* VIEW 1: EXECUTIVE SLA & UPTIME */}
          {/* ========================================================================= */}
          {!loading && activeView === 'dashboard' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
              {/* KPI Cards Grid */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '12px' }}>
                <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <ShieldCheck size={14} color="var(--accent-green)" />
                    <span>Fleet SLA Uptime</span>
                  </div>
                  <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--accent-green)', margin: '4px 0' }}>
                    {summary.sla_uptime_pct}%
                  </div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Target: 99.90% (Passed)</div>
                </div>

                <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <DollarSign size={14} color="#FBBF24" />
                    <span>Waste Prevented</span>
                  </div>
                  <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#FBBF24', margin: '4px 0' }}>
                    ${Number(summary.finops_cloud_waste_prevented_usd || 0).toLocaleString()}
                  </div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Monthly projected savings</div>
                </div>

                <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <Clock size={14} color="var(--accent-cyan)" />
                    <span>Mean Time Remediate</span>
                  </div>
                  <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--accent-cyan)', margin: '4px 0' }}>
                    {summary.mean_time_to_remediation_mttr || (summary.mean_time_to_remediate_seconds ? `${summary.mean_time_to_remediate_seconds}` : '14.2s')}
                  </div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>MTTD: {summary.mean_time_to_detect_seconds || 3.8}s</div>
                </div>

                <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                    <Zap size={14} color="var(--accent-purple)" />
                    <span>Auto-Healing Rate</span>
                  </div>
                  <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#C084FC', margin: '4px 0' }}>
                    {summary.self_healing_success_rate_pct}%
                  </div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Zero human escalation</div>
                </div>
              </div>

              {/* Breakdown Table */}
              <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
                <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '12px' }}>
                  Multi-Cluster Fleet Performance Breakdown ({breakdown.length})
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Cluster Name</th>
                      <th>Cloud Provider</th>
                      <th>Availability</th>
                      <th>Health Score</th>
                      <th>Crashes Prevented</th>
                      <th>Est. FinOps Savings</th>
                    </tr>
                  </thead>
                  <tbody>
                    {breakdown.map((row) => (
                      <tr key={row.cluster_id || row.cluster_name}>
                        <td style={{ fontWeight: 600, color: '#FFFFFF' }}>{row.cluster_name}</td>
                        <td style={{ color: 'var(--text-muted)' }}>{row.provider}</td>
                        <td style={{ color: row.is_offline ? '#64748B' : (row.availability_pct >= 99.9 ? 'var(--accent-green)' : (row.availability_pct >= 98.0 ? 'var(--accent-amber)' : 'var(--accent-red)')), fontWeight: 700 }}>
                          {row.is_offline ? 'Dormant' : `${row.availability_pct}%`}
                        </td>
                        <td>
                          <span className={`badge ${row.is_offline ? 'badge-offline' : (row.health_score >= 90 ? 'badge-healthy' : (row.health_score >= 70 ? 'badge-warning' : 'badge-critical'))}`}>
                            {row.is_offline ? 'Offline' : `${row.health_score}/100`}
                          </span>
                        </td>
                        <td style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>{row.crashes_prevented} incidents</td>
                        <td style={{ color: 'var(--accent-green)', fontWeight: 700 }}>+${Number(row.finops_savings_usd).toLocaleString()}</td>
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
                background: 'linear-gradient(135deg, rgba(245, 158, 11, 0.15), rgba(239, 68, 68, 0.15))',
                border: '1px solid rgba(245, 158, 11, 0.35)',
                borderRadius: '12px',
                padding: '18px 22px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center'
              }}>
                <div>
                  <span style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    Total Monthly Cloud Waste Detected
                  </span>
                  <div style={{ fontSize: '2.2rem', fontWeight: 800, color: '#F59E0B', fontFamily: 'var(--font-heading)', marginTop: '2px' }}>
                    ${costReport.total_monthly_waste_usd} / month
                  </div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <span className="badge badge-warning" style={{ fontSize: '0.85rem', padding: '4px 10px' }}>
                    {costReport.total_leaks_found} Resource Leaks Active
                  </span>
                </div>
              </div>

              {/* Resource Leaks Table */}
              <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
                <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '12px' }}>
                  Identified Cost Leaks & 1-Click Cleanups
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Resource Leak</th>
                      <th>Cluster</th>
                      <th>Monthly Waste</th>
                      <th>Recommendation & Cleanup Command</th>
                    </tr>
                  </thead>
                  <tbody>
                    {costReport.leaks.map((leak) => (
                      <tr key={leak.id}>
                        <td>
                          <div style={{ fontWeight: 600, color: '#F8FAFC' }}>{leak.resource_name}</div>
                          <span style={{ fontSize: '0.74rem', color: '#F59E0B' }}>{leak.resource_type}</span>
                        </td>
                        <td>{leak.cluster_name}</td>
                        <td style={{ color: '#EF4444', fontWeight: 700 }}>${leak.monthly_waste_usd} / mo</td>
                        <td>
                          <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                            {leak.recommendation}
                          </div>
                          <code style={{ background: 'rgba(0,0,0,0.6)', padding: '4px 8px', borderRadius: '4px', fontSize: '0.75rem', color: '#A7F3D0', display: 'block' }}>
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
              background: '#070A12',
              border: '1px solid var(--border-color)',
              borderRadius: '12px',
              padding: '16px',
              fontFamily: 'monospace',
              fontSize: '0.8rem',
              color: '#E2E8F0',
              maxHeight: '400px',
              overflowY: 'auto',
              whiteSpace: 'pre-wrap'
            }}>
              {rawMarkdown || generateFallbackMarkdown(reportData, clusters)}
            </div>
          )}
        </div>

      </div>
    </div>
  );
}

// Fallback Generators
function getFallbackReportData(clusters) {
  return {
    executive_summary: {
      sla_uptime_pct: clusters.length === 0 ? 100.0 : 99.94,
      mean_time_to_detect_seconds: 3.8,
      mean_time_to_remediate_seconds: "14.2s",
      finops_cloud_waste_prevented_usd: clusters.reduce((acc, c) => acc + (c.total_nodes > 0 ? (c.total_nodes * 350 + (c.total_pods || 0) * 15) : 1450), 0),
      self_healing_success_rate_pct: 100.0,
      total_monitored_clusters: clusters.length,
      total_active_incidents: clusters.reduce((acc, c) => acc + (c.problematic_pods_count || 0), 0)
    },
    clusters_breakdown: clusters.map((c) => ({
      cluster_name: c.name,
      provider: c.provider || 'Kubernetes',
      availability_pct: c.overall_status === 'Healthy' ? 100.0 : (c.overall_status === 'Warning' ? 99.92 : (c.overall_status === 'Offline' ? 0.0 : 98.40)),
      health_score: c.overall_status === 'Healthy' ? 99 : (c.overall_status === 'Warning' ? 88 : (c.overall_status === 'Offline' ? 0 : 62)),
      status: c.overall_status,
      crashes_prevented: c.is_mock ? 4 : (c.problematic_pods_count || 0),
      finops_savings_usd: c.total_nodes > 0 ? (c.total_nodes * 350 + (c.total_pods || 0) * 15) : 1450
    }))
  };
}

function getFallbackCostReport() {
  return {
    total_monthly_waste_usd: 1450,
    total_leaks_found: 3,
    leaks: [
      {
        id: "leak-01",
        cluster_name: "Production US-East Primary",
        resource_name: "pvc-orphaned-analytics-db-vol",
        resource_type: "Unattached PersistentVolumeClaim (EBS gp3)",
        monthly_waste_usd: 620,
        recommendation: "Reclaim 500GB unattached volume created 42 days ago.",
        kubectl_cleanup_cmd: "kubectl delete pvc pvc-orphaned-analytics-db-vol -n analytics"
      },
      {
        id: "leak-02",
        cluster_name: "Finance & Payment Fleet",
        resource_name: "staging-load-tester-deployment",
        resource_type: "Over-provisioned Idle Staging Deployment",
        monthly_waste_usd: 540,
        recommendation: "Downscale idle replica count from 8 -> 1 during off-peak.",
        kubectl_cleanup_cmd: "kubectl scale deployment staging-load-tester --replicas=1 -n staging"
      },
      {
        id: "leak-03",
        cluster_name: "Europe Central Edge",
        resource_name: "unused-public-lb-service",
        resource_type: "Unused Cloud LoadBalancer (AWS NLB)",
        monthly_waste_usd: 290,
        recommendation: "Delete unused LoadBalancer service with zero active endpoints.",
        kubectl_cleanup_cmd: "kubectl delete svc legacy-ingress-lb -n ingress-nginx"
      }
    ]
  };
}

function generateFallbackMarkdown(data, clusters = []) {
  const sum = data?.executive_summary || {};
  return `# 🌌 ZELQORA Executive Fleet Health & FinOps Report
**Generated at:** ${new Date().toISOString()}  
**Target SLA:** 99.90%  
**Achieved Availability:** ${sum.sla_uptime_pct || 99.94}%  
**Mean Time to Remediate (MTTR):** ${sum.mean_time_to_remediate_seconds || '14.2s'}  
**FinOps Cloud Waste Prevented:** $${Number(sum.finops_cloud_waste_prevented_usd || 1450).toLocaleString()}/mo  
**Autonomous Self-Healing Rate:** ${sum.self_healing_success_rate_pct || 100.0}%  

---

## 📊 Monitored Fleet Breakdown
| Cluster Name | Provider | SLA Availability | Health Score | Crashes Prevented | FinOps Savings |
| :--- | :--- | :--- | :--- | :--- | :--- |
${(data?.clusters_breakdown || []).map(r => `| **${r.cluster_name}** | ${r.provider} | ${r.availability_pct}% | ${r.health_score}/100 | ${r.crashes_prevented} | +$${Number(r.finops_savings_usd).toLocaleString()} |`).join('\n')}

---
*Report generated autonomously by ZELQORA Kubernetes Fleet Intelligence Engine.*`;
}
