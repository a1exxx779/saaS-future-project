import React, { useState, useEffect } from 'react';
import { GitBranch, GitCommit, RefreshCw, FolderGit2, CheckCircle2 } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function GitOpsPage({ clusters, setShowGitOpsModal }) {
  const [activeBranch, setActiveBranch] = useState('main');
  const [repoUrl, setRepoUrl] = useState('github.com/a1exxx779/saaS-future-project');
  const [availableBranches, setAvailableBranches] = useState(['main', 'develop', 'master', 'staging', 'release/v1.0']);

  useEffect(() => {
    fetch('/api/v1/gitops/config')
      .then(res => res.json())
      .then(data => {
        if (data.target_branch) setActiveBranch(data.target_branch);
        if (data.repo_url) setRepoUrl(data.repo_url);
        if (data.available_branches) setAvailableBranches(data.available_branches);
      })
      .catch(err => console.warn('GitOps config fetch error:', err));
  }, []);

  const handleSwitchBranch = (branch) => {
    soundFx.playClick();
    setActiveBranch(branch);
    fetch('/api/v1/gitops/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_branch: branch })
    }).catch(e => console.warn(e));
  };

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

      {/* Target Branch Switcher Ribbon */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: '12px',
        background: 'rgba(15, 23, 42, 0.8)',
        border: '1px solid rgba(139, 92, 246, 0.3)',
        borderRadius: '12px',
        padding: '12px 16px',
        marginBottom: '20px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <FolderGit2 size={16} color="var(--accent-purple)" />
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Target Repository:</span>
          <code style={{ fontSize: '0.82rem', color: 'var(--accent-cyan)' }}>{repoUrl}</code>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <GitCommit size={15} color="#34D399" />
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Target Branch:</span>
          <div style={{ display: 'flex', gap: '6px' }}>
            {availableBranches.map(b => (
              <button
                key={b}
                onClick={() => handleSwitchBranch(b)}
                style={{
                  background: activeBranch === b ? 'linear-gradient(135deg, rgba(16, 185, 129, 0.25), rgba(6, 182, 212, 0.25))' : 'rgba(0, 0, 0, 0.4)',
                  border: `1px solid ${activeBranch === b ? '#10B981' : 'var(--border-color)'}`,
                  color: activeBranch === b ? '#34D399' : 'var(--text-muted)',
                  padding: '4px 10px',
                  borderRadius: '6px',
                  fontSize: '0.75rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  transition: 'all 0.2s ease'
                }}
              >
                {b}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '16px', marginBottom: '20px' }}>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Active Target Branch</div>
          <div style={{ fontSize: '1.2rem', fontWeight: 800, color: 'var(--accent-cyan)', fontFamily: 'monospace', marginTop: '4px' }}>
            {activeBranch} @ origin/{activeBranch}
          </div>
        </div>
        <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Engine Compatibility</div>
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
            <th>Git Status ({activeBranch})</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {drifts.length === 0 ? (
            <tr>
              <td colSpan="6" style={{ textAlign: 'center', padding: '30px', color: 'var(--text-muted)' }}>
                🟢 Zero configuration drift detected. Fleet GitOps state is 100% synchronized with branch <code>'{activeBranch}'</code>.
              </td>
            </tr>
          ) : (
            drifts.map((drift, idx) => (
              <tr key={idx}>
                <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{drift.clusterName}</td>
                <td>{drift.namespace}</td>
                <td>{drift.pod_name}</td>
                <td><span className="badge badge-warning">{drift.status}</span></td>
                <td><span style={{ color: '#FBBF24', fontWeight: 600 }}>Drift Detected vs '{activeBranch}'</span></td>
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
