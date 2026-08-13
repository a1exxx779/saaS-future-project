import React, { useState } from 'react';
import { Cpu, HardDrive, Wifi, Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function HealthMatrix() {
  const [resourceTab, setResourceTab] = useState('cpu');

  const consumerData = {
    cpu: [
      { name: "payments-engine", cluster: "prod-us-west", usage: 84, value: "3.4 / 4.0 Cores", color: "#8B5CF6" },
      { name: "analytics-spark", cluster: "prod-eu-central", usage: 68, value: "2.7 / 4.0 Cores", color: "#3B82F6" },
      { name: "auth-gateway", cluster: "client-y-prod", usage: 45, value: "1.8 / 4.0 Cores", color: "#06B6D4" },
      { name: "default-ingress", cluster: "staging-us", usage: 22, value: "0.9 / 4.0 Cores", color: "#10B981" }
    ],
    memory: [
      { name: "redis-cache-cluster", cluster: "prod-us-west", usage: 89, value: "14.2 / 16 GiB", color: "#EF4444" },
      { name: "payments-engine", cluster: "prod-eu-central", usage: 72, value: "11.5 / 16 GiB", color: "#F59E0B" },
      { name: "postgres-replica", cluster: "client-y-prod", usage: 58, value: "9.3 / 16 GiB", color: "#8B5CF6" },
      { name: "auth-gateway", cluster: "staging-us", usage: 31, value: "5.0 / 16 GiB", color: "#10B981" }
    ],
    network: [
      { name: "api-gateway-envoy", cluster: "prod-us-west", usage: 92, value: "480 MB/s RX", color: "#8B5CF6" },
      { name: "streaming-kafka", cluster: "prod-eu-central", usage: 64, value: "320 MB/s RX", color: "#3B82F6" },
      { name: "elasticsearch-sync", cluster: "client-y-prod", usage: 48, value: "210 MB/s RX", color: "#06B6D4" },
      { name: "healthcheck-mesh", cluster: "staging-us", usage: 14, value: "45 MB/s RX", color: "#10B981" }
    ],
    disk: [
      { name: "kafka-data-pvc", cluster: "prod-us-west", usage: 78, value: "390 / 500 GB", color: "#F59E0B" },
      { name: "postgres-data-pvc", cluster: "prod-eu-central", usage: 82, value: "410 / 500 GB", color: "#EF4444" },
      { name: "loki-logs-pvc", cluster: "client-y-prod", usage: 41, value: "205 / 500 GB", color: "#8B5CF6" },
      { name: "temp-storage-pvc", cluster: "staging-us", usage: 18, value: "90 / 500 GB", color: "#10B981" }
    ]
  };

  const matrixClusters = [
    { name: "prod-us-west", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#10B981"] },
    { name: "prod-eu-central", states: ["#10B981", "#10B981", "#10B981", "#F59E0B", "#F59E0B"] },
    { name: "prod-ap-south", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#F59E0B"] },
    { name: "staging-us", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#10B981"] },
    { name: "client-x-prod", states: ["#EF4444", "#EF4444", "#F59E0B", "#10B981", "#10B981"] },
    { name: "client-y-prod", states: ["#10B981", "#EF4444", "#EF4444", "#EF4444", "#EF4444"] },
    { name: "onprem-dc1", states: ["#10B981", "#10B981", "#10B981", "#10B981", "#10B981"] }
  ];

  const currentList = consumerData[resourceTab] || consumerData.cpu;

  const handleTabChange = (tab) => {
    soundFx.playClick();
    setResourceTab(tab);
  };

  return (
    <>
      {/* Widget 1: Top Resource Consumers with Interactive Filtering */}
      <div className="analytics-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
          <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: '#FFFFFF' }}>
            Top Resource Consumers ({resourceTab.toUpperCase()})
          </h4>
          <span style={{ fontSize: '0.72rem', color: 'var(--accent-cyan)', fontWeight: 600 }}>
            Live Telemetry
          </span>
        </div>

        <div style={{ display: 'flex', gap: '6px', marginBottom: '16px', background: 'rgba(0,0,0,0.3)', padding: '4px', borderRadius: '8px' }}>
          <button 
            className={`btn ${resourceTab === 'cpu' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 6px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => handleTabChange('cpu')}
          >
            CPU
          </button>
          <button 
            className={`btn ${resourceTab === 'memory' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 6px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => handleTabChange('memory')}
          >
            Memory
          </button>
          <button 
            className={`btn ${resourceTab === 'network' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 6px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => handleTabChange('network')}
          >
            Network
          </button>
          <button 
            className={`btn ${resourceTab === 'disk' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ flex: 1, padding: '4px 6px', fontSize: '0.75rem', justifyContent: 'center' }}
            onClick={() => handleTabChange('disk')}
          >
            Disk PVC
          </button>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {currentList.map((item, idx) => (
            <div key={idx}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', marginBottom: '4px' }}>
                <span style={{ fontWeight: 600, color: '#F8FAFC' }}>
                  {item.name} <em style={{ color: 'var(--text-muted)', fontStyle: 'normal' }}>({item.cluster})</em>
                </span>
                <span style={{ fontWeight: 700, color: item.usage > 85 ? '#EF4444' : (item.usage > 65 ? '#F59E0B' : '#10B981') }}>
                  {item.value} ({item.usage}%)
                </span>
              </div>
              <div style={{ height: '6px', width: '100%', background: 'rgba(255,255,255,0.08)', borderRadius: '3px', overflow: 'hidden' }}>
                <div style={{ 
                  width: `${item.usage}%`, 
                  height: '100%', 
                  background: item.usage > 85 ? 'linear-gradient(90deg, #F59E0B, #EF4444)' : 'linear-gradient(90deg, #3B82F6, #8B5CF6)', 
                  borderRadius: '3px',
                  transition: 'width 0.3s ease'
                }} />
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
