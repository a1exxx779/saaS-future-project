import React, { useState } from 'react';
import { Layers, ShieldCheck, Cpu, HardDrive } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { formatUsage, withoutRequestsNote } from '../utils/usage';

/**
 * @param {{
 *   clusters?: Array<object>,
 * }} props
 */
export default function NamespacesView({ clusters = [] }) {
  // Extract all namespaces across all connected clusters
  const allNamespaces = (clusters || []).flatMap(c => 
    (c.namespaces || []).map(ns => ({
      name: ns.namespace,
      clusterName: c.name,
      status: 'Active',
      podCount: ns.pod_count ?? 0,
      cpuRequest: `${ns.cpu_request_cores ?? 0} Cores${withoutRequestsNote(ns.pods_without_requests)}`,
      cpuUsage: formatUsage(ns.cpu_usage_cores, 'Cores'),
      memRequest: `${ns.memory_request_mb ?? 0} MiB${withoutRequestsNote(ns.pods_without_requests)}`,
      memUsage: formatUsage(ns.memory_usage_mb, 'MiB')
    }))
  );

  const [selectedNamespace, setSelectedNamespace] = useState(allNamespaces[0]?.name || 'default');

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '28px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '24px' }}>
        <div className="zq-row-md">
          <Layers size={26} color="var(--accent-purple)" />
          <div>
            <h3 style={{ fontSize: '1.3rem' }}>Multi-Tenant Namespace Isolation & Live Hierarchy</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Resource isolation, CPU/RAM quotas, and multi-tenant workload partitions</p>
          </div>
        </div>
      </div>

      {allNamespaces.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '50px 20px', color: 'var(--text-muted)' }}>
          <ShieldCheck size={36} color="var(--color-emerald-500)" style={{ margin: '0 auto 12px', display: 'block' }} />
          No active cluster namespaces detected. Connect a Kubernetes cluster or start the agent.
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: '300px 1fr', gap: '24px' }}>
          {/* Namespace List */}
          <div className="zq-stack-sm">
            {allNamespaces.map((ns, idx) => (
              <button
                key={`${ns.clusterName}-${ns.name}-${idx}`}
                onClick={() => { soundFx.playClick(); setSelectedNamespace(ns.name); }}
                style={{
                  padding: '14px 16px',
                  borderRadius: '10px',
                  background: selectedNamespace === ns.name ? 'rgba(var(--rgb-violet-500), 0.15)' : 'rgba(var(--rgb-black), 0.2)',
                  border: `1px solid ${selectedNamespace === ns.name ? 'var(--accent-purple)' : 'var(--border-color)'}`,
                  color: selectedNamespace === ns.name ? 'var(--color-white)' : 'var(--text-secondary)',
                  textAlign: 'left',
                  cursor: 'pointer',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center'
                }}
              >
                <div>
                  <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>{ns.name}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{ns.clusterName}</div>
                </div>
                <span className="badge badge-healthy" style={{ fontSize: '0.72rem' }}>{ns.podCount} Pods</span>
              </button>
            ))}
          </div>

          {/* Namespace Details */}
          {(() => {
            const current = allNamespaces.find(n => n.name === selectedNamespace) || allNamespaces[0];
            if (!current) return null;
            return (
              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '24px' }}>
                <h4 style={{ fontSize: '1.2rem', color: 'var(--color-white)', marginBottom: '16px' }}>Namespace: {current.name}</h4>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '16px' }}>
                  <div style={{ background: 'rgba(var(--rgb-white), 0.03)', padding: '16px', borderRadius: '8px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--accent-cyan)', marginBottom: '8px' }}>
                      <Cpu size={18} />
                      <span style={{ fontSize: '0.85rem', fontWeight: 600 }}>CPU Usage & Limit</span>
                    </div>
                    <div style={{ fontSize: '1.4rem', fontWeight: 800 }}>{current.cpuUsage}</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Requested: {current.cpuRequest}</div>
                  </div>
                  <div style={{ background: 'rgba(var(--rgb-white), 0.03)', padding: '16px', borderRadius: '8px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-amber-400)', marginBottom: '8px' }}>
                      <HardDrive size={18} />
                      <span style={{ fontSize: '0.85rem', fontWeight: 600 }}>RAM Usage & Limit</span>
                    </div>
                    <div style={{ fontSize: '1.4rem', fontWeight: 800 }}>{current.memUsage}</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Requested: {current.memRequest}</div>
                  </div>
                </div>
              </div>
            );
          })()}
        </div>
      )}
    </div>
  );
}
