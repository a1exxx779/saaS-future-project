import React, { useState } from 'react';
import { Server, AlertOctagon, Layers, X, Cpu, HardDrive, AlertTriangle } from 'lucide-react';

export default function ClusterDetailModal({ cluster, onClose }) {
  const [activeTab, setActiveTab] = useState('issues'); // 'issues', 'nodes', 'namespaces'

  if (!cluster) return null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h2 style={{ fontSize: '1.4rem' }}>{cluster.name} — Detailed Inspection</h2>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Provider: {cluster.provider} • ID: {cluster.cluster_id} • Status: <span style={{ color: cluster.overall_status === 'Healthy' ? '#10B981' : '#EF4444', fontWeight: 600 }}>{cluster.overall_status}</span>
            </p>
          </div>
          <button className="close-btn" onClick={onClose}>
            <X size={20} />
          </button>
        </div>

        {/* Tab Selection */}
        <div style={{ display: 'flex', gap: '12px', marginBottom: '24px', borderBottom: '1px solid var(--border-color)', paddingBottom: '12px' }}>
          <button 
            className={`btn ${activeTab === 'issues' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('issues')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <AlertOctagon size={16} />
            Pod Issues ({cluster.problematic_pods_count})
          </button>
          <button 
            className={`btn ${activeTab === 'nodes' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('nodes')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <Server size={16} />
            Nodes ({cluster.total_nodes})
          </button>
          <button 
            className={`btn ${activeTab === 'namespaces' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('namespaces')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <Layers size={16} />
            Namespaces ({cluster.namespaces ? cluster.namespaces.length : 0})
          </button>
        </div>

        {/* Tab Content: Pod Issues */}
        {activeTab === 'issues' && (
          <div>
            {cluster.issues && cluster.issues.length > 0 ? (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Pod Name</th>
                    <th>Namespace</th>
                    <th>Failure Reason</th>
                    <th>Restarts</th>
                    <th>Container</th>
                    <th>Last Log Message / Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {cluster.issues.map((issue, idx) => (
                    <tr key={idx}>
                      <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{issue.pod_name}</td>
                      <td>
                        <span style={{ background: 'rgba(255,255,255,0.06)', padding: '2px 8px', borderRadius: '4px', fontSize: '0.8rem' }}>
                          {issue.namespace}
                        </span>
                      </td>
                      <td>
                        <span style={{ 
                          color: issue.status === 'CrashLoopBackOff' || issue.status === 'OOMKilled' ? '#EF4444' : '#F59E0B', 
                          fontWeight: 700,
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '4px'
                        }}>
                          <AlertTriangle size={14} />
                          {issue.status}
                        </span>
                      </td>
                      <td style={{ color: issue.restart_count > 10 ? '#EF4444' : '#F8FAFC', fontWeight: 700 }}>
                        {issue.restart_count}
                      </td>
                      <td>{issue.container_name}</td>
                      <td style={{ fontSize: '0.78rem', color: 'var(--text-muted)', maxWidth: '280px' }}>
                        {issue.message || issue.last_reason || "No detailed exit code recorded"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div style={{ textAlign: 'center', padding: '40px 20px', color: 'var(--text-muted)' }}>
                <p style={{ fontSize: '1.1rem', color: '#10B981', fontWeight: 600 }}>🎉 No pod crashes or errors detected!</p>
                <p style={{ fontSize: '0.85rem', marginTop: '6px' }}>All pods in this cluster are running smoothly.</p>
              </div>
            )}
          </div>
        )}

        {/* Tab Content: Nodes */}
        {activeTab === 'nodes' && (
          <table className="data-table">
            <thead>
              <tr>
                <th>Node Name</th>
                <th>Status</th>
                <th>Role</th>
                <th>Kubelet Version</th>
                <th>CPU Capacity</th>
                <th>RAM Capacity</th>
              </tr>
            </thead>
            <tbody>
              {cluster.nodes.map((node, idx) => (
                <tr key={idx}>
                  <td style={{ fontWeight: 600 }}>{node.name}</td>
                  <td>
                    <span className={`badge ${node.status === 'Ready' ? 'badge-healthy' : 'badge-critical'}`}>
                      {node.status}
                    </span>
                  </td>
                  <td>{node.role}</td>
                  <td>{node.kubelet_version}</td>
                  <td>{node.cpu_capacity} cores</td>
                  <td>{node.memory_capacity}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {/* Tab Content: Namespaces Usage */}
        {activeTab === 'namespaces' && (
          <table className="data-table">
            <thead>
              <tr>
                <th>Namespace</th>
                <th>Pod Count</th>
                <th>CPU Request / Usage</th>
                <th>Memory Request / Usage</th>
              </tr>
            </thead>
            <tbody>
              {cluster.namespaces && cluster.namespaces.map((ns, idx) => (
                <tr key={idx}>
                  <td style={{ fontWeight: 600 }}>{ns.namespace}</td>
                  <td>{ns.pod_count} pods</td>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <Cpu size={14} color="var(--accent-blue)" />
                      <span>{ns.cpu_usage_cores} cores / {ns.cpu_request_cores} requested</span>
                    </div>
                  </td>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <HardDrive size={14} color="var(--accent-purple)" />
                      <span>{ns.memory_usage_mb} MB / {ns.memory_request_mb} MB</span>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
