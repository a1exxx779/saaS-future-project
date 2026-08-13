import React, { useState } from 'react';
import { Layers, ShieldCheck, AlertTriangle, Trash2, Cpu, HardDrive } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function NamespacesView() {
  const [selectedNamespace, setSelectedNamespace] = useState('finance');
  const [namespaces, setNamespaces] = useState([
    {
      name: 'finance',
      status: 'Active',
      podCount: 14,
      crashingPods: 1,
      cpuRequest: '3.2 Cores',
      cpuLimit: '6.0 Cores',
      cpuUsagePct: 53,
      memRequest: '8.4 GiB',
      memLimit: '16.0 GiB',
      memUsagePct: 52,
      labels: 'team=fintech, env=production',
      tenant: 'Payment Gateway Squad'
    },
    {
      name: 'identity',
      status: 'Active',
      podCount: 8,
      crashingPods: 1,
      cpuRequest: '1.5 Cores',
      cpuLimit: '4.0 Cores',
      cpuUsagePct: 37,
      memRequest: '3.2 GiB',
      memLimit: '8.0 GiB',
      memUsagePct: 40,
      labels: 'team=security, env=production',
      tenant: 'IAM & OAuth Core'
    },
    {
      name: 'analytics',
      status: 'Active',
      podCount: 22,
      crashingPods: 0,
      cpuRequest: '7.8 Cores',
      cpuLimit: '12.0 Cores',
      cpuUsagePct: 65,
      memRequest: '24.0 GiB',
      memLimit: '32.0 GiB',
      memUsagePct: 75,
      labels: 'team=data, env=production',
      tenant: 'BigData Spark Engine'
    },
    {
      name: 'ingress-nginx',
      status: 'Active',
      podCount: 4,
      crashingPods: 0,
      cpuRequest: '2.0 Cores',
      cpuLimit: '4.0 Cores',
      cpuUsagePct: 50,
      memRequest: '4.0 GiB',
      memLimit: '8.0 GiB',
      memUsagePct: 50,
      labels: 'app=ingress, env=production',
      tenant: 'Platform Edge Traffic'
    },
    {
      name: 'default',
      status: 'Active',
      podCount: 6,
      crashingPods: 0,
      cpuRequest: '0.8 Cores',
      cpuLimit: '2.0 Cores',
      cpuUsagePct: 40,
      memRequest: '1.2 GiB',
      memLimit: '4.0 GiB',
      memUsagePct: 30,
      labels: 'env=staging',
      tenant: 'General Staging Workloads'
    },
    {
      name: 'kube-system',
      status: 'Active',
      podCount: 18,
      crashingPods: 0,
      cpuRequest: '4.0 Cores',
      cpuLimit: '8.0 Cores',
      cpuUsagePct: 50,
      memRequest: '6.0 GiB',
      memLimit: '12.0 GiB',
      memUsagePct: 50,
      labels: 'k8s=core',
      tenant: 'Control Plane & CoreDNS'
    }
  ]);

  const handleSelect = (ns) => {
    soundFx.playClick();
    setSelectedNamespace(ns.name);
  };

  const activeNs = namespaces.find(n => n.name === selectedNamespace) || namespaces[0];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
      {/* Header */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '8px' }}>
          <Layers size={24} color="var(--accent-purple)" />
          <div>
            <h3 style={{ fontSize: '1.3rem', color: '#FFFFFF' }}>Multi-Tenant Namespace Isolation & Quotas</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
              Inspect ResourceQuotas, tenant boundaries, LimitRanges, and pod distribution
            </p>
          </div>
        </div>
      </div>

      {/* Main Grid: Left Namespace List, Right Detail */}
      <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1.8fr', gap: '20px' }}>
        {/* Left: Namespace List Table */}
        <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '20px' }}>
          <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', marginBottom: '14px' }}>Active Namespaces ({namespaces.length})</h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {namespaces.map((ns) => (
              <div 
                key={ns.name}
                onClick={() => handleSelect(ns)}
                style={{
                  padding: '12px 16px',
                  borderRadius: '10px',
                  background: selectedNamespace === ns.name ? 'rgba(139, 92, 246, 0.15)' : 'rgba(0,0,0,0.2)',
                  border: `1px solid ${selectedNamespace === ns.name ? 'var(--accent-purple)' : 'var(--border-color)'}`,
                  cursor: 'pointer',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  transition: 'all 0.2s ease'
                }}
              >
                <div>
                  <div style={{ fontWeight: 700, color: '#FFFFFF', fontSize: '0.88rem' }}>{ns.name}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{ns.tenant}</div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  {ns.crashingPods > 0 ? (
                    <span className="badge badge-critical" style={{ fontSize: '0.72rem' }}>{ns.crashingPods} Issue</span>
                  ) : (
                    <span className="badge badge-healthy" style={{ fontSize: '0.72rem' }}>{ns.podCount} Pods</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Right: Selected Namespace Detail & Quota Guages */}
        <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
            <div>
              <h4 style={{ fontSize: '1.2rem', color: '#FFFFFF' }}>Namespace: <span style={{ color: 'var(--accent-cyan)' }}>{activeNs.name}</span></h4>
              <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>{activeNs.tenant} • {activeNs.labels}</div>
            </div>
            <span className="badge badge-healthy" style={{ padding: '6px 12px' }}>{activeNs.status}</span>
          </div>

          {/* Quota Progress Cards */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px', marginBottom: '24px' }}>
            {/* CPU Quota */}
            <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', padding: '16px', borderRadius: '12px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                <Cpu size={18} color="var(--accent-blue)" />
                <span style={{ fontSize: '0.85rem', fontWeight: 600, color: '#FFFFFF' }}>CPU Quota & Limits</span>
              </div>
              <div style={{ fontSize: '1.2rem', fontWeight: 800, color: 'var(--accent-blue)', marginBottom: '4px' }}>
                {activeNs.cpuRequest} / {activeNs.cpuLimit}
              </div>
              <div style={{ height: '6px', background: 'rgba(255,255,255,0.1)', borderRadius: '3px', overflow: 'hidden' }}>
                <div style={{ width: `${activeNs.cpuUsagePct}%`, height: '100%', background: 'linear-gradient(90deg, #3B82F6, #8B5CF6)', borderRadius: '3px' }} />
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '4px' }}>{activeNs.cpuUsagePct}% of hard quota allocated</div>
            </div>

            {/* Memory Quota */}
            <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', padding: '16px', borderRadius: '12px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                <HardDrive size={18} color="var(--accent-purple)" />
                <span style={{ fontSize: '0.85rem', fontWeight: 600, color: '#FFFFFF' }}>Memory Quota & Limits</span>
              </div>
              <div style={{ fontSize: '1.2rem', fontWeight: 800, color: 'var(--accent-purple)', marginBottom: '4px' }}>
                {activeNs.memRequest} / {activeNs.memLimit}
              </div>
              <div style={{ height: '6px', background: 'rgba(255,255,255,0.1)', borderRadius: '3px', overflow: 'hidden' }}>
                <div style={{ width: `${activeNs.memUsagePct}%`, height: '100%', background: 'linear-gradient(90deg, #8B5CF6, #06B6D4)', borderRadius: '3px' }} />
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '4px' }}>{activeNs.memUsagePct}% of hard limit used</div>
            </div>
          </div>

          {/* Pod Status within this Namespace */}
          <h5 style={{ fontSize: '0.9rem', color: '#FFFFFF', marginBottom: '10px' }}>Workloads in {activeNs.name} ({activeNs.podCount} Pods)</h5>
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '10px', padding: '14px', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
              <span>Deployment: <strong>{activeNs.name}-service</strong></span>
              <span style={{ color: '#10B981' }}>Healthy (3/3 Ready)</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
              <span>ConfigMaps & Secrets</span>
              <span>12 ConfigMaps • 4 Encrypted Secrets</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0' }}>
              <span>NetworkPolicy Isolation</span>
              <span style={{ color: 'var(--accent-cyan)' }}>Default Deny Ingress Active</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
