import React from 'react';

export default function PodsPage({ clusters }) {
  const issues = clusters.flatMap(c => (c.issues || []).map(i => ({ ...i, clusterName: c.name })));

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
      <h3 style={{ fontSize: '1.2rem', marginBottom: '16px' }}>Failing Pod Sentinel</h3>
      <table className="data-table">
        <thead>
          <tr>
            <th>Pod Name</th>
            <th>Cluster</th>
            <th>Namespace</th>
            <th>Status</th>
            <th>Restarts</th>
            <th>AI Copilot Fix</th>
          </tr>
        </thead>
        <tbody>
          {issues.length === 0 ? (
            <tr>
              <td colSpan="6" style={{ textAlign: 'center', padding: '40px', color: 'var(--text-muted)' }}>
                🟢 Zero failing pods across all connected clusters.
              </td>
            </tr>
          ) : (
            issues.map((pod, idx) => (
              <tr key={idx}>
                <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{pod.pod_name}</td>
                <td style={{ color: 'var(--text-secondary)' }}>{pod.clusterName}</td>
                <td>{pod.namespace}</td>
                <td><span className="badge badge-critical">{pod.status}</span></td>
                <td style={{ color: '#EF4444', fontWeight: 700 }}>{pod.restart_count || 1}</td>
                <td><code style={{ fontSize: '0.78rem', color: '#A7F3D0' }}>kubectl describe pod {pod.pod_name} -n {pod.namespace}</code></td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
