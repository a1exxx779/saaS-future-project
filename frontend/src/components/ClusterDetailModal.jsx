import React, { useState } from 'react';
import { Server, AlertOctagon, Layers, X, Cpu, HardDrive, AlertTriangle, Bot, Copy, Check, ShieldAlert } from 'lucide-react';

export default function ClusterDetailModal({ cluster, onClose }) {
  const [activeTab, setActiveTab] = useState('issues');
  const [copiedCmd, setCopiedCmd] = useState(null);

  if (!cluster) return null;

  const handleCopyCmd = (cmd, idx) => {
    navigator.clipboard.writeText(cmd);
    setCopiedCmd(idx);
    setTimeout(() => setCopiedCmd(null), 3000);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '960px' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h2 style={{ fontSize: '1.4rem' }}>{cluster.name} — Fleet Telemetry Inspector</h2>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Provider: {cluster.provider} • ID: {cluster.cluster_id} • Status: <span style={{ color: cluster.overall_status === 'Healthy' ? '#10B981' : '#EF4444', fontWeight: 600 }}>{cluster.overall_status}</span>
            </p>
          </div>
          <button className="close-btn" onClick={onClose}>
            <X size={20} />
          </button>
        </div>

        {/* Blast Radius Dependency Chain */}
        {cluster.issues && cluster.issues.length > 0 && (
          <div style={{
            background: 'rgba(0,0,0,0.4)',
            border: '1px solid var(--border-color)',
            borderRadius: '12px',
            padding: '16px 20px',
            marginBottom: '24px'
          }}>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '10px', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <ShieldAlert size={14} color="#F59E0B" />
              ZELQORA Incident Blast Radius & Dependency Flow:
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', fontSize: '0.85rem', fontWeight: 600 }}>
              <span style={{ background: 'rgba(59, 130, 246, 0.15)', border: '1px solid rgba(59, 130, 246, 0.3)', color: '#60A5FA', padding: '4px 10px', borderRadius: '6px' }}>
                Ingress Gateway 🟢
              </span>
              <span style={{ color: 'var(--text-muted)' }}>➔</span>
              <span style={{ background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.3)', color: '#34D399', padding: '4px 10px', borderRadius: '6px' }}>
                Auth Service 🟢
              </span>
              <span style={{ color: 'var(--text-muted)' }}>➔</span>
              <span style={{ background: 'rgba(239, 68, 68, 0.2)', border: '1px solid rgba(239, 68, 68, 0.4)', color: '#FCA5A5', padding: '4px 10px', borderRadius: '6px', boxShadow: '0 0 10px rgba(239, 68, 68, 0.3)' }}>
                {cluster.issues[0].pod_name.split('-')[0] || 'Payment API'} 🔴 (AFFECTED)
              </span>
              <span style={{ color: 'var(--text-muted)' }}>➔</span>
              <span style={{ background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.3)', color: '#34D399', padding: '4px 10px', borderRadius: '6px' }}>
                PostgreSQL DB 🟢
              </span>
            </div>
          </div>
        )}

        {/* Tab Selection */}
        <div style={{ display: 'flex', gap: '12px', marginBottom: '24px', borderBottom: '1px solid var(--border-color)', paddingBottom: '12px' }}>
          <button 
            className={`btn ${activeTab === 'issues' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('issues')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <AlertOctagon size={16} />
            Pod Issues & AI Fixes ({cluster.problematic_pods_count})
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

        {/* Tab Content: Pod Issues & AI Copilot Fixes */}
        {activeTab === 'issues' && (
          <div>
            {cluster.issues && cluster.issues.length > 0 ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                {cluster.issues.map((issue, idx) => {
                  const fixCmd = `kubectl set resources deployment/${issue.pod_name.split('-')[0]} -n ${issue.namespace} --limits=memory=1Gi`;
                  return (
                    <div key={idx} style={{
                      background: 'rgba(17, 23, 38, 0.9)',
                      border: '1px solid var(--border-color)',
                      borderRadius: '12px',
                      padding: '20px'
                    }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '12px' }}>
                        <div>
                          <span style={{ color: '#EF4444', fontWeight: 700, fontSize: '1.05rem', display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                            <AlertTriangle size={18} />
                            {issue.status}
                          </span>
                          <span style={{ marginLeft: '10px', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                            in namespace <em>{issue.namespace}</em> • Restarts: {issue.restart_count}
                          </span>
                          <div style={{ fontWeight: 600, color: '#F8FAFC', marginTop: '4px', fontSize: '1rem' }}>
                            {issue.pod_name}
                          </div>
                        </div>
                        <span className="badge badge-critical">CRITICAL</span>
                      </div>

                      {/* AI Root Cause Box */}
                      <div style={{
                        background: 'linear-gradient(135deg, rgba(59, 130, 246, 0.1), rgba(139, 92, 246, 0.1))',
                        border: '1px solid rgba(59, 130, 246, 0.25)',
                        borderRadius: '8px',
                        padding: '14px',
                        marginTop: '12px'
                      }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem', color: '#60A5FA', fontWeight: 600, marginBottom: '6px' }}>
                          <Bot size={18} color="var(--accent-cyan)" />
                          ZELQORA AI Root-Cause Diagnosis & 1-Liner Fix:
                        </div>
                        <p style={{ fontSize: '0.85rem', color: 'var(--text-primary)', marginBottom: '10px' }}>
                          {issue.message || "Container exceeded memory allocation during runtime. Heap memory limits reached."}
                        </p>

                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: 'rgba(0,0,0,0.6)', padding: '10px 14px', borderRadius: '6px' }}>
                          <code style={{ fontSize: '0.82rem', color: '#A7F3D0', fontFamily: 'monospace' }}>
                            {fixCmd}
                          </code>
                          <button 
                            className="btn btn-secondary" 
                            onClick={() => handleCopyCmd(fixCmd, idx)}
                            style={{ padding: '4px 10px', fontSize: '0.75rem' }}
                          >
                            {copiedCmd === idx ? <Check size={14} color="#10B981" /> : <Copy size={14} />}
                            <span>{copiedCmd === idx ? "Copied!" : "Copy 1-Liner"}</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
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
