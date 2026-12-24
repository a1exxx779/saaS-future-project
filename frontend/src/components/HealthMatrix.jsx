import React from 'react';
import { useFleetList } from '../hooks/useFleetList';
import { FleetListNotice } from './FleetListParts';
import { isMeasured } from '../utils/usage';

/** @param {{ clusterCount: number }} props */
export default function HealthMatrix({ clusterCount }) {
  // Highest first. Only what metrics-server measured: a namespace it didn't measure has no figure to rank.
  const list = useFleetList('namespaces', { clusterCount, pageSize: 4, sort: 'cpu' });
  const consumerList = (list.items || [])
    .filter(ns => isMeasured(ns.cpu_usage_cores))
    .map(ns => {
      const used = Number(ns.cpu_usage_cores);
      const requested = Number(ns.cpu_request_cores) || 0;
      return {
        name: `${ns.namespace}-workloads`,
        cluster: ns.cluster_name,
        usage: requested > 0 ? Math.min(100, Math.round((used / requested) * 100)) : 0,
        value: requested > 0 ? `${used} / ${requested} Cores` : `${used} Cores (no request)`,
        color: 'var(--accent-purple-text)'
      };
    });

  return (
    <div className="analytics-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
        <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: 'var(--color-white)' }}>
          Top Resource Consumers (CPU)
        </h4>
      </div>

      <FleetListNotice list={list} name="CPU usage" />
      {!list.items ? null : consumerList.length === 0 ? (
        <div style={{ padding: '30px 16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
          No measured CPU usage yet. Usage comes from metrics-server: install it in a cluster to see this.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {consumerList.map((c, i) => (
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
