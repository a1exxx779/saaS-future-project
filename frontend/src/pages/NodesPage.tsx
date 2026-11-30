import React from 'react';
import type { ClusterOverview, NodeStatus } from '../types/api';

export interface NodesPageProps {
  clusters: ClusterOverview[];
}

interface FlattenedNode extends NodeStatus {
  clusterName: string;
}

export default function NodesPage({ clusters = [] }: NodesPageProps) {
  const safeClusters = Array.isArray(clusters) ? clusters : [];
  const nodes: FlattenedNode[] = safeClusters.flatMap((c) =>
    (c.nodes || []).map((n) => ({ ...n, clusterName: c.name }))
  );

  return (
    <div className="zq-page-card">
      <h3 className="zq-page-title">Nodes Capacity &amp; Kubelet Versions</h3>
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
              <td colSpan={7} className="zq-empty-cell">
                No connected cluster nodes found. Connect a cluster or run agent.py.
              </td>
            </tr>
          ) : (
            nodes.map((node, idx) => (
              <tr key={`${node.clusterName}-${node.name}-${idx}`}>
                <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{node.name}</td>
                <td>
                  <span className={`badge badge-${node.status === 'Ready' ? 'healthy' : 'warning'}`}>
                    {node.status}
                  </span>
                </td>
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
