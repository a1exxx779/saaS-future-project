import React, { useState } from 'react';
import { Server, AlertTriangle, ShieldCheck, Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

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

  const healthyCount = clusters.filter(c => c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0).length;
  const warningCount = clusters.filter(c => c.overall_status === 'Warning' || (c.problematic_pods_count > 0 && c.problematic_pods_count <= 2)).length;
  const criticalCount = clusters.filter(c => c.overall_status === 'Critical' || c.problematic_pods_count > 2).length;

  return (
    <div style={{
      background: '#070A12',
      border: '1px solid var(--border-color)',
      borderRadius: '16px',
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
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Activity size={18} color="var(--accent-cyan)" />
          <span style={{ fontWeight: 700, fontSize: '0.95rem', color: '#FFFFFF' }}>
            Fleet Honeycomb Status Matrix ({clusters.length} Clusters)
          </span>
        </div>

        <div style={{ display: 'flex', gap: '16px', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: '#10B981' }}></span>
            <span>Healthy ({healthyCount})</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: '#F59E0B' }}></span>
            <span>Warning / Drifted ({warningCount})</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ width: '10px', height: '10px', borderRadius: '2px', background: '#EF4444', animation: 'pulse 1.5s infinite' }}></span>
            <span>Critical / Degraded ({criticalCount})</span>
          </div>
        </div>
      </div>

      {/* Honeycomb Tile Grid */}
      <div style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(42px, 1fr))',
        gap: '8px',
        maxHeight: '400px',
        overflowY: 'auto',
        padding: '8px',
        background: 'rgba(15, 23, 42, 0.5)',
        borderRadius: '12px',
        border: '1px solid rgba(255, 255, 255, 0.05)'
      }}>
        {clusters.map((c) => {
          const isHealthy = c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0;
          const isWarning = c.overall_status === 'Warning' || (c.problematic_pods_count > 0 && c.problematic_pods_count <= 2);
          const isCritical = c.overall_status === 'Critical' || c.problematic_pods_count > 2;

          let bg = '#10B981';
          let border = 'rgba(16, 185, 129, 0.4)';
          let shadow = '0 0 8px rgba(16, 185, 129, 0.2)';

          if (isWarning) {
            bg = '#F59E0B';
            border = 'rgba(245, 158, 11, 0.5)';
            shadow = '0 0 10px rgba(245, 158, 11, 0.3)';
          } else if (isCritical) {
            bg = '#EF4444';
            border = 'rgba(239, 68, 68, 0.6)';
            shadow = '0 0 14px rgba(239, 68, 68, 0.6)';
          }

          return (
            <button
              key={c.cluster_id || c.id}
              onClick={() => handleClick(c)}
              onMouseEnter={(e) => handleMouseEnter(e, c)}
              onMouseLeave={handleMouseLeave}
              style={{
                height: '42px',
                background: `linear-gradient(135deg, ${bg}22, ${bg}44)`,
                border: `1px solid ${border}`,
                borderRadius: '8px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: '#FFFFFF',
                fontSize: '0.7rem',
                fontWeight: 700,
                position: 'relative',
                boxShadow: shadow,
                transition: 'all 0.2s ease',
                transform: isCritical ? 'scale(1.04)' : 'scale(1)',
                animation: isCritical ? 'pulseGlow 2s infinite' : 'none'
              }}
              title={c.name}
            >
              <div style={{
                width: '8px',
                height: '8px',
                borderRadius: '50%',
                background: bg,
                boxShadow: `0 0 6px ${bg}`
              }}></div>
            </button>
          );
        })}
      </div>

      {/* Floating Live Telemetry Tooltip */}
      {hoveredCluster && (
        <div style={{
          position: 'fixed',
          left: `${tooltipPos.x}px`,
          top: `${tooltipPos.y}px`,
          transform: 'translate(-50%, -100%)',
          background: '#0F172A',
          border: '1px solid rgba(139, 92, 246, 0.4)',
          borderRadius: '10px',
          padding: '12px 16px',
          boxShadow: '0 10px 25px rgba(0, 0, 0, 0.7), 0 0 15px rgba(139, 92, 246, 0.3)',
          zIndex: 9999,
          pointerEvents: 'none',
          minWidth: '220px',
          fontSize: '0.8rem',
          color: '#E2E8F0'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
            <strong style={{ color: '#FFFFFF', fontSize: '0.85rem' }}>{hoveredCluster.name}</strong>
            <span className={`badge ${hoveredCluster.overall_status === 'Healthy' ? 'badge-healthy' : 'badge-critical'}`} style={{ fontSize: '0.68rem', padding: '2px 6px' }}>
              {hoveredCluster.overall_status}
            </span>
          </div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginBottom: '6px' }}>
            {hoveredCluster.provider}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px', fontSize: '0.72rem', background: '#070A12', padding: '6px 8px', borderRadius: '6px' }}>
            <div>Nodes: <span style={{ color: '#38BDF8', fontWeight: 700 }}>{hoveredCluster.ready_nodes}/{hoveredCluster.total_nodes}</span></div>
            <div>Pods: <span style={{ color: '#A7F3D0', fontWeight: 700 }}>{hoveredCluster.total_pods}</span></div>
            <div>Failing: <span style={{ color: hoveredCluster.problematic_pods_count > 0 ? '#EF4444' : '#10B981', fontWeight: 700 }}>{hoveredCluster.problematic_pods_count || 0}</span></div>
            <div>Action: <span style={{ color: '#C084FC', fontWeight: 600 }}>Click to Inspect</span></div>
          </div>
        </div>
      )}
    </div>
  );
}
