import React, { useState } from 'react';
import { Cpu, HardDrive, Wifi, Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function HealthMatrix({ clusters = [] }) {
  const [resourceTab, setResourceTab] = useState('cpu');

  // Dynamic consumers from live clusters
  const consumerList = (clusters || []).flatMap(c => 
    (c.namespaces || []).map(ns => ({
      name: `${ns.namespace}-workloads`,
      cluster: c.name,
      usage: Math.min(100, Math.round(((ns.cpu_usage_cores || 0.1) / Math.max(0.2, ns.cpu_request_cores || 0.5)) * 100)),
      value: `${ns.cpu_usage_cores || 0.1} / ${ns.cpu_request_cores || 0.5} Cores`,
      color: 'var(--accent-purple)'
    }))
  );

  const handleTabChange = (tab) => {
    soundFx.playClick();
    setResourceTab(tab);
  };

  return (
    <div className="analytics-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
        <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: '#FFFFFF' }}>
          Top Resource Consumers ({resourceTab.toUpperCase()})
        </h4>
      </div>

      {consumerList.length === 0 ? (
        <div style={{ padding: '30px 16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
          No cluster resource telemetry available.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {consumerList.slice(0, 4).map((c, i) => (
            <div key={i}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem', marginBottom: '6px' }}>
                <span style={{ fontWeight: 600, color: '#F8FAFC' }}>{c.name} <span style={{ color: 'var(--text-muted)' }}>({c.cluster})</span></span>
                <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>{c.value}</span>
              </div>
              <div className="progress-bar-bg" style={{ height: '6px', background: 'rgba(255,255,255,0.06)', borderRadius: '3px', overflow: 'hidden' }}>
                <div 
                  className="progress-bar-fill"
                  style={{
                    width: `${c.usage}%`,
                    background: c.color,
                    height: '100%',
                    borderRadius: '3px',
                    transition: 'width 0.8s ease'
                  }}
                />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
