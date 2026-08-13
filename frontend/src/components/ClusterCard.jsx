import React from 'react';
import { Server, AlertTriangle, ShieldCheck, Cpu, HardDrive } from 'lucide-react';

export default function ClusterCard({ cluster, onSelect }) {
  const isHealthy = cluster.overall_status === 'Healthy';
  const isWarning = cluster.overall_status === 'Warning';

  const badgeClass = isHealthy ? 'badge-healthy' : (isWarning ? 'badge-warning' : 'badge-critical');
  const dotClass = isHealthy ? 'healthy' : (isWarning ? 'warning' : 'critical');

  return (
    <div className="cluster-card" onClick={() => onSelect(cluster)}>
      <div>
        <div className="cluster-card-header">
          <div>
            <h3 className="cluster-name">{cluster.name}</h3>
            <span className="cluster-provider">{cluster.provider} • ID: {cluster.cluster_id}</span>
          </div>
          <div className={`badge ${badgeClass}`}>
            <span className={`pulse-dot ${dotClass}`}></span>
            {cluster.overall_status}
          </div>
        </div>

        <div className="cluster-metrics-row">
          <div className="metric-box">
            <div className="metric-box-val" style={{ color: cluster.ready_nodes === cluster.total_nodes ? '#10B981' : '#F59E0B' }}>
              {cluster.ready_nodes} / {cluster.total_nodes}
            </div>
            <div className="metric-box-lbl">Nodes Ready</div>
          </div>

          <div className="metric-box">
            <div className="metric-box-val">{cluster.total_pods}</div>
            <div className="metric-box-lbl">Total Pods</div>
          </div>

          <div className="metric-box">
            <div className="metric-box-val" style={{ color: cluster.problematic_pods_count > 0 ? '#EF4444' : '#10B981' }}>
              {cluster.problematic_pods_count}
            </div>
            <div className="metric-box-lbl">Pod Issues</div>
          </div>
        </div>

        {cluster.issues && cluster.issues.length > 0 ? (
          <div className="pod-crash-alert">
            <AlertTriangle size={18} color="#EF4444" />
            <div>
              <strong>{cluster.issues[0].status}</strong> in <em>{cluster.issues[0].namespace}</em>: {cluster.issues[0].pod_name}
            </div>
          </div>
        ) : (
          <div className="pod-crash-alert" style={{ background: 'rgba(16, 185, 129, 0.08)', border: '1px solid rgba(16, 185, 129, 0.2)', color: '#A7F3D0' }}>
            <ShieldCheck size={18} color="#10B981" />
            <div>All pods running normally across all namespaces</div>
          </div>
        )}
      </div>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '16px', fontSize: '0.78rem', color: 'var(--text-muted)' }}>
        <span>Last checked: {cluster.last_checked_at}</span>
        <button className="btn btn-secondary" style={{ padding: '4px 10px', fontSize: '0.75rem' }}>
          Inspect Telemetry →
        </button>
      </div>
    </div>
  );
}
