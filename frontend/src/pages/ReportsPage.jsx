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
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <FileText size={24} color="#34D399" />
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800 }}>Executive SLA & FinOps Fleet Health Reports</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Multi-tenant availability benchmarks, MTTR metrics, and cloud waste calculations</p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          {setShowCostRadarModal && (
            <button
              className="btn btn-secondary"
              onClick={() => { soundFx.playClick(); setShowCostRadarModal(true); }}
              style={{ display: 'flex', alignItems: 'center', gap: '6px', borderColor: 'rgba(16, 185, 129, 0.45)', color: '#34D399' }}
            >
              <DollarSign size={15} />
              <span>Live Cost Radar & Cloud Pricing</span>
            </button>
          )}
          <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowReportModal(true); }} style={{ background: 'linear-gradient(135deg, #06B6D4, #3B82F6)' }}>
            Open Interactive Report Suite
          </button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '14px', marginBottom: '24px' }}>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Fleet SLA Uptime</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#34D399', marginTop: '4px' }}>
            {clusters.length === 0 ? '100%' : `${(100 - (activeIncidents * 0.02)).toFixed(2)}%`}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Target: 99.90%</div>
        </div>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Connected Fleet Pods</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#FBBF24', marginTop: '4px' }}>
            {totalPods}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Live active containers</div>
        </div>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Fleet Compute Nodes</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--accent-cyan)', marginTop: '4px' }}>
            {totalNodes}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{readyNodes} Ready Nodes</div>
        </div>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Active Incidents</div>
          <div style={{ fontSize: '1.8rem', fontWeight: 800, color: activeIncidents > 0 ? '#EF4444' : '#10B981', marginTop: '4px' }}>
            {activeIncidents}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Real-time cluster alerts</div>
        </div>
      </div>
    </div>
  );
}
