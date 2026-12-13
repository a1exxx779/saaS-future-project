import React from 'react';
import type { ClusterOverview, PodIssue } from '../types/api';

export interface PodsPageProps {
  clusters: ClusterOverview[];
}

interface FlattenedIssue extends PodIssue {
  clusterName: string;
}

export default function PodsPage({ clusters = [] }: PodsPageProps) {
  const safeClusters = Array.isArray(clusters) ? clusters : [];
  const issues: FlattenedIssue[] = safeClusters.flatMap((c) =>
    (c.issues || []).map((i) => ({ ...i, clusterName: c.name }))
  );

  return (
    <div className="zq-page-card">
      <h3 className="zq-page-title">Failing Pod Sentinel</h3>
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
              <td colSpan={6} className="zq-empty-cell">
                <span aria-hidden="true">🟢</span> Zero failing pods across all connected clusters.
              </td>
            </tr>
          ) : (
            issues.map((pod, idx) => (
              <tr key={`${pod.clusterName}-${pod.namespace}-${pod.pod_name}-${idx}`}>
                <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{pod.pod_name}</td>
                <td style={{ color: 'var(--text-secondary)' }}>{pod.clusterName}</td>
                <td>{pod.namespace}</td>
                <td>
                  <span className="badge badge-critical">{pod.status}</span>
                </td>
                <td style={{ color: 'var(--status-critical)', fontWeight: 700 }}>
                  {pod.restart_count ?? 0}
                </td>
                <td>
                  <code style={{ fontSize: 'var(--text-xs)', color: 'var(--text-code)', fontFamily: 'var(--font-mono)' }}>
                    kubectl describe pod {pod.pod_name} -n {pod.namespace}
                  </code>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
