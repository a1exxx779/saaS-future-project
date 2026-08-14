import React from 'react';

export default function NodesPage({ clusters }) {
  const nodes = clusters.flatMap(c => (c.nodes || []).map(n => ({ ...n, clusterName: c.name })));

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
      <h3 style={{ fontSize: '1.2rem', marginBottom: '16px' }}>Nodes Capacity & Kubelet Versions</h3>
      <table className="data-table">
        <thead>
          <tr>
            <th>Node Name</th>
            <th>Status</th>
            <th>Cluster</th>
            <th>Role</th>
            <th>Kubelet Version</th>
            <th>CPU Capacity</th>
            <th>RAM Capacity</th>
          </tr>
        </thead>
        <tbody>
          {nodes.length === 0 ? (
            <tr>
              <td colSpan="7" style={{ textAlign: 'center', padding: '40px', color: 'var(--text-muted)' }}>
                No connected cluster nodes found. Connect a cluster or run agent.py.
              </td>
            </tr>
          ) : (
            nodes.map((node, idx) => (
              <tr key={idx}>
                <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{node.name}</td>
                <td><span className={`badge badge-${node.status === 'Ready' ? 'healthy' : 'warning'}`}>{node.status}</span></td>
                <td>{node.clusterName}</td>
                <td>{node.role || 'worker'}</td>
                <td>{node.kubelet_version || 'v1.29.0'}</td>
                <td>{node.cpu_capacity || '4 cores'}</td>
                <td>{node.memory_capacity || '16Gi'}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
