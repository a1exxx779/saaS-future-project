import React, { useState } from 'react';
import { Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { clusterHealth } from '../utils/clusterHealth';

export default function FleetHoneycombHeatmap({ clusters, onSelectCluster }) {
  const [hoveredCluster, setHoveredCluster] = useState(null);
  const [tooltipPos, setTooltipPos] = useState({ x: 0, y: 0 });

  const handleMouseEnter = (e, cluster) => {
    const rect = e.currentTarget.getBoundingClientRect();
    setTooltipPos({
      x: rect.left + rect.width / 2,
      y: rect.top - 12
    });
    setHoveredCluster(cluster);
  };

  const handleMouseLeave = () => {
    setHoveredCluster(null);
  };

  const handleClick = (cluster) => {
    soundFx.playOrbitPing();
    if (onSelectCluster) onSelectCluster(cluster);
  };

  const offlineCount = clusters.filter(c => clusterHealth(c) === 'offline').length;
  const healthyCount = clusters.filter(c => clusterHealth(c) === 'healthy').length;
  const warningCount = clusters.filter(c => clusterHealth(c) === 'warning').length;
  const criticalCount = clusters.filter(c => clusterHealth(c) === 'critical').length;

  return (
    <div style={{
      background: 'var(--frame), var(--bg-card)',
      border: '1px solid var(--border-color)',
      padding: '20px',
      position: 'relative',
      overflow: 'hidden'
    }}>
      {/* Header & Legend */}
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        marginBottom: '16px',
        flexWrap: 'wrap',
        gap: '12px'
      }}>
        <div className="zq-row">
          <Activity size={18} color="var(--accent-cyan)" />
          <span style={{ fontWeight: 700, fontSize: 'var(--text-base)', color: 'var(--color-white)' }}>
            Fleet Honeycomb Status Matrix ({clusters.length} Clusters)
          </span>
        </div>

        <div style={{ display: 'flex', gap: '16px', fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: 'var(--color-emerald-500)' }}></span>
            <span>Healthy ({healthyCount})</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: 'var(--color-amber-500)' }}></span>
            <span>Warning / Drifted ({warningCount})</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: 'var(--color-red-500)', animation: 'pulse 1.5s infinite' }}></span>
            <span>Critical / Degraded ({criticalCount})</span>
          </div>
          {offlineCount > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: 'var(--color-slate-500)' }}></span>
              <span>Offline / Dormant ({offlineCount})</span>
            </div>
          )}
        </div>
      </div>

      {/* Honeycomb Tile Grid */}
      {clusters.length === 0 ? (
        <div style={{
          padding: '36px 20px',
          textAlign: 'center',
          color: 'var(--text-muted)',
          fontSize: 'var(--text-sm)',
          background: 'rgba(var(--rgb-slate-900), 0.5)',
          borderRadius: 'var(--radius-lg)',
          border: '1px solid rgba(var(--rgb-white), 0.05)'
        }}>
          No clusters connected or matching the active filter.
        </div>
      ) : (
      <div style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(42px, 1fr))',
        gap: '8px',
        maxHeight: '400px',
        overflowY: 'auto',
        padding: '8px',
        background: 'rgba(var(--rgb-slate-900), 0.5)',
        borderRadius: 'var(--radius-lg)',
        border: '1px solid rgba(var(--rgb-white), 0.05)'
      }}>
        {clusters.map((c) => {
          const health = clusterHealth(c);
          const isOffline = health === 'offline';
          const isWarning = health === 'warning';
          const isCritical = health === 'critical';

          let bg = 'var(--color-emerald-500)';
          let bgRgb = 'var(--rgb-emerald-500)';
          let border = 'rgba(var(--rgb-emerald-500), 0.4)';

          if (isOffline) {
            bg = 'var(--color-slate-500)';
            bgRgb = 'var(--rgb-slate-500)';
            border = 'rgba(var(--rgb-slate-500), 0.4)';
          } else if (isWarning) {
            bg = 'var(--color-amber-500)';
            bgRgb = 'var(--rgb-amber-500)';
            border = 'rgba(var(--rgb-amber-500), 0.5)';
          } else if (isCritical) {
            bg = 'var(--color-red-500)';
            bgRgb = 'var(--rgb-red-500)';
            border = 'rgba(var(--rgb-red-500), 0.6)';
          }

          return (
            <button
              type="button"
              key={c.cluster_id || c.id}
              onClick={() => handleClick(c)}
              onMouseEnter={(e) => handleMouseEnter(e, c)}
              onMouseLeave={handleMouseLeave}
              aria-label={`${c.name} (${c.overall_status})`}
              style={{
                height: '42px',
                background: `rgba(${bgRgb}, 0.16)`,
                border: `1px solid ${border}`,
                borderRadius: 'var(--radius-sm)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: 'var(--color-white)',
                fontSize: 'var(--text-2xs)',
                fontWeight: 700,
                position: 'relative',
                transition: 'all 0.2s ease',
                transform: isCritical ? 'scale(1.04)' : 'scale(1)',
                animation: isCritical ? 'pulseGlow 2s infinite' : 'none'
              }}
              title={`${c.name} (${c.overall_status})`}
            >
              <div style={{
                width: '8px',
                height: '8px',
                borderRadius: '50%',
                background: bg
              }}></div>
            </button>
          );
        })}
      </div>
      )}

      {/* Floating Live Telemetry Tooltip */}
      {hoveredCluster && (
        <div style={{
          position: 'fixed',
          left: `${tooltipPos.x}px`,
          top: `${tooltipPos.y}px`,
          transform: 'translate(-50%, -100%)',
          background: 'var(--color-slate-900)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.4)',
          borderRadius: 'var(--radius-sm)',
          padding: '12px 16px',
          boxShadow: '0 10px 25px rgba(var(--rgb-black), 0.7)',
          zIndex: 9999,
          pointerEvents: 'none',
          minWidth: '220px',
          fontSize: 'var(--text-xs)',
          color: 'var(--color-slate-200)'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
            <strong style={{ color: 'var(--color-white)', fontSize: 'var(--text-sm)' }}>{hoveredCluster.name}</strong>
            <span className={`badge ${hoveredCluster.overall_status === 'Offline' ? 'badge-offline' : (hoveredCluster.overall_status === 'Healthy' ? 'badge-healthy' : (hoveredCluster.overall_status === 'Warning' ? 'badge-warning' : 'badge-critical'))}`} style={{ fontSize: 'var(--text-2xs)', padding: '2px 6px' }}>
              {hoveredCluster.overall_status}
            </span>
          </div>
          <div style={{ color: 'var(--text-muted)', fontSize: 'var(--text-2xs)', marginBottom: '6px' }}>
            {hoveredCluster.provider}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px', fontSize: 'var(--text-2xs)', background: 'var(--color-ink-950)', padding: '6px 8px', borderRadius: 'var(--radius-sm)' }}>
            <div>Nodes: <span style={{ color: hoveredCluster.overall_status === 'Offline' ? 'var(--text-muted)' : 'var(--color-cyan-400)', fontWeight: 700 }}>{hoveredCluster.ready_nodes}/{hoveredCluster.total_nodes}</span></div>
            <div>Pods: <span style={{ color: hoveredCluster.overall_status === 'Offline' ? 'var(--text-muted)' : 'var(--color-emerald-200)', fontWeight: 700 }}>{hoveredCluster.total_pods}</span></div>
            <div>Failing: <span style={{ color: hoveredCluster.overall_status === 'Offline' ? 'var(--text-muted)' : (hoveredCluster.problematic_pods_count > 0 ? 'var(--color-red-500)' : 'var(--color-emerald-500)'), fontWeight: 700 }}>{hoveredCluster.overall_status === 'Offline' ? '—' : (hoveredCluster.problematic_pods_count || 0)}</span></div>
            <div>Action: <span style={{ color: 'var(--color-purple-400)', fontWeight: 600 }}>Click to Inspect</span></div>
          </div>
        </div>
      )}
    </div>
  );
}
