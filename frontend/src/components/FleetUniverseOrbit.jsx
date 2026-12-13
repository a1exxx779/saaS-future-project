import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { 
  ZoomIn, ZoomOut, Maximize2, Minimize2, Orbit, Sparkles,
  AlertTriangle, RotateCcw, Filter
} from 'lucide-react';
import FleetUniverse3D from './FleetUniverse3D';
import InUniverseClusterHUD from './InUniverseClusterHUD';
import ClusterCombobox from './ClusterCombobox';
import { hasOpenModal } from './Modal';
import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';

export default function FleetUniverseOrbit({ clusters, searchQuery, onSelectCluster }) {
  const [is3DMode, setIs3DMode] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [hoveredClusterId, setHoveredClusterId] = useState(null);
  const [activeFullscreenCluster, setActiveFullscreenCluster] = useState(null);
  const [statusFilter, setStatusFilter] = useState('ALL'); // 'ALL' | 'CRITICAL' | 'WARNING' | 'HEALTHY'
  const [selectedClusterIndex, setSelectedClusterIndex] = useState(-1);
  const [resetCount, setResetCount] = useState(0);
  const containerRef = useRef(null);

  const hasActiveSearch = Boolean(searchQuery && searchQuery.trim().length > 0);
  const rawList = useMemo(() => ((clusters && clusters.length > 0) ? clusters : []), [clusters]);

  // Filter clusters by health status lens
  const displayList = useMemo(() => rawList.filter((c) => {
    if (statusFilter === 'OFFLINE') {
      return c.overall_status === 'Offline';
    }
    if (statusFilter === 'CRITICAL') {
      return (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && c.overall_status !== 'Offline';
    }
    if (statusFilter === 'WARNING') {
      return (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Critical' && c.overall_status !== 'Offline';
    }
    if (statusFilter === 'HEALTHY') {
      return c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && c.overall_status !== 'Offline';
    }
    return true;
  }), [rawList, statusFilter]);

  const totalClusters = displayList.length;
  const isHighDensity = totalClusters > 15;

  // Counts for filter pills
  const totalCount = rawList.length;
  const offlineCount = rawList.filter(c => c.overall_status === 'Offline').length;
  const criticalCount = rawList.filter(c => (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && c.overall_status !== 'Offline').length;
  const warningCount = rawList.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Critical' && c.overall_status !== 'Offline').length;
  const healthyCount = rawList.filter(c => c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && c.overall_status !== 'Offline').length;

  const handleClusterClick = useCallback((c) => {
    soundFx.playOrbitPing();
    if (isFullscreen) {
      setActiveFullscreenCluster(c);
    } else if (onSelectCluster) {
      onSelectCluster(c);
    }
  }, [isFullscreen, onSelectCluster]);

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

  // Keyboard navigation shortcuts: Arrow keys cycle clusters, Enter inspects, Esc closes
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (hasOpenModal() && !isFullscreen) {
        return;
      }
      const targetTag = e.target?.tagName;
      if (
        targetTag === 'INPUT' ||
        targetTag === 'TEXTAREA' ||
        targetTag === 'SELECT' ||
        e.target?.isContentEditable
      ) {
        return;
      }

      if (e.key === 'Escape' && activeFullscreenCluster) {
        e.stopPropagation();
        setActiveFullscreenCluster(null);
        return;
      }

      if (displayList.length === 0) return;

      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
        e.preventDefault();
        soundFx.playClick();
        setSelectedClusterIndex((prev) => (prev + 1) % displayList.length);
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
        e.preventDefault();
        soundFx.playClick();
        setSelectedClusterIndex((prev) => (prev <= 0 ? displayList.length - 1 : prev - 1));
      } else if (e.key === 'Enter' && selectedClusterIndex >= 0 && selectedClusterIndex < displayList.length) {
        e.preventDefault();
        handleClusterClick(displayList[selectedClusterIndex]);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeFullscreenCluster, displayList, isFullscreen, selectedClusterIndex, handleClusterClick]);

  // --- MATHEMATICAL MULTI-TIER FIBONACCI ORBITAL LAYOUT ---
  const offlineClusters = displayList.filter(c => c.overall_status === 'Offline');
  const criticalClusters = displayList.filter(c => (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && c.overall_status !== 'Offline');
  const warningClusters = displayList.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && !criticalClusters.includes(c) && c.overall_status !== 'Offline');
  const healthyClusters = displayList.filter(c => !criticalClusters.includes(c) && !warningClusters.includes(c) && c.overall_status !== 'Offline');

  const displayClusters = [];

  const placeOnRing = (list, rx, ry, angleOffset = 0, colorOverride = null) => {
    const count = list.length;
    list.forEach((c, idx) => {
      const angle = (idx / (count || 1)) * 2 * Math.PI + angleOffset;
      const x = 50 + Math.cos(angle) * rx;
      const y = 50 + Math.sin(angle) * ry;
      const isOff = c.overall_status === 'Offline';
      const color = colorOverride || (isOff ? 'var(--color-slate-500)' : (c.overall_status === 'Healthy' ? 'var(--color-emerald-500)' : (c.overall_status === 'Warning' ? 'var(--color-amber-500)' : 'var(--color-red-500)')));
      displayClusters.push({
        ...c,
        x: Math.max(6, Math.min(94, x)),
        y: Math.max(10, Math.min(90, y)),
        color,
        isMatch: hasActiveSearch,
        isOffline: isOff,
        isCritical: !isOff && (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2),
        isWarning: !isOff && (c.overall_status === 'Warning' || (c.problematic_pods_count || 0) > 0)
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

  // Tier 4: Offline / Dormant (Outer Quiet Orbit)
  placeOnRing(offlineClusters, 47, 33, 2.1, 'var(--color-slate-500)');

  const handleZoomIn = () => { soundFx.playClick(); setZoomLevel((prev) => Math.min(prev + 0.25, 2.2)); };
  const handleZoomOut = () => { soundFx.playClick(); setZoomLevel((prev) => Math.max(prev - 0.25, 0.6)); };

  const handleResetView = () => {
    soundFx.playClick();
    setZoomLevel(1.0);
    setStatusFilter('ALL');
    setSelectedClusterIndex(-1);
    setResetCount((prev) => prev + 1);
  };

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

  return (
    <div 
      ref={containerRef}
      className="orbit-visualizer-container"
      style={{
        height: isFullscreen ? '100vh' : '460px',
        width: isFullscreen ? '100vw' : '100%',
        position: isFullscreen ? 'fixed' : 'relative',
        top: isFullscreen ? 0 : 'auto',
        left: isFullscreen ? 0 : 'auto',
        zIndex: isFullscreen ? 3000 : 'auto'
      }}
    >
      {/* Top Left: Controls Overlay Header & Focus Lens Filter Bar */}
      <div style={{ position: 'absolute', top: '16px', left: '20px', zIndex: 10, display: 'flex', flexDirection: 'column', gap: '8px' }}>
        <div>
          <h3 style={{ fontSize: '1.2rem', fontWeight: 800, color: 'var(--color-white)', fontFamily: 'var(--font-heading)', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span>Fleet Universe</span>
            <span style={{ fontSize: '0.7rem', background: 'rgba(var(--rgb-violet-500), 0.25)', border: '1px solid rgba(var(--rgb-violet-500), 0.4)', padding: '2px 8px', borderRadius: '12px', color: 'var(--color-purple-400)', fontWeight: 700 }}>
              {displayClusters.length} Nodes
            </span>
          </h3>
          <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
            {hasActiveSearch 
              ? `Search matching ${displayClusters.length} clusters for "${searchQuery}"`
              : `Interactive Fibonacci Starfield (${is3DMode ? '3D WebGL Hologram' : `Zoom: ${Math.round(zoomLevel * 100)}%`})`}
          </p>
        </div>

        {/* Focus Lens Status Filter Bar & Searchable Combobox */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <ClusterCombobox 
            clusters={rawList} 
            onSelectCluster={handleClusterClick} 
            placeholder="Find cluster by name, cloud, status..."
          />

          <button
            onClick={() => { soundFx.playClick(); setStatusFilter('ALL'); }}
            style={{
              background: statusFilter === 'ALL' ? 'rgba(var(--rgb-violet-500), 0.35)' : 'rgba(var(--rgb-slate-900), 0.65)',
              border: `1px solid ${statusFilter === 'ALL' ? 'var(--color-purple-400)' : 'rgba(var(--rgb-white), 0.1)'}`,
              borderRadius: '16px',
              padding: '3px 10px',
              fontSize: '0.72rem',
              fontWeight: 700,
              color: statusFilter === 'ALL' ? 'var(--color-white)' : 'var(--text-muted)',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '4px'
            }}
          >
            <span>All</span>
            <span style={{ opacity: 0.8 }}>({totalCount})</span>
          </button>

          {criticalCount > 0 && (
            <button
              onClick={() => { soundFx.playClick(); setStatusFilter('CRITICAL'); }}
              style={{
                background: statusFilter === 'CRITICAL' ? 'rgba(var(--rgb-red-500), 0.35)' : 'rgba(var(--rgb-slate-900), 0.65)',
                border: `1px solid ${statusFilter === 'CRITICAL' ? 'var(--color-red-500)' : 'rgba(var(--rgb-red-500), 0.3)'}`,
                borderRadius: '16px',
                padding: '3px 10px',
                fontSize: '0.72rem',
                fontWeight: 700,
                color: statusFilter === 'CRITICAL' ? 'var(--color-white)' : 'var(--color-red-500)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px'
              }}
            >
              <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-red-500)', boxShadow: '0 0 6px var(--color-red-500)' }} />
              <span>Critical</span>
              <span>({criticalCount})</span>
            </button>
          )}

          {warningCount > 0 && (
            <button
              onClick={() => { soundFx.playClick(); setStatusFilter('WARNING'); }}
              style={{
                background: statusFilter === 'WARNING' ? 'rgba(var(--rgb-amber-500), 0.35)' : 'rgba(var(--rgb-slate-900), 0.65)',
                border: `1px solid ${statusFilter === 'WARNING' ? 'var(--color-amber-500)' : 'rgba(var(--rgb-amber-500), 0.3)'}`,
                borderRadius: '16px',
                padding: '3px 10px',
                fontSize: '0.72rem',
                fontWeight: 700,
                color: statusFilter === 'WARNING' ? 'var(--color-white)' : 'var(--color-amber-500)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px'
              }}
            >
              <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-amber-500)' }} />
              <span>Warning</span>
              <span>({warningCount})</span>
            </button>
          )}

          {healthyCount > 0 && (
            <button
              onClick={() => { soundFx.playClick(); setStatusFilter('HEALTHY'); }}
              style={{
                background: statusFilter === 'HEALTHY' ? 'rgba(var(--rgb-emerald-500), 0.35)' : 'rgba(var(--rgb-slate-900), 0.65)',
                border: `1px solid ${statusFilter === 'HEALTHY' ? 'var(--color-emerald-500)' : 'rgba(var(--rgb-emerald-500), 0.3)'}`,
                borderRadius: '16px',
                padding: '3px 10px',
                fontSize: '0.72rem',
                fontWeight: 700,
                color: statusFilter === 'HEALTHY' ? 'var(--color-white)' : 'var(--color-emerald-500)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px'
              }}
            >
              <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-emerald-500)' }} />
              <span>Healthy</span>
              <span>({healthyCount})</span>
            </button>
          )}

          {offlineCount > 0 && (
            <button
              onClick={() => { soundFx.playClick(); setStatusFilter('OFFLINE'); }}
              style={{
                background: statusFilter === 'OFFLINE' ? 'rgba(var(--rgb-slate-500), 0.35)' : 'rgba(var(--rgb-slate-900), 0.65)',
                border: `1px solid ${statusFilter === 'OFFLINE' ? 'var(--color-slate-400)' : 'rgba(var(--rgb-slate-500), 0.3)'}`,
                borderRadius: '16px',
                padding: '3px 10px',
                fontSize: '0.72rem',
                fontWeight: 700,
                color: statusFilter === 'OFFLINE' ? 'var(--color-white)' : 'var(--color-slate-400)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px'
              }}
            >
              <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-slate-500)' }} />
              <span>Offline</span>
              <span>({offlineCount})</span>
            </button>
          )}
        </div>
      </div>

      {/* Top Right: Mode, Zoom & Camera Reset Controls */}
      <div style={{ position: 'absolute', top: '16px', right: '20px', display: 'flex', gap: '8px', zIndex: 10 }}>
        <button 
          className="btn btn-primary"
          onClick={() => { soundFx.playClick(); setIs3DMode(!is3DMode); }}
          style={{ padding: '6px 12px', fontSize: '0.78rem', background: is3DMode ? 'linear-gradient(135deg, var(--color-cyan-500), var(--color-blue-500))' : 'linear-gradient(135deg, var(--color-violet-500), var(--color-cyan-500))' }}
          title="Toggle 2D Orbit / 3D Starfield"
        >
          {is3DMode ? <Orbit size={14} /> : <Sparkles size={14} />}
          <span>{is3DMode ? '2D Orbit' : <><span aria-hidden="true">🚀</span> 3D Starfield</>}</span>
        </button>

        <button 
          className="btn btn-secondary" 
          onClick={handleResetView} 
          style={{ padding: '6px 10px', fontSize: '0.75rem', borderRadius: '8px', display: 'flex', alignItems: 'center', gap: '4px' }} 
          title="Reset Camera, Filter & Zoom"
        >
          <RotateCcw size={14} />
          <span>Reset</span>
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

      {/* Empty Search / Filter Result State */}
      {displayClusters.length === 0 ? (
        <div style={{
          width: '100%',
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '12px',
          background: 'rgba(var(--rgb-ink-950), 0.75)',
          padding: '24px',
          textAlign: 'center'
        }}>
          <Filter size={40} color="var(--accent-purple)" />
          <h4 style={{ fontSize: '1.1rem', color: 'var(--color-white)' }}>No Clusters in Filter View</h4>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', maxWidth: '380px' }}>
            {hasActiveSearch 
              ? `No clusters match the query "${searchQuery}".`
              : `No clusters currently in ${statusFilter} state.`}
          </p>
          <button 
            className="btn btn-secondary" 
            onClick={handleResetView}
            style={{ fontSize: '0.8rem', padding: '6px 14px' }}
          >
            Show All Clusters
          </button>
        </div>
      ) : is3DMode ? (
        <FleetUniverse3D 
          key={`3d-${resetCount}`}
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
                stroke={c.isMatch ? 'var(--color-sky-400)' : (c.isOffline ? 'rgba(var(--rgb-slate-500), 0.25)' : c.color)} 
                strokeWidth={c.isMatch ? "2" : (c.isOffline ? "0.6" : (c.isCritical ? "1.8" : "0.8"))} 
                strokeOpacity={c.isMatch ? "0.8" : (c.isOffline ? "0.2" : (c.isCritical ? "0.7" : "0.25"))} 
                strokeDasharray={c.isOffline ? "2 6" : (c.isCritical ? "none" : "4 6")} 
              />
            ))}

            {/* Concentric Galaxy Rings */}
            <ellipse cx="50%" cy="50%" rx="46%" ry="32%" fill="none" stroke="rgba(var(--rgb-violet-500), 0.15)" strokeWidth="1.2" strokeDasharray="4 6" />
            <ellipse cx="50%" cy="50%" rx="38%" ry="26%" fill="none" stroke="rgba(var(--rgb-violet-500), 0.2)" strokeWidth="1.5" strokeDasharray="4 4" />
            <ellipse cx="50%" cy="50%" rx="30%" ry="21%" fill="none" stroke="rgba(var(--rgb-amber-500), 0.25)" strokeWidth="1.5" />
            <ellipse cx="50%" cy="50%" rx="20%" ry="14%" fill="none" stroke="rgba(var(--rgb-red-500), 0.35)" strokeWidth="1.8" />

            <defs>
              <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="var(--color-white)" stopOpacity="1" />
                <stop offset="30%" stopColor="var(--color-purple-400)" stopOpacity="1" />
                <stop offset="70%" stopColor="var(--color-violet-500)" stopOpacity="0.8" />
                <stop offset="100%" stopColor="var(--color-blue-500)" stopOpacity="0" />
              </radialGradient>
            </defs>
            <circle cx="50%" cy="50%" r="35" fill="url(#coreGlow)" style={{ filter: 'drop-shadow(0 0 25px var(--color-violet-500))' }} />
            <circle cx="50%" cy="50%" r="14" fill="var(--color-white)" opacity="0.95" />
          </svg>

          {/* Orbiting Cluster Polyhedrons with Auto-LOD & Cloud Provider Badges */}
          {displayClusters.map((c, idx) => {
            const isHovered = hoveredClusterId === (c.cluster_id || c.name);
            const isKeyboardSelected = selectedClusterIndex === idx;
            const showFullBadge = !isHighDensity || c.isCritical || c.isWarning || c.isMatch || isHovered || isKeyboardSelected;

            return (
              <div 
                key={c.cluster_id || c.name} 
                {...activatableProps(() => handleClusterClick(c))}
                onMouseEnter={() => setHoveredClusterId(c.cluster_id || c.name)}
                onMouseLeave={() => setHoveredClusterId(null)}
                style={{
                  position: 'absolute',
                  top: `${c.y}%`,
                  left: `${c.x}%`,
                  transform: `translate(-50%, -50%) scale(${isHovered || isKeyboardSelected ? 1.15 : 1})`,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  cursor: 'pointer',
                  zIndex: c.isCritical ? 40 : (isHovered || isKeyboardSelected ? 50 : 20),
                  transition: 'transform 0.18s cubic-bezier(0.16, 1, 0.3, 1)'
                }}
                title={`Click to inspect ${c.name} (${c.overall_status})`}
              >
                {/* Node Gem / Star */}
                <div style={{
                  width: c.isOffline ? '12px' : (c.isCritical ? '22px' : (isHighDensity ? '14px' : '18px')),
                  height: c.isOffline ? '12px' : (c.isCritical ? '22px' : (isHighDensity ? '14px' : '18px')),
                  borderRadius: (c.isCritical || c.isOffline) ? '50%' : '4px',
                  transform: (c.isCritical || c.isOffline) ? 'none' : 'rotate(45deg)',
                  background: c.color,
                  boxShadow: c.isOffline
                    ? 'none'
                    : (c.isCritical 
                        ? `0 0 20px var(--color-red-500), 0 0 40px rgba(var(--rgb-red-500), 0.7)`
                        : (c.isMatch ? `0 0 25px var(--color-sky-400)` : `0 0 14px ${c.color}`)),
                  border: isKeyboardSelected 
                    ? '2px solid var(--color-purple-400)' 
                    : (c.isOffline
                        ? '1px solid rgba(var(--rgb-slate-400), 0.4)'
                        : (c.isCritical ? '2px solid var(--color-white)' : (c.isMatch ? '2px solid var(--color-sky-400)' : '1.5px solid rgba(var(--rgb-white), 0.9)'))),
                  animation: (c.isCritical && !c.isOffline) ? 'pulseGlow 1.5s infinite' : 'none'
                }} />

                {/* Auto-LOD Badge / Expansion */}
                {showFullBadge && (
                  <div style={{
                    background: isKeyboardSelected 
                      ? 'rgba(var(--rgb-violet-500), 0.5)'
                      : (c.isOffline
                          ? 'rgba(var(--rgb-slate-900), 0.85)'
                          : (c.isCritical 
                              ? 'rgba(var(--rgb-red-500), 0.3)' 
                              : (c.isMatch ? 'rgba(var(--rgb-sky-500), 0.3)' : 'rgba(var(--rgb-slate-900), 0.88)'))),
                    border: isKeyboardSelected 
                      ? '1px solid var(--color-purple-400)' 
                      : (c.isOffline
                          ? '1px solid rgba(var(--rgb-slate-500), 0.3)'
                          : (c.isCritical ? '1px solid var(--color-red-500)' : (c.isMatch ? '1px solid var(--color-sky-400)' : '1px solid var(--border-color)'))),
                    padding: '3px 8px',
                    borderRadius: '6px',
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    color: 'var(--color-white)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '2px',
                    backdropFilter: 'blur(8px)',
                    boxShadow: isKeyboardSelected ? '0 0 15px rgba(var(--rgb-purple-400), 0.5)' : (c.isCritical ? '0 0 15px rgba(var(--rgb-red-500), 0.4)' : 'none'),
                    whiteSpace: 'nowrap'
                  }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                      {c.isOffline && <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-slate-500)' }} />}
                      {c.isCritical && <AlertTriangle size={11} color="var(--color-red-500)" />}
                      <span>{c.name}</span>
                      {c.isOffline && (
                        <span style={{ color: 'var(--color-slate-400)', fontSize: '0.65rem', fontWeight: 600 }}>
                          (Offline)
                        </span>
                      )}
                      {!c.isOffline && c.problematic_pods_count > 0 && (
                        <span style={{ color: 'var(--color-red-500)', fontSize: '0.68rem', fontWeight: 800 }}>
                          ({c.problematic_pods_count} crash)
                        </span>
                      )}
                    </div>
                    {c.provider && (
                      <div style={{ fontSize: '0.62rem', color: 'var(--color-slate-400)', fontWeight: 500 }}>
                        {c.provider}
                      </div>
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
