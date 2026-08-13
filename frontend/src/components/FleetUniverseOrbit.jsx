import React from 'react';
import { ZoomIn, ZoomOut, Maximize2 } from 'lucide-react';

export default function FleetUniverseOrbit({ clusters, onSelectCluster }) {
  const orbClusters = [
    { id: "cluster-01", name: "prod-us-west", status: "Healthy", x: 28, y: 35, color: "#10B981" },
    { id: "cluster-02", name: "prod-eu-central", status: "Warning", x: 48, y: 30, color: "#F59E0B" },
    { id: "cluster-03", name: "client-y-prod", status: "Critical", x: 72, y: 42, color: "#EF4444" },
    { id: "cluster-04", name: "client-p-south", status: "Healthy", x: 62, y: 36, color: "#10B981" },
    { id: "cluster-05", name: "staging-us", status: "Healthy", x: 38, y: 48, color: "#10B981" },
    { id: "cluster-06", name: "client-x-prod", status: "Critical", x: 68, y: 30, color: "#EF4444" }
  ];

  return (
    <div className="orbit-visualizer-container">
      {/* Controls Overlay */}
      <div style={{ position: 'absolute', top: '20px', left: '20px', zIndex: 10 }}>
        <h3 style={{ fontSize: '1.2rem', fontWeight: 800, color: '#FFFFFF', fontFamily: 'var(--font-heading)' }}>
          Fleet Universe
        </h3>
        <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
          Real-time health visualization across {clusters.length || 24} clusters
        </p>
      </div>

      <div style={{ position: 'absolute', top: '20px', right: '20px', display: 'flex', flexDirection: 'column', gap: '8px', zIndex: 10 }}>
        <button className="btn btn-secondary" style={{ padding: '8px', borderRadius: '8px' }}><ZoomIn size={16} /></button>
        <button className="btn btn-secondary" style={{ padding: '8px', borderRadius: '8px' }}><ZoomOut size={16} /></button>
        <button className="btn btn-secondary" style={{ padding: '8px', borderRadius: '8px' }}><Maximize2 size={16} /></button>
      </div>

      {/* SVG Orbital Universe */}
      <svg style={{ width: '100%', height: '100%', position: 'absolute', top: 0, left: 0 }}>
        {/* Orbital Rings */}
        <ellipse cx="50%" cy="50%" rx="38%" ry="22%" fill="none" stroke="rgba(139, 92, 246, 0.2)" strokeWidth="1.5" strokeDasharray="4 4" />
        <ellipse cx="50%" cy="50%" rx="28%" ry="16%" fill="none" stroke="rgba(59, 130, 246, 0.25)" strokeWidth="1.5" />
        <ellipse cx="50%" cy="50%" rx="18%" ry="10%" fill="none" stroke="rgba(6, 182, 212, 0.3)" strokeWidth="1.5" />

        {/* Core Glowing Orb */}
        <defs>
          <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#C084FC" stopOpacity="1" />
            <stop offset="50%" stopColor="#8B5CF6" stopOpacity="0.8" />
            <stop offset="100%" stopColor="#3B82F6" stopOpacity="0" />
          </radialGradient>
        </defs>
        <circle cx="50%" cy="50%" r="35" fill="url(#coreGlow)" style={{ filter: 'drop-shadow(0 0 25px #8B5CF6)' }} />
        <circle cx="50%" cy="50%" r="18" fill="#FFFFFF" opacity="0.9" />
      </svg>

      {/* Orbiting Cluster Polyhedrons / Nodes */}
      {orbClusters.map((c) => {
        const clusterRef = clusters.find(cl => cl.cluster_id === c.id) || clusters[0];
        return (
          <div 
            key={c.id} 
            onClick={() => onSelectCluster && onSelectCluster(clusterRef)}
            style={{
              position: 'absolute',
              top: `${c.y}%`,
              left: `${c.x}%`,
              transform: 'translate(-50%, -50%)',
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              cursor: 'pointer',
              zIndex: 20
            }}
          >
            <div style={{
              width: '18px',
              height: '18px',
              borderRadius: '4px',
              transform: 'rotate(45deg)',
              background: c.color,
              boxShadow: `0 0 15px ${c.color}`,
              border: '2px solid rgba(255,255,255,0.8)'
            }} />
            <div style={{
              background: 'rgba(15, 23, 42, 0.85)',
              border: '1px solid var(--border-color)',
              padding: '3px 8px',
              borderRadius: '6px',
              fontSize: '0.75rem',
              fontWeight: 600,
              color: '#FFFFFF',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              backdropFilter: 'blur(8px)'
            }}>
              <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: c.color }} />
              {c.name}
            </div>
          </div>
        );
      })}
    </div>
  );
}
