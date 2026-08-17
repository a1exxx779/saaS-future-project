import React, { useState, useRef, useEffect } from 'react';
import { ZoomIn, ZoomOut, Maximize2, Minimize2, Orbit, Sparkles, SearchX, AlertTriangle } from 'lucide-react';
import FleetUniverse3D from './FleetUniverse3D';
import InUniverseClusterHUD from './InUniverseClusterHUD';
import { soundFx } from '../utils/audioFx';

export default function FleetUniverseOrbit({ clusters, rawClusters, searchQuery, onClearSearch, onSelectCluster }) {
  const [is3DMode, setIs3DMode] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [hoveredClusterId, setHoveredClusterId] = useState(null);
  const [activeFullscreenCluster, setActiveFullscreenCluster] = useState(null);
  const containerRef = useRef(null);

  const hasActiveSearch = Boolean(searchQuery && searchQuery.trim().length > 0);
  const displayList = (clusters && clusters.length > 0) ? clusters : [];
  const totalClusters = displayList.length;
  const isHighDensity = totalClusters > 15;

  // Listen to fullscreen changes from browser (e.g. user pressed Esc)
  useEffect(() => {
    const handleFullscreenChange = () => {
      const isCurrentlyFullscreen = Boolean(document.fullscreenElement);
      setIsFullscreen(isCurrentlyFullscreen);
      if (!isCurrentlyFullscreen) {
        setActiveFullscreenCluster(null);
      }
    };
    document.addEventListener('fullscreenchange', handleFullscreenChange);
    return () => document.removeEventListener('fullscreenchange', handleFullscreenChange);
  }, []);

  // Keyboard shortcut to close in-universe HUD first if open
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && activeFullscreenCluster) {
        e.stopPropagation();
        setActiveFullscreenCluster(null);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeFullscreenCluster]);

  // --- MATHEMATICAL MULTI-TIER FIBONACCI ORBITAL LAYOUT ---
  const criticalClusters = displayList.filter(c => c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2);
  const warningClusters = displayList.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && !criticalClusters.includes(c));
  const healthyClusters = displayList.filter(c => !criticalClusters.includes(c) && !warningClusters.includes(c));

  const displayClusters = [];

  const placeOnRing = (list, rx, ry, angleOffset = 0, colorOverride = null) => {
    const count = list.length;
    list.forEach((c, idx) => {
      const angle = (idx / (count || 1)) * 2 * Math.PI + angleOffset;
      const x = 50 + Math.cos(angle) * rx;
      const y = 50 + Math.sin(angle) * ry;
      const color = colorOverride || (c.overall_status === 'Healthy' ? '#10B981' : (c.overall_status === 'Warning' ? '#F59E0B' : '#EF4444'));
      displayClusters.push({
        ...c,
        x: Math.max(6, Math.min(94, x)),
        y: Math.max(10, Math.min(90, y)),
        color,
        isMatch: hasActiveSearch,
        isCritical: c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2,
        isWarning: c.overall_status === 'Warning' || (c.problematic_pods_count || 0) > 0
      });
    });
  };

  // Tier 1: Critical (Inner High-Visibility Ring)
  placeOnRing(criticalClusters, 20, 14, 0.2);

  // Tier 2: Warnings (Mid Orbit Ring)
  placeOnRing(warningClusters, 30, 21, 0.7);

  // Tier 3: Healthy (Outer Concentric Galaxy Rings)
  if (healthyClusters.length <= 12) {
    placeOnRing(healthyClusters, 40, 28, 1.2);
  } else {
    const half = Math.ceil(healthyClusters.length / 2);
    const ringA = healthyClusters.slice(0, half);
    const ringB = healthyClusters.slice(half);
    placeOnRing(ringA, 38, 26, 1.2);
    placeOnRing(ringB, 46, 32, 0.4);
  }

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
  };

  const handleClusterClick = (c) => {
    soundFx.playOrbitPing();
    if (isFullscreen) {
      setActiveFullscreenCluster(c);
    } else if (onSelectCluster) {
      onSelectCluster(c);
    }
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
            : `Fibonacci Multi-Ring Galaxy across ${displayClusters.length} clusters (${is3DMode ? '3D WebGL Starfield' : `Zoom: ${Math.round(zoomLevel * 100)}%`})`}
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
        <FleetUniverse3D 
          clusters={displayClusters} 
          onSelectCluster={handleClusterClick} 
          searchQuery={searchQuery} 
        />
      ) : (
        <div style={{
          width: '100%',
          height: '100%',
          position: 'relative',
          transform: `scale(${zoomLevel})`,
          transformOrigin: 'center center',
          transition: 'transform 0.25s cubic-bezier(0.4, 0, 0.2, 1)'
        }}>
          {/* SVG Orbital Concentric Rings & Laser Energy Beams */}
          <svg style={{ width: '100%', height: '100%', position: 'absolute', top: 0, left: 0 }}>
            {displayClusters.map((c) => (
              <line 
                key={`beam-${c.cluster_id || c.name}`}
                x1={`${c.x}%`} 
                y1={`${c.y}%`} 
                x2="50%" 
                y2="50%" 
                stroke={c.isMatch ? '#38BDF8' : c.color} 
                strokeWidth={c.isMatch ? "2" : (c.isCritical ? "1.8" : "0.8")} 
                strokeOpacity={c.isMatch ? "0.8" : (c.isCritical ? "0.7" : "0.25")} 
                strokeDasharray={c.isCritical ? "none" : "4 6"} 
              />
            ))}

            {/* Concentric Galaxy Rings */}
            <ellipse cx="50%" cy="50%" rx="46%" ry="32%" fill="none" stroke="rgba(139, 92, 246, 0.15)" strokeWidth="1.2" strokeDasharray="4 6" />
            <ellipse cx="50%" cy="50%" rx="38%" ry="26%" fill="none" stroke="rgba(139, 92, 246, 0.2)" strokeWidth="1.5" strokeDasharray="4 4" />
            <ellipse cx="50%" cy="50%" rx="30%" ry="21%" fill="none" stroke="rgba(245, 158, 11, 0.25)" strokeWidth="1.5" />
            <ellipse cx="50%" cy="50%" rx="20%" ry="14%" fill="none" stroke="rgba(239, 68, 68, 0.35)" strokeWidth="1.8" />

            <defs>
              <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#FFFFFF" stopOpacity="1" />
                <stop offset="30%" stopColor="#C084FC" stopOpacity="1" />
                <stop offset="70%" stopColor="#8B5CF6" stopOpacity="0.8" />
                <stop offset="100%" stopColor="#3B82F6" stopOpacity="0" />
              </radialGradient>
            </defs>
            <circle cx="50%" cy="50%" r="35" fill="url(#coreGlow)" style={{ filter: 'drop-shadow(0 0 25px #8B5CF6)' }} />
            <circle cx="50%" cy="50%" r="14" fill="#FFFFFF" opacity="0.95" />
          </svg>

          {/* Orbiting Cluster Polyhedrons with Auto-LOD */}
          {displayClusters.map((c) => {
            const isHovered = hoveredClusterId === (c.cluster_id || c.name);
            const showFullBadge = !isHighDensity || c.isCritical || c.isWarning || c.isMatch || isHovered;

            return (
              <div 
                key={c.cluster_id || c.name} 
                onClick={() => handleClusterClick(c)}
                onMouseEnter={() => setHoveredClusterId(c.cluster_id || c.name)}
                onMouseLeave={() => setHoveredClusterId(null)}
                style={{
                  position: 'absolute',
                  top: `${c.y}%`,
                  left: `${c.x}%`,
                  transform: 'translate(-50%, -50%)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  cursor: 'pointer',
                  zIndex: c.isCritical ? 40 : (isHovered ? 50 : 20),
                  transition: 'transform 0.2s ease'
                }}
              >
                {/* Node Gem / Star */}
                <div style={{
                  width: c.isCritical ? '22px' : (isHighDensity ? '14px' : '18px'),
                  height: c.isCritical ? '22px' : (isHighDensity ? '14px' : '18px'),
                  borderRadius: c.isCritical ? '50%' : '4px',
                  transform: c.isCritical ? 'none' : 'rotate(45deg)',
                  background: c.color,
                  boxShadow: c.isCritical 
                    ? `0 0 20px #EF4444, 0 0 40px rgba(239, 68, 68, 0.7)`
                    : (c.isMatch ? `0 0 25px #38BDF8` : `0 0 14px ${c.color}`),
                  border: c.isCritical ? '2px solid #FFFFFF' : (c.isMatch ? '2px solid #38BDF8' : '1.5px solid rgba(255,255,255,0.9)'),
                  animation: c.isCritical ? 'pulseGlow 1.5s infinite' : 'none'
                }} />

                {/* Auto-LOD Badge / Expansion */}
                {showFullBadge && (
                  <div style={{
                    background: c.isCritical 
                      ? 'rgba(239, 68, 68, 0.25)' 
                      : (c.isMatch ? 'rgba(14, 165, 233, 0.25)' : 'rgba(15, 23, 42, 0.85)'),
                    border: c.isCritical ? '1px solid #EF4444' : (c.isMatch ? '1px solid #38BDF8' : '1px solid var(--border-color)'),
                    padding: '2px 7px',
                    borderRadius: '6px',
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    color: '#FFFFFF',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px',
                    backdropFilter: 'blur(8px)',
                    boxShadow: c.isCritical ? '0 0 15px rgba(239, 68, 68, 0.4)' : 'none',
                    whiteSpace: 'nowrap'
                  }}>
                    {c.isCritical && <AlertTriangle size={11} color="#EF4444" />}
                    <span>{c.name}</span>
                    {c.problematic_pods_count > 0 && (
                      <span style={{ color: '#EF4444', fontSize: '0.68rem', fontWeight: 800 }}>
                        ({c.problematic_pods_count} crash)
                      </span>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* In-Universe Holographic HUD Drawer for Fullscreen Mode */}
      {isFullscreen && activeFullscreenCluster && (
        <InUniverseClusterHUD
          cluster={activeFullscreenCluster}
          onClose={() => setActiveFullscreenCluster(null)}
          onOpenFullDetail={(c) => {
            setActiveFullscreenCluster(null);
            if (document.exitFullscreen) {
              document.exitFullscreen();
            }
            setIsFullscreen(false);
            if (onSelectCluster) {
              onSelectCluster(c);
            }
          }}
        />
      )}
    </div>
  );
}
