import React from 'react';
import { Cpu } from 'lucide-react';
import HealthMatrix from '../components/HealthMatrix';

export default function ResourcesPage({ clusters }) {
  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '28px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '20px' }}>
        <Cpu size={24} color="var(--accent-cyan)" />
        <div>
          <h3 style={{ fontSize: '1.3rem' }}>Fleet Resource Utilization & Quotas</h3>
          <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Global CPU, RAM, Network Packet RX/TX, and Persistent Volume Storage</p>
        </div>
      </div>

      <div className="analytics-grid">
        <HealthMatrix clusters={clusters} />
        <div className="analytics-card">
          <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', marginBottom: '14px' }}>Connected Cluster Allocations</h4>
          {clusters.length === 0 ? (
            <div style={{ padding: '20px 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.82rem' }}>
              No clusters connected.
            </div>
          ) : (
            <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
              {clusters.map((c, i) => (
                <li key={i} style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>{c.name} ({c.total_nodes} Nodes)</span>
                  <strong style={{ color: '#10B981' }}>{c.total_pods} Active Pods</strong>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
