import React, { useRef, useEffect, useState, useCallback, useMemo } from 'react';
import ClusterCombobox from './ClusterCombobox';
import { soundFx } from '../utils/audioFx';
import { paletteColor, paletteRgba } from '../utils/palette';

export default function FleetUniverse3D({ clusters, searchQuery, onSelectCluster }) {
  const canvasRef = useRef(null);
  const [rotation, setRotation] = useState({ x: 0.2, y: 0 });
  const [hoveredCluster, setHoveredCluster] = useState(null);
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return Boolean(window.matchMedia('(prefers-reduced-motion: reduce)')?.matches);
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined;
    const mql = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (!mql) return undefined;
    const handleChange = (event) => setPrefersReducedMotion(Boolean(event.matches));
    setPrefersReducedMotion(Boolean(mql.matches));
    if (typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', handleChange);
      return () => mql.removeEventListener('change', handleChange);
    }
    if (typeof mql.addListener === 'function') {
      mql.addListener(handleChange);
      return () => mql.removeListener(handleChange);
    }
    return undefined;
  }, []);

  const isDraggingRef = useRef(false);
  const mouseDownPosRef = useRef({ x: 0, y: 0 });
  const mouseDownTargetRef = useRef(null);
  const lastMousePosRef = useRef({ x: 0, y: 0 });
  const hasMovedRef = useRef(false);
  const projectedClustersRef = useRef([]);

  // Static persistent stars buffer (Zero-allocation)
  const starsRef = useRef(null);
  if (!starsRef.current) {
    starsRef.current = Array.from({ length: 150 }, () => ({
      x: (Math.random() - 0.5) * 1200,
      y: (Math.random() - 0.5) * 1200,
      z: Math.random() * 900 + 100,
      size: Math.random() * 1.5 + 0.5
    }));
  }

  // Cached gradient and dimensions
  const cachedGradRef = useRef(null);
  const lastDimensionsRef = useRef({ width: 0, height: 0 });

  const hasActiveSearch = Boolean(searchQuery && searchQuery.trim().length > 0);
  const displayClusters = useMemo(() => ((clusters && clusters.length > 0) ? clusters : []), [clusters]);
  const totalClusters = displayClusters.length;
  const isHighDensity = totalClusters > 15;

  // Hit test helper prioritizing front-most planets and including both sphere & label badge
  const hitTestCluster = useCallback((screenX, screenY) => {
    let closest = null;
    let minDistance = Infinity;

    // Sort by depth (closest to camera first)
    const sorted = [...projectedClustersRef.current].sort((a, b) => a.finalZ - b.finalZ);

    for (const p of sorted) {
      const dist = Math.hypot(screenX - p.screenX, screenY - p.screenY);
      // Generous 36px hit radius or 2.5x planet visual size
      const hitRadius = Math.max(36, p.planetSize * 2.5);
      const isWithinSphere = dist <= hitRadius;

      // Check if clicking directly on the cluster's text badge below the planet
      const isWithinLabelBadge = p.pillX !== undefined && 
        screenX >= p.pillX - 6 && 
        screenX <= p.pillX + p.pillWidth + 6 && 
        screenY >= p.pillY - 4 && 
        screenY <= p.pillY + p.pillHeight + 6;

      if ((isWithinSphere || isWithinLabelBadge) && dist < minDistance) {
        minDistance = dist;
        closest = p.cluster;
      }
    }
    return closest;
  }, []);

  // Mouse Down: Start tracking click/drag intent and lock initial target
  const handleMouseDown = (e) => {
    const canvas = canvasRef.current;
    if (canvas) {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      mouseDownTargetRef.current = hitTestCluster(mx, my);
    }

    mouseDownPosRef.current = { x: e.clientX, y: e.clientY };
    lastMousePosRef.current = { x: e.clientX, y: e.clientY };
    hasMovedRef.current = false;
    isDraggingRef.current = false;
  };

  // Mouse Move: Only drag camera if moved > 12px (Micro-drag tolerance)
  const handleMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    setMousePos({ x: e.clientX, y: e.clientY });

    const moveDist = Math.hypot(e.clientX - mouseDownPosRef.current.x, e.clientY - mouseDownPosRef.current.y);

    if (e.buttons === 1 && moveDist > 12) {
      isDraggingRef.current = true;
      hasMovedRef.current = true;

      const deltaX = e.clientX - lastMousePosRef.current.x;
      const deltaY = e.clientY - lastMousePosRef.current.y;
      lastMousePosRef.current = { x: e.clientX, y: e.clientY };

      setRotation((prev) => ({
        x: Math.max(-1.2, Math.min(1.2, prev.x + deltaY * 0.005)),
        y: prev.y + deltaX * 0.005
      }));
    } else {
      // Hit-test on hover
      const found = hitTestCluster(mx, my);
      setHoveredCluster(found);
    }
  };

  // Mouse Up: Direct click resolution if drag threshold wasn't breached
  const handleMouseUp = (e) => {
    const wasDrag = hasMovedRef.current;
    const moveDist = Math.hypot(e.clientX - mouseDownPosRef.current.x, e.clientY - mouseDownPosRef.current.y);
    isDraggingRef.current = false;
    hasMovedRef.current = false;

    if (!wasDrag || moveDist < 12) {
      const canvas = canvasRef.current;
      if (canvas) {
        const rect = canvas.getBoundingClientRect();
        const clickX = e.clientX - rect.left;
        const clickY = e.clientY - rect.top;
        const targetCluster = mouseDownTargetRef.current || hitTestCluster(clickX, clickY) || hoveredCluster;

        if (targetCluster && onSelectCluster) {
          soundFx.playOrbitPing();
          onSelectCluster(targetCluster);
        }
      }
    }
    mouseDownTargetRef.current = null;
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d', { alpha: true, desynchronized: true });
    let animationFrameId;
    let angleOffset = 0;
    let isTabVisible = !document.hidden;

    // Background tab visibility throttler (0% CPU when tab is hidden)
    const handleVisibilityChange = () => {
      isTabVisible = !document.hidden;
      if (isTabVisible && !prefersReducedMotion) {
        animationFrameId = requestAnimationFrame(render);
      } else if (animationFrameId) {
        cancelAnimationFrame(animationFrameId);
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    const stars = starsRef.current;

    const render = () => {
      if (!isTabVisible) return;

      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
        lastDimensionsRef.current = { width, height };
        cachedGradRef.current = null; // Rebuild gradient on resize
      }

      ctx.clearRect(0, 0, width, height);
      const centerX = width / 2;
      const centerY = height / 2;

      // 1. Draw 3D Background Stars (Frustum Culled)
      stars.forEach((star) => {
        const perspective = 450 / (star.z + 1);
        const sx = centerX + star.x * perspective;
        const sy = centerY + star.y * perspective;
        
        // Frustum Cull off-screen stars
        if (sx >= -10 && sx <= width + 10 && sy >= -10 && sy <= height + 10) {
          const alpha = Math.min(1, Math.max(0.1, 1 - star.z / 1000));
          ctx.fillStyle = paletteRgba('purple-400', alpha * 0.6);
          ctx.beginPath();
          ctx.arc(sx, sy, star.size * perspective * 1.4, 0, Math.PI * 2);
          ctx.fill();
        }
      });

      // 2. Draw 3D Central Core with Cached Gradient
      if (!cachedGradRef.current) {
        const coreGrad = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, 60);
        coreGrad.addColorStop(0, paletteColor('white'));
        coreGrad.addColorStop(0.25, paletteColor('purple-400'));
        coreGrad.addColorStop(0.6, paletteColor('violet-500'));
        coreGrad.addColorStop(1, paletteRgba('blue-500', 0));
        cachedGradRef.current = coreGrad;
      }

      ctx.fillStyle = cachedGradRef.current;
      ctx.beginPath();
      ctx.arc(centerX, centerY, 60, 0, Math.PI * 2);
      ctx.fill();

      // Core white star
      ctx.fillStyle = paletteColor('white');
      ctx.beginPath();
      ctx.arc(centerX, centerY, 14, 0, Math.PI * 2);
      ctx.fill();

      // 3. Draw 3D Fibonacci Galaxy Spiral Orbits (Frustum & Depth Culled)
      // Magnetic Hover Pause & Reduced Motion: keep stationary when hovering or when reduced motion is enabled
      if (!prefersReducedMotion && !hoveredCluster) {
        angleOffset += 0.0025;
      }
      const radiusBase = Math.min(width, height) * 0.36;
      const goldenAngle = Math.PI * (3 - Math.sqrt(5)); // ~137.5 degrees (Fibonacci Phyllotaxis)

      const projected = [];

      // Sort clusters so critical ones rotate closer to center and render on top, offline at bottom
      const sortedClusters = [...displayClusters].sort((a, b) => {
        const aCrit = a.overall_status === 'Critical' ? 2 : (a.overall_status === 'Warning' ? 1 : (a.overall_status === 'Offline' ? -1 : 0));
        const bCrit = b.overall_status === 'Critical' ? 2 : (b.overall_status === 'Warning' ? 1 : (b.overall_status === 'Offline' ? -1 : 0));
        return bCrit - aCrit;
      });

      // Precalculate camera trig matrices
      const cosX = Math.cos(rotation.x);
      const sinX = Math.sin(rotation.x);
      const cosY = Math.cos(rotation.y);
      const sinY = Math.sin(rotation.y);

      sortedClusters.forEach((c, idx) => {
        const isOffline = c.overall_status === 'Offline';
        const isCritical = (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && !isOffline;
        const isWarning = (c.overall_status === 'Warning' || (c.problematic_pods_count || 0) > 0) && !isOffline;
        const isHovered = hoveredCluster && (hoveredCluster.cluster_id || hoveredCluster.name) === (c.cluster_id || c.name);

        // Fibonacci Spiral Math for Collision-Free Distribution
        let rRatio;
        if (isCritical) {
          rRatio = 0.45 + (idx % 3) * 0.1; // Inner Core Orbit
        } else if (isWarning) {
          rRatio = 0.7 + (idx % 4) * 0.08; // Mid Orbit
        } else if (isOffline) {
          rRatio = 1.25 + (idx % 3) * 0.08; // Outer Dormant Orbit
        } else {
          rRatio = 0.85 + Math.sqrt(idx / (totalClusters || 1)) * 0.4; // Outer Spiral Arms
        }

        const angle = idx * goldenAngle + angleOffset;
        const radius = radiusBase * rRatio;

        const rawX = Math.cos(angle) * radius;
        const rawZ = Math.sin(angle) * (radius * 0.55);
        const rawY = Math.sin(angle * 2.5 + idx) * 35;

        // Apply 3D Camera Rotation Matrix
        const rotX = rawX * cosY - rawZ * sinY;
        const rotZ = rawX * sinY + rawZ * cosY;
        const rotY = rawY * cosX - rotZ * sinX;
        const finalZ = rawY * sinX + rotZ * cosX + 500;

        // 3D Depth & Frustum Culling: Skip if behind camera or far offscreen
        if (finalZ < 60) return;

        const perspective = 500 / Math.max(100, finalZ);
        const screenX = centerX + rotX * perspective;
        const screenY = centerY + rotY * perspective;

        if (screenX < -80 || screenX > width + 80 || screenY < -80 || screenY > height + 80) return;
        
        // Base planet size + hover magnification (+35%)
        let baseSize = (isCritical ? 16 : (isHighDensity ? 8 : 12)) * perspective;
        if (isHovered) baseSize *= 1.35;
        const planetSize = Math.max(isCritical ? 10 : 5, baseSize);

        const color = paletteColor(isOffline ? 'slate-500' : (isCritical ? 'red-500' : (isWarning ? 'amber-500' : 'emerald-500')));

        const labelText = isOffline
          ? `${c.name} (Offline)`
          : (isCritical && c.problematic_pods_count > 0 
              ? `${c.name} (${c.problematic_pods_count} crash)` 
              : `${c.name}`);
        ctx.font = `bold ${Math.round((isHovered ? 12 : 11) * perspective)}px Outfit, sans-serif`;
        const textWidth = ctx.measureText(labelText).width;
        
        const pillX = screenX - textWidth / 2 - 7;
        const pillY = screenY + planetSize + 5;
        const pillWidth = textWidth + 14;
        const pillHeight = 18 * perspective;

        projected.push({
          cluster: c,
          screenX,
          screenY,
          planetSize,
          finalZ,
          pillX,
          pillY,
          pillWidth,
          pillHeight
        });

        // 3a. Draw Connecting Laser Beam to Core
        ctx.strokeStyle = hasActiveSearch 
          ? paletteRgba('sky-400', 0.7 * perspective)
          : (isOffline 
              ? paletteRgba('slate-500', 0.15 * perspective)
              : (isCritical ? paletteRgba('red-500', 0.7 * perspective) : paletteRgba('emerald-500', 0.18 * perspective)));
        ctx.lineWidth = (hasActiveSearch ? 2 : (isOffline ? 0.6 : (isCritical ? 1.8 : 0.8))) * perspective;
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(screenX, screenY);
        ctx.stroke();

        // 3b. Draw 3D Planet Glow Sphere / Star Beacon
        const glowRadius = planetSize * (isHovered ? 3.0 : (isCritical ? 2.4 : 1.8));
        const planetGrad = ctx.createRadialGradient(screenX, screenY, 0, screenX, screenY, glowRadius);
        planetGrad.addColorStop(0, paletteColor('white'));
        planetGrad.addColorStop(0.35, color);
        planetGrad.addColorStop(1, paletteRgba('black', 0));

        ctx.fillStyle = planetGrad;
        ctx.beginPath();
        ctx.arc(screenX, screenY, glowRadius, 0, Math.PI * 2);
        ctx.fill();

        // Pulsing alert ring for critical or hovered nodes
        if (!isOffline && (isCritical || isHovered)) {
          ctx.strokeStyle = isHovered ? paletteColor('purple-400') : paletteRgba('red-500', 0.8 * perspective);
          ctx.lineWidth = (isHovered ? 2.5 : 1.5) * perspective;
          ctx.beginPath();
          ctx.arc(screenX, screenY, planetSize * (isHovered ? 3.2 : 2.8), 0, Math.PI * 2);
          ctx.stroke();
        }

        // 3c. Auto-LOD Label Rendering (Render full badge if critical, warned, searched, or hovered)
        const showLabel = !isHighDensity || isCritical || isWarning || hasActiveSearch || isHovered;
        if (showLabel) {
          ctx.fillStyle = isHovered 
            ? paletteRgba('violet-500', 0.75)
            : (isCritical 
                ? paletteRgba('red-500', 0.4)
                : (hasActiveSearch ? paletteRgba('sky-500', 0.4) : paletteRgba('slate-900', 0.88)));
          ctx.strokeStyle = isHovered ? paletteColor('purple-400') : (isCritical ? paletteColor('red-500') : (hasActiveSearch ? paletteColor('sky-400') : paletteRgba('white', 0.2)));
          ctx.lineWidth = isHovered ? 1.5 : 1;
          
          ctx.beginPath();
          ctx.roundRect(pillX, pillY, pillWidth, pillHeight, 5);
          ctx.fill();
          ctx.stroke();

          ctx.fillStyle = paletteColor('white');
          ctx.fillText(labelText, pillX + 7, pillY + 12 * perspective);
        }
      });

      projectedClustersRef.current = projected;
      if (!prefersReducedMotion) {
        animationFrameId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      if (animationFrameId) {
        cancelAnimationFrame(animationFrameId);
      }
    };
  }, [displayClusters, rotation, hasActiveSearch, hoveredCluster, totalClusters, isHighDensity, prefersReducedMotion]);

  return (
    <div 
      style={{ width: '100%', height: '100%', position: 'relative', cursor: isDraggingRef.current ? 'grabbing' : (hoveredCluster ? 'pointer' : 'grab') }}
      onMouseDown={handleMouseDown}
      onMouseMove={handleMouseMove}
      onMouseUp={handleMouseUp}
      onMouseLeave={() => { setHoveredCluster(null); isDraggingRef.current = false; }}
    >
      <canvas ref={canvasRef} style={{ width: '100%', height: '100%', display: 'block' }} />

      {/* Floating 3D Holographic Telemetry HUD on Hover */}
      {hoveredCluster && (
        <div style={{
          position: 'fixed',
          left: `${mousePos.x}px`,
          top: `${mousePos.y - 14}px`,
          transform: 'translate(-50%, -100%)',
          background: 'rgba(var(--rgb-slate-900), 0.96)',
          backdropFilter: 'blur(16px)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.55)',
          borderRadius: '12px',
          padding: '12px 16px',
          boxShadow: '0 15px 35px rgba(var(--rgb-black), 0.8), 0 0 20px rgba(var(--rgb-violet-500), 0.35)',
          zIndex: 9999,
          pointerEvents: 'none',
          minWidth: '230px',
          fontSize: '0.8rem',
          color: 'var(--color-slate-200)'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
            <strong style={{ color: 'var(--color-white)', fontSize: '0.88rem' }}>{hoveredCluster.name}</strong>
            <span className={`badge ${hoveredCluster.overall_status === 'Offline' ? 'badge-offline' : (hoveredCluster.overall_status === 'Healthy' ? 'badge-healthy' : (hoveredCluster.overall_status === 'Warning' ? 'badge-warning' : 'badge-critical'))}`} style={{ fontSize: '0.68rem', padding: '2px 6px' }}>
              {hoveredCluster.overall_status}
            </span>
          </div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginBottom: '6px' }}>
            {hoveredCluster.provider || 'Kubernetes'} • 3D Telemetry
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px', fontSize: '0.72rem', background: 'var(--color-ink-950)', padding: '6px 8px', borderRadius: '6px' }}>
            <div>Nodes: <span style={{ color: 'var(--color-sky-400)', fontWeight: 700 }}>{hoveredCluster.ready_nodes || 0}/{hoveredCluster.total_nodes || 0}</span></div>
            <div>Pods: <span style={{ color: 'var(--color-emerald-200)', fontWeight: 700 }}>{hoveredCluster.total_pods || 0}</span></div>
            <div>Failing: <span style={{ color: (hoveredCluster.problematic_pods_count || 0) > 0 ? 'var(--color-red-500)' : 'var(--color-emerald-500)', fontWeight: 700 }}>{hoveredCluster.problematic_pods_count || 0}</span></div>
            <div>Action: <span style={{ color: 'var(--color-purple-400)', fontWeight: 700 }}><span aria-hidden="true">⚡</span> Click to Inspect</span></div>
          </div>
        </div>
      )}

      {/* Clean Centered 3D Cluster Search & Selection Dock */}
      {displayClusters.length > 0 && (
        <div style={{
          position: 'absolute',
          bottom: '18px',
          left: '50%',
          transform: 'translateX(-50%)',
          zIndex: 100,
          display: 'flex',
          justifyContent: 'center'
        }}>
          <ClusterCombobox
            clusters={displayClusters}
            selectedCluster={hoveredCluster}
            onSelectCluster={onSelectCluster}
            align="top"
            placeholder="Search 3D galaxy by name, cloud, status..."
          />
        </div>
      )}
    </div>
  );
}
