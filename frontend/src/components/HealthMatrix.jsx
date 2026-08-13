import React, { useState } from 'react';
import { Cpu, HardDrive, Wifi } from 'lucide-react';

export default function HealthMatrix() {
  const [resourceTab, setResourceTab] = useState('cpu');

  const topConsumers = [
    { name: "payments", cluster: "prod-us-west", usage: 78, color: "#8B5CF6" },
    { name: "analytics", cluster: "prod-eu-central", usage: 62, color: "#8B5CF6" },
    { name: "reporting", cluster: "client-y-prod", usage: 41, color: "#8B5CF6" },
    { name: "default", cluster: "staging-us", usage: 23, color: "#8B5CF6" }
  ];

  const matrixClusters = [
    { name: "prod-us-west", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#10B981"] },
    { name: "prod-eu-central", states: ["#10B981", "#10B981", "#10B981", "#F59E0B", "#F59E0B"] },
    { name: "prod-ap-south", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#F59E0B"] },
    { name: "staging-us", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#10B981"] },
    { name: "client-x-prod", states: ["#EF4444", "#EF4444", "#F59E0B", "#10B981", "#10B981"] },
    { name: "client-y-prod", states: ["#10B981", "#EF4444", "#EF4444", "#EF4444", "#EF4444"] },
    { name: "onprem-dc1", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#10B981"] }
  ];

  return (
    <>
      {/* Widget 1: Top Resource Consumers */}
      <div className="analytics-card">
        <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '14px' }}>
          Top Resource Consumers
        </h4>

        <div style={{ display: 'flex', gap: '8px', marginBottom: '16px', background: 'rgba(0,0,0,0.3)', padding: '4px', borderRadius: '8px' }}>
          <button 
            className={`btn ${resourceTab === 'cpu' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 8px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => setResourceTab('cpu')}
          >
            CPU
          </button>
          <button 
            className={`btn ${resourceTab === 'memory' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 8px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => setResourceTab('memory')}
          >
            Memory
          </button>
          <button 
            className={`btn ${resourceTab === 'network' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 8px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => setResourceTab('network')}
          >
            Network
          </button>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {topConsumers.map((item, idx) => (
            <div key={idx}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', marginBottom: '4px' }}>
                <span style={{ fontWeight: 600, color: '#F8FAFC' }}>{item.name} <em style={{ color: 'var(--text-muted)', fontStyle: 'normal' }}>{item.cluster}</em></span>
                <span style={{ fontWeight: 700, color: 'var(--accent-purple)' }}>{item.usage}%</span>
              </div>
              <div style={{ height: '6px', width: '100%', background: 'rgba(255,255,255,0.08)', borderRadius: '3px', overflow: 'hidden' }}>
                <div style={{ width: `${item.usage}%`, height: '100%', background: 'linear-gradient(90deg, #3B82F6, #8B5CF6)', borderRadius: '3px' }} />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Widget 2: Cluster Health Matrix */}
      <div className="analytics-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
          <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: '#FFFFFF' }}>Cluster Health Matrix</h4>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Health Over Time (Last 1h)</span>
        </div>

        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th style={{ textAlign: 'left', fontSize: '0.72rem', color: 'var(--text-muted)', paddingBottom: '8px' }}>Clusters</th>
              <th style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>-60m</th>
              <th style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>-45m</th>
              <th style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>-30m</th>
              <th style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>-15m</th>
              <th style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Now</th>
            </tr>
          </thead>
          <tbody>
            {matrixClusters.map((c, idx) => (
              <tr key={idx}>
                <td style={{ fontSize: '0.78rem', fontWeight: 600, padding: '4px 0', color: 'var(--text-secondary)' }}>{c.name}</td>
                {c.states.map((st, i) => (
                  <td key={i} style={{ textAlign: 'center', padding: '2px' }}>
                    <div style={{ width: '22px', height: '14px', borderRadius: '3px', background: st, margin: '0 auto', opacity: 0.85 }} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
