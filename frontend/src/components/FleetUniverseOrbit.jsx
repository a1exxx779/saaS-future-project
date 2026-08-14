import React, { useState, useRef } from 'react';
import { ZoomIn, ZoomOut, Maximize2, Minimize2, Orbit, Sparkles, SearchX } from 'lucide-react';
import FleetUniverse3D from './FleetUniverse3D';
import { soundFx } from '../utils/audioFx';

export default function FleetUniverseOrbit({ clusters, rawClusters, searchQuery, onClearSearch, onSelectCluster }) {
  const [is3DMode, setIs3DMode] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const containerRef = useRef(null);

  const orbitCoords = [
    { x: 28, y: 35 },
    { x: 48, y: 30 },
    { x: 72, y: 42 },
    { x: 62, y: 36 },
    { x: 38, y: 48 },
    { x: 68, y: 30 },
    { x: 25, y: 55 },
    { x: 78, y: 52 }
  ];

  // If there's an active search query and 0 clusters matched, displayClusters is []
  const hasActiveSearch = Boolean(searchQuery && searchQuery.trim().length > 0);
  const displayList = (clusters && clusters.length > 0) ? clusters : [];

  const displayClusters = displayList.map((c, idx) => {
    const coords = orbitCoords[idx % orbitCoords.length];
    const color = c.overall_status === 'Healthy' ? '#10B981' : (c.overall_status === 'Warning' ? '#F59E0B' : '#EF4444');
    return {
      ...c,
      x: coords.x,
      y: coords.y,
      color,
      isMatch: hasActiveSearch
    };
  });

  const handleZoomIn = () => { soundFx.playClick(); setZoomLevel((prev) => Math.min(prev + 0.25, 2.2)); };
  const handleZoomOut = () => { soundFx.playClick(); setZoomLevel((prev) => Math.max(prev - 0.25, 0.6)); };

  const toggleFullscreen = () => {
    soundFx.playClick();
    if (!isFullscreen) {
      if (containerRef.current.requestFullscreen) {
        containerRef.current.requestFullscreen();
      }
    } else {
      if (document.exitFullscreen) {
        document.exitFullscreen();
      }
    }
    setIsFullscreen(!isFullscreen);
  };

  const handleGemClick = (c) => {
    soundFx.playOrbitPing();
    if (onSelectCluster) onSelectCluster(c);
  };

  return (
    <div 
      ref={containerRef}
      className="orbit-visualizer-container"
      style={{
        height: isFullscreen ? '100vh' : '440px',
        width: isFullscreen ? '100vw' : '100%',
        position: isFullscreen ? 'fixed' : 'relative',
        top: isFullscreen ? 0 : 'auto',
        left: isFullscreen ? 0 : 'auto',
        zIndex: isFullscreen ? 3000 : 'auto'
      }}
    >
      {/* Controls Overlay Header */}
      <div style={{ position: 'absolute', top: '20px', left: '20px', zIndex: 10 }}>
        <h3 style={{ fontSize: '1.2rem', fontWeight: 800, color: '#FFFFFF', fontFamily: 'var(--font-heading)' }}>
          Fleet Universe
        </h3>
        <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
          {hasActiveSearch 
            ? `Search matching ${displayClusters.length} clusters for "${searchQuery}"`
            : `Real-time health telemetry across ${displayClusters.length} clusters (${is3DMode ? '3D WebGL Starfield' : `Zoom: ${Math.round(zoomLevel * 100)}%`})`}
        </p>
      </div>

      {/* Mode & Zoom Controls */}
      <div style={{ position: 'absolute', top: '20px', right: '20px', display: 'flex', gap: '8px', zIndex: 10 }}>
        <button 
          className="btn btn-primary"
          onClick={() => { soundFx.playClick(); setIs3DMode(!is3DMode); }}
          style={{ padding: '6px 12px', fontSize: '0.78rem', background: is3DMode ? 'linear-gradient(135deg, #06B6D4, #3B82F6)' : 'linear-gradient(135deg, #8B5CF6, #06B6D4)' }}
          title="Toggle 2D Orbit / 3D Starfield"
        >
          {is3DMode ? <Orbit size={14} /> : <Sparkles size={14} />}
          <span>{is3DMode ? '2D Orbit' : '🚀 3D Starfield'}</span>
        </button>

        {!is3DMode && (
          <>
            <button className="btn btn-secondary" onClick={handleZoomIn} style={{ padding: '8px', borderRadius: '8px' }} title="Zoom In (+25%)"><ZoomIn size={16} /></button>
            <button className="btn btn-secondary" onClick={handleZoomOut} style={{ padding: '8px', borderRadius: '8px' }} title="Zoom Out (-25%)"><ZoomOut size={16} /></button>
          </>
        )}

        <button className="btn btn-secondary" onClick={toggleFullscreen} style={{ padding: '8px', borderRadius: '8px' }} title="Toggle Fullscreen">
          {isFullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
      </div>

      {/* Empty Search Result State */}
      {hasActiveSearch && displayClusters.length === 0 ? (
        <div style={{
          width: '100%',
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '12px',
          background: 'rgba(7, 10, 18, 0.7)'
        }}>
          <SearchX size={44} color="var(--accent-purple)" />
          <h4 style={{ fontSize: '1.1rem', color: '#FFFFFF' }}>No Clusters Found</h4>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
            No Kubernetes or OpenShift clusters match the query "{searchQuery}".
          </p>
          {onClearSearch && (
            <button 
              className="btn btn-secondary" 
              onClick={() => { soundFx.playClick(); onClearSearch(); }}
              style={{ fontSize: '0.8rem', padding: '6px 14px' }}
            >
              Clear Search Query
            </button>
          )}
        </div>
      ) : displayClusters.length === 0 ? (
        <div style={{
          width: '100%',
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '14px',
          background: 'radial-gradient(circle at center, rgba(139, 92, 246, 0.05) 0%, rgba(7, 10, 18, 0.8) 70%)',
          textAlign: 'center',
          padding: '24px'
        }}>
          <div style={{
            width: '64px',
            height: '64px',
            borderRadius: '50%',
            background: 'rgba(139, 92, 246, 0.12)',
            border: '1px solid rgba(139, 92, 246, 0.3)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 30px rgba(139, 92, 246, 0.2)'
          }}>
            <Orbit size={32} color="var(--accent-purple)" />
          </div>
          <div>
            <h4 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px' }}>No Clusters Connected</h4>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', maxWidth: '420px', lineHeight: '1.4' }}>
              Run the outbound agent in your cluster terminal with <code style={{ color: '#A7F3D0' }}>python3 agent.py</code> or connect directly with Kubeconfig.
            </p>
          </div>
        </div>
      ) : is3DMode ? (
        <FleetUniverse3D clusters={displayClusters} onSelectCluster={onSelectCluster} searchQuery={searchQuery} />
      ) : (
        <div style={{
          width: '100%',
          height: '100%',
          position: 'relative',
          transform: `scale(${zoomLevel})`,
          transformOrigin: 'center center',
          transition: 'transform 0.25s cubic-bezier(0.4, 0, 0.2, 1)'
        }}>
          {/* SVG Orbital Universe & Energy Particle Beam Lines */}
          <svg style={{ width: '100%', height: '100%', position: 'absolute', top: 0, left: 0 }}>
            {displayClusters.map((c) => (
              <line 
                key={`beam-${c.cluster_id || c.name}`}
                x1={`${c.x}%`} 
                y1={`${c.y}%`} 
                x2="50%" 
                y2="50%" 
                stroke={c.isMatch ? '#38BDF8' : c.color} 
                strokeWidth={c.isMatch ? "2" : "1.2"} 
                strokeOpacity={c.isMatch ? "0.8" : "0.4"} 
                strokeDasharray="4 6" 
              />
            ))}

            <ellipse cx="50%" cy="50%" rx="38%" ry="22%" fill="none" stroke="rgba(139, 92, 246, 0.2)" strokeWidth="1.5" strokeDasharray="4 4" />
            <ellipse cx="50%" cy="50%" rx="28%" ry="16%" fill="none" stroke="rgba(59, 130, 246, 0.25)" strokeWidth="1.5" />
            <ellipse cx="50%" cy="50%" rx="18%" ry="10%" fill="none" stroke="rgba(6, 182, 212, 0.3)" strokeWidth="1.5" />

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
          {displayClusters.map((c) => (
            <div 
              key={c.cluster_id || c.name} 
              onClick={() => handleGemClick(c)}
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
                boxShadow: c.isMatch ? `0 0 25px #38BDF8, 0 0 10px ${c.color}` : `0 0 18px ${c.color}`,
                border: c.isMatch ? '2px solid #38BDF8' : '2px solid rgba(255,255,255,0.9)'
              }} />
              <div style={{
                background: c.isMatch ? 'rgba(14, 165, 233, 0.25)' : 'rgba(15, 23, 42, 0.85)',
                border: c.isMatch ? '1px solid #38BDF8' : '1px solid var(--border-color)',
                padding: '3px 8px',
                borderRadius: '6px',
                fontSize: '0.75rem',
                fontWeight: 600,
                color: '#FFFFFF',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                backdropFilter: 'blur(8px)',
                boxShadow: c.isMatch ? '0 0 15px rgba(56, 189, 248, 0.4)' : 'none'
              }}>
                <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: c.color }} />
                {c.name}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
