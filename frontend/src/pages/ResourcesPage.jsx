import React, { useState, useEffect, useCallback } from 'react';
import { Cpu, GitCommit, RefreshCw, Layers } from 'lucide-react';
import HealthMatrix from '../components/HealthMatrix';
import { apiFetch } from '../api/client';

const CHANGE_BADGE_COLORS = {
  image_update: { bg: 'rgba(var(--rgb-blue-500), 0.18)', border: 'rgba(var(--rgb-blue-500), 0.45)', color: 'var(--color-blue-300)', label: 'Image Update' },
  deployment_revision: { bg: 'rgba(var(--rgb-violet-500), 0.18)', border: 'rgba(var(--rgb-violet-500), 0.45)', color: 'var(--color-violet-300)', label: 'Deployment Revision' },
  configmap_update: { bg: 'rgba(var(--rgb-emerald-500), 0.18)', border: 'rgba(var(--rgb-emerald-500), 0.45)', color: 'var(--color-emerald-300)', label: 'ConfigMap Hash' },
  spec_template_update: { bg: 'rgba(var(--rgb-amber-500), 0.18)', border: 'rgba(var(--rgb-amber-500), 0.45)', color: 'var(--color-amber-300)', label: 'PodSpec Template' },
};

export default function ResourcesPage({ clusters }) {
  const [selectedClusterId, setSelectedClusterId] = useState('');
  const [changes, setChanges] = useState([]);
  const [loadingChanges, setLoadingChanges] = useState(false);

  const validSelectedId = clusters?.some((c) => (c.cluster_id || c.id) === selectedClusterId)
    ? selectedClusterId
    : '';
  const effectiveClusterId = validSelectedId || clusters?.[0]?.cluster_id || clusters?.[0]?.id || '';

  const fetchChanges = useCallback(async () => {
    if (!effectiveClusterId) {
      setChanges([]);
      return;
    }
    setLoadingChanges(true);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(effectiveClusterId)}/changes`);
      if (res.ok) {
        const data = await res.json();
        setChanges(data.changes || []);
      }
    } catch (err) {
      console.warn('Failed to fetch workload changes:', err);
    } finally {
      setLoadingChanges(false);
    }
  }, [effectiveClusterId]);

  useEffect(() => {
    fetchChanges();
  }, [fetchChanges]);

  return (
    <div className="zq-stack-lg">
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '28px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '20px' }}>
          <Cpu size={24} color="var(--accent-cyan)" />
          <div>
            <h3 style={{ fontSize: '1.3rem' }}>Fleet Resource Utilization & Quotas</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Global CPU, RAM, Network Packet RX/TX, and Persistent Volume Storage</p>
          </div>
        </div>

        <div className="analytics-grid">
          <HealthMatrix clusterCount={clusters.length} />
          <div className="analytics-card">
            <h4 style={{ fontSize: '0.95rem', color: 'var(--color-white)', marginBottom: '14px' }}>Connected Cluster Allocations</h4>
            {clusters.length === 0 ? (
              <div style={{ padding: '20px 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.82rem' }}>
                No clusters connected.
              </div>
            ) : (
              <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                {clusters.map((c, i) => (
                  <li key={c.cluster_id || c.id || i} style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span>{c.name} ({c.total_nodes} Nodes)</span>
                    <strong style={{ color: 'var(--color-emerald-500)' }}>{c.total_pods} Active Pods</strong>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      {/* Deployment Revision & ConfigMap Change Tracking Feed */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px 28px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap', gap: '12px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <GitCommit size={22} color="var(--color-violet-500)" />
            <div>
              <h3 style={{ fontSize: '1.15rem', margin: 0 }}>Deployment Revision & ConfigMap Change Tracking</h3>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0 }}>
                Tracks Deployment rollouts, SHA-256 ConfigMap content updates, container image swaps, and PodSpec mutations
              </p>
            </div>
          </div>

          <div className="zq-row">
            {clusters.length > 0 && (
              <select
                aria-label="Cluster"
                className="form-input"
                style={{ width: '200px', padding: '6px 10px', fontSize: '0.82rem' }}
                value={effectiveClusterId}
                onChange={(e) => setSelectedClusterId(e.target.value)}
              >
                {clusters.map((c) => {
                  const cid = c.cluster_id || c.id;
                  return (
                    <option key={cid} value={cid}>
                      {c.name}
                    </option>
                  );
                })}
              </select>
            )}
            <button type="button" className="btn btn-secondary" onClick={fetchChanges} disabled={loadingChanges || !effectiveClusterId}>
              <RefreshCw size={14} /> {loadingChanges ? 'Loading...' : 'Refresh'}
            </button>
          </div>
        </div>

        <table className="data-table">
          <thead>
            <tr>
              <th>Change Type</th>
              <th>Namespace / Workload</th>
              <th>Previous → New State</th>
              <th>Timestamp</th>
            </tr>
          </thead>
          <tbody>
            {changes.length === 0 ? (
              <tr>
                <td colSpan={4} style={{ textAlign: 'center', padding: '22px', color: 'var(--text-muted)' }}>
                  No recent Deployment revision, ConfigMap hash, or container image diffs recorded for this cluster.
                </td>
              </tr>
            ) : (
              changes.map((chg) => {
                const badge = CHANGE_BADGE_COLORS[chg.change_type] || {
                  bg: 'rgba(var(--rgb-slate-400), 0.18)',
                  border: 'rgba(var(--rgb-slate-400), 0.4)',
                  color: 'var(--color-slate-300)',
                  label: chg.change_type || 'Change',
                };
                return (
                  <tr key={chg.id}>
                    <td>
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '5px',
                          padding: '3px 9px',
                          borderRadius: '999px',
                          fontSize: '0.74rem',
                          fontWeight: 700,
                          background: badge.bg,
                          border: `1px solid ${badge.border}`,
                          color: badge.color,
                        }}
                      >
                        <Layers size={11} /> {badge.label}
                      </span>
                    </td>
                    <td>
                      <code>{chg.namespace || 'default'}/{chg.pod_name}</code>
                    </td>
                    <td style={{ fontSize: '0.82rem' }}>
                      {chg.previous_value && chg.new_value
                        ? `${chg.previous_value} → ${chg.new_value}`
                        : chg.diff}
                    </td>
                    <td style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{chg.ts}</td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
