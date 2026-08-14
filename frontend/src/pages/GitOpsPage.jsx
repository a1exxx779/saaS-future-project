import React from 'react';
import { GitBranch } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function GitOpsPage({ clusters, setShowGitOpsModal }) {
  const drifts = clusters.flatMap(c => (c.issues || []).map(i => ({ ...i, clusterName: c.name })));

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <GitBranch size={24} color="var(--accent-cyan)" />
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800 }}>GitOps Continuous Reconciliation Engine</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>ArgoCD & Flux Multi-Cluster Drift Sentinel</p>
          </div>
        </div>
        <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowGitOpsModal(true); }}>
          Launch Interactive Drift Sentinel Modal
        </button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '16px', marginBottom: '20px' }}>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Target Git Source</div>
          <div style={{ fontSize: '1.2rem', fontWeight: 800, color: 'var(--accent-cyan)', fontFamily: 'monospace', marginTop: '4px' }}>github.com/a1exxx779/saaS-future-project</div>
        </div>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Engine Type</div>
          <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#C084FC', marginTop: '4px' }}>ArgoCD & Flux v2.10</div>
        </div>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Continuous Sync Rate</div>
          <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#10B981', marginTop: '4px' }}>Every 30 seconds</div>
        </div>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>Cluster</th>
            <th>Namespace</th>
            <th>Resource</th>
            <th>Drift Type</th>
            <th>Git Status</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {drifts.length === 0 ? (
            <tr>
              <td colSpan="6" style={{ textAlign: 'center', padding: '30px', color: 'var(--text-muted)' }}>
                🟢 Zero configuration drift detected. Fleet GitOps state is 100% synchronized with Git repository.
              </td>
            </tr>
          ) : (
            drifts.map((drift, idx) => (
              <tr key={idx}>
                <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{drift.clusterName}</td>
                <td>{drift.namespace}</td>
                <td>{drift.pod_name}</td>
                <td><span className="badge badge-warning">{drift.status}</span></td>
                <td><span style={{ color: '#FBBF24', fontWeight: 600 }}>Drift Detected</span></td>
                <td>
                  <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowGitOpsModal(true); }} style={{ padding: '4px 12px', fontSize: '0.8rem' }}>
                    Reconcile
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
