import React from 'react';
import { FileText, DollarSign } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function ReportsPage({ clusters, setShowReportModal, setShowCostRadarModal }) {
  const totalPods = clusters.reduce((acc, c) => acc + (c.total_pods || 0), 0);
  const totalNodes = clusters.reduce((acc, c) => acc + (c.total_nodes || 0), 0);
  const readyNodes = clusters.reduce((acc, c) => acc + (c.ready_nodes || 0), 0);
  const activeIncidents = clusters.reduce((acc, c) => acc + (c.problematic_pods_count || 0), 0);

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px', flexWrap: 'wrap', gap: '12px' }}>
        <div className="zq-row-md">
          <FileText size={24} color="var(--color-emerald-400)" />
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800 }}>Executive Fleet Reports</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Measured incidents, recovery times, remediation results and idle-cost estimates</p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          {setShowCostRadarModal && (
            <button
              className="btn btn-secondary"
              onClick={() => { soundFx.playClick(); setShowCostRadarModal(true); }}
              style={{ display: 'flex', alignItems: 'center', gap: '6px', borderColor: 'rgba(var(--rgb-emerald-500), 0.45)', color: 'var(--color-emerald-400)' }}
            >
              <DollarSign size={15} />
              <span>Live Cost Radar & Cloud Pricing</span>
            </button>
          )}
          <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowReportModal(true); }} style={{ background: 'linear-gradient(135deg, var(--color-cyan-500), var(--color-blue-500))' }}>
            Open Interactive Report Suite
          </button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '14px', marginBottom: '24px' }}>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Monitored Clusters</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--color-emerald-400)', marginTop: '4px' }}>
            {clusters.length}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Connected to this workspace</div>
        </div>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Connected Fleet Pods</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--color-amber-400)', marginTop: '4px' }}>
            {totalPods}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Live active containers</div>
        </div>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Fleet Compute Nodes</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--accent-cyan)', marginTop: '4px' }}>
            {totalNodes}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{readyNodes} Ready Nodes</div>
        </div>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Active Incidents</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: activeIncidents > 0 ? 'var(--color-red-500)' : 'var(--color-emerald-500)', marginTop: '4px' }}>
            {activeIncidents}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Real-time cluster alerts</div>
        </div>
      </div>
    </div>
  );
}
