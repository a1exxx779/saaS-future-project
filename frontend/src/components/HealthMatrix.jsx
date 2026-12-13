import React from 'react';
import { isMeasured } from '../utils/usage';

export default function HealthMatrix({ clusters = [] }) {
  // Namespaces whose CPU use metrics-server measured, highest first (an unmeasured one has no figure to rank).
  const consumerList = (clusters || [])
    .flatMap(c =>
      (c.namespaces || [])
        .filter(ns => isMeasured(ns.cpu_usage_cores))
        .map(ns => {
          const used = Number(ns.cpu_usage_cores);
          const requested = Number(ns.cpu_request_cores) || 0;
          return {
            name: `${ns.namespace}-workloads`,
            cluster: c.name,
            used,
            usage: requested > 0 ? Math.min(100, Math.round((used / requested) * 100)) : 0,
            value: requested > 0 ? `${used} / ${requested} Cores` : `${used} Cores (no request)`,
            color: 'var(--accent-purple-text)'
          };
        })
    )
    .sort((a, b) => b.used - a.used);

  return (
    <div className="analytics-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
        <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: 'var(--color-white)' }}>
          Top Resource Consumers (CPU)
        </h4>
      </div>

      {consumerList.length === 0 ? (
        <div style={{ padding: '30px 16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
          No measured CPU usage yet. Usage comes from metrics-server: install it in a cluster to see this.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {consumerList.slice(0, 4).map((c, i) => (
            <div key={i}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem', marginBottom: '6px' }}>
                <span style={{ fontWeight: 600, color: 'var(--color-slate-50)' }}>{c.name} <span className="zq-text-muted">({c.cluster})</span></span>
                <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>{c.value}</span>
              </div>
              <div className="progress-bar-bg" style={{ height: '6px', background: 'rgba(var(--rgb-white), 0.06)', borderRadius: '3px', overflow: 'hidden' }}>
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
