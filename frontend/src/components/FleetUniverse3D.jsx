import React, { useRef, useEffect, useState, useCallback } from 'react';
import { SearchX, AlertTriangle, CheckCircle2, AlertCircle, Layers, Server } from 'lucide-react';
import ClusterCombobox from './ClusterCombobox';
import { soundFx } from '../utils/audioFx';

export default function FleetUniverse3D({ clusters, searchQuery, onSelectCluster }) {
  const canvasRef = useRef(null);
  const [rotation, setRotation] = useState({ x: 0.2, y: 0 });
  const [hoveredCluster, setHoveredCluster] = useState(null);
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });
  const [isHoveredOverCanvas, setIsHoveredOverCanvas] = useState(false);

  const isDraggingRef = useRef(false);
  const mouseDownPosRef = useRef({ x: 0, y: 0 });
  const lastMousePosRef = useRef({ x: 0, y: 0 });
  const hasMovedRef = useRef(false);
  const projectedClustersRef = useRef([]);

  const hasActiveSearch = Boolean(searchQuery && searchQuery.trim().length > 0);
  const displayClusters = (clusters && clusters.length > 0) ? clusters : [];
  const totalClusters = displayClusters.length;
  const isHighDensity = totalClusters > 15;

  // Hit test helper
  const hitTestCluster = useCallback((screenX, screenY) => {
    let closest = null;
    let minDistance = Infinity;

    for (const p of projectedClustersRef.current) {
      const dist = Math.hypot(screenX - p.screenX, screenY - p.screenY);
      // Generous 30px hit radius or 2.2x planet visual size
      const hitRadius = Math.max(30, p.planetSize * 2.2);
      if (dist <= hitRadius && dist < minDistance) {
        minDistance = dist;
        closest = p.cluster;
      }
    }
    return closest;
  }, []);

  // Mouse Down: Start tracking click/drag intent
  const handleMouseDown = (e) => {
    mouseDownPosRef.current = { x: e.clientX, y: e.clientY };
    lastMousePosRef.current = { x: e.clientX, y: e.clientY };
    hasMovedRef.current = false;
    isDraggingRef.current = false;
  };

  // Mouse Move: Only drag camera if moved > 5px (Drag Threshold Guard)
  const handleMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    setMousePos({ x: e.clientX, y: e.clientY });

    const moveDist = Math.hypot(e.clientX - mouseDownPosRef.current.x, e.clientY - mouseDownPosRef.current.y);

    if (e.buttons === 1 && moveDist > 5) {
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
    isDraggingRef.current = false;
    hasMovedRef.current = false;

    if (!wasDrag) {
      const canvas = canvasRef.current;
      if (canvas) {
        const rect = canvas.getBoundingClientRect();
        const clickX = e.clientX - rect.left;
        const clickY = e.clientY - rect.top;
        const targetCluster = hitTestCluster(clickX, clickY) || hoveredCluster;

        if (targetCluster && onSelectCluster) {
          soundFx.playOrbitPing();
          onSelectCluster(targetCluster);
        }
      }
    }
  };

  const handleClusterPillClick = (c, e) => {
    e.stopPropagation();
    soundFx.playOrbitPing();
    if (onSelectCluster) {
      onSelectCluster(c);
    }
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let animationFrameId;
    let angleOffset = 0;

    // Generate 150 background 3D stars
    const stars = Array.from({ length: 150 }, () => ({
      x: (Math.random() - 0.5) * 1200,
      y: (Math.random() - 0.5) * 1200,
      z: Math.random() * 900 + 100,
      size: Math.random() * 1.5 + 0.5
    }));

    const render = () => {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }

      ctx.clearRect(0, 0, width, height);
      const centerX = width / 2;
      const centerY = height / 2;

      // 1. Draw 3D Background Stars
      stars.forEach((star) => {
        const perspective = 450 / (star.z + 1);
        const sx = centerX + star.x * perspective;
        const sy = centerY + star.y * perspective;
        if (sx >= 0 && sx <= width && sy >= 0 && sy <= height) {
          const alpha = Math.min(1, Math.max(0.1, 1 - star.z / 1000));
          ctx.fillStyle = `rgba(192, 132, 252, ${alpha * 0.6})`;
          ctx.beginPath();
          ctx.arc(sx, sy, star.size * perspective * 1.4, 0, Math.PI * 2);
          ctx.fill();
        }
      });

      // 2. Draw 3D Central Core (ZELQORA Intelligence Hub)
      const coreGrad = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, 60);
      coreGrad.addColorStop(0, '#FFFFFF');
      coreGrad.addColorStop(0.25, '#C084FC');
      coreGrad.addColorStop(0.6, '#8B5CF6');
      coreGrad.addColorStop(1, 'rgba(59, 130, 246, 0)');

      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(centerX, centerY, 60, 0, Math.PI * 2);
      ctx.fill();

      // Core white star
      ctx.fillStyle = '#FFFFFF';
      ctx.beginPath();
      ctx.arc(centerX, centerY, 14, 0, Math.PI * 2);
      ctx.fill();

      // 3. Draw 3D Fibonacci Galaxy Spiral Orbits
      // Orbit slows down by 80% when hovering a planet so it is stable under cursor
      angleOffset += (hoveredCluster ? 0.0006 : 0.0025);
      const radiusBase = Math.min(width, height) * 0.36;
      const goldenAngle = Math.PI * (3 - Math.sqrt(5)); // ~137.5 degrees (Fibonacci Phyllotaxis)

      const projected = [];

      // Sort clusters so critical ones rotate closer to center and render on top
      const sortedClusters = [...displayClusters].sort((a, b) => {
        const aCrit = a.overall_status === 'Critical' ? 1 : 0;
        const bCrit = b.overall_status === 'Critical' ? 1 : 0;
        return bCrit - aCrit;
      });

      sortedClusters.forEach((c, idx) => {
        const isCritical = c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2;
        const isWarning = c.overall_status === 'Warning' || (c.problematic_pods_count || 0) > 0;
        const isHovered = hoveredCluster && (hoveredCluster.cluster_id || hoveredCluster.name) === (c.cluster_id || c.name);

        // Fibonacci Spiral Math for Collision-Free Distribution
        let rRatio;
        if (isCritical) {
          rRatio = 0.45 + (idx % 3) * 0.1; // Inner Core Orbit
        } else if (isWarning) {
          rRatio = 0.7 + (idx % 4) * 0.08; // Mid Orbit
        } else {
          rRatio = 0.85 + Math.sqrt(idx / (totalClusters || 1)) * 0.4; // Outer Spiral Arms
        }

        const angle = idx * goldenAngle + angleOffset;
        const radius = radiusBase * rRatio;

        const rawX = Math.cos(angle) * radius;
        const rawZ = Math.sin(angle) * (radius * 0.55);
        const rawY = Math.sin(angle * 2.5 + idx) * 35;

        // Apply 3D Camera Rotation Matrix
        const cosX = Math.cos(rotation.x);
        const sinX = Math.sin(rotation.x);
        const cosY = Math.cos(rotation.y);
        const sinY = Math.sin(rotation.y);

        const rotX = rawX * cosY - rawZ * sinY;
        const rotZ = rawX * sinY + rawZ * cosY;
        const rotY = rawY * cosX - rotZ * sinX;
        const finalZ = rawY * sinX + rotZ * cosX + 500;

        const perspective = 500 / Math.max(100, finalZ);
        const screenX = centerX + rotX * perspective;
        const screenY = centerY + rotY * perspective;
        
        // Base planet size + hover magnification (+35%)
        let baseSize = (isCritical ? 16 : (isHighDensity ? 8 : 12)) * perspective;
        if (isHovered) baseSize *= 1.35;
        const planetSize = Math.max(isCritical ? 10 : 5, baseSize);

        const color = isCritical ? '#EF4444' : (isWarning ? '#F59E0B' : '#10B981');

        projected.push({
          cluster: c,
          screenX,
          screenY,
          planetSize,
          finalZ
        });

        // 3a. Draw Connecting Laser Beam to Core
        ctx.strokeStyle = hasActiveSearch 
          ? `rgba(56, 189, 248, ${0.7 * perspective})` 
          : (isCritical ? `rgba(239, 68, 68, ${0.7 * perspective})` : `rgba(16, 185, 129, ${0.18 * perspective})`);
        ctx.lineWidth = (hasActiveSearch ? 2 : (isCritical ? 1.8 : 0.8)) * perspective;
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(screenX, screenY);
        ctx.stroke();

        // 3b. Draw 3D Planet Glow Sphere / Star Beacon
        const glowRadius = planetSize * (isHovered ? 3.0 : (isCritical ? 2.4 : 1.8));
        const planetGrad = ctx.createRadialGradient(screenX, screenY, 0, screenX, screenY, glowRadius);
        planetGrad.addColorStop(0, '#FFFFFF');
        planetGrad.addColorStop(0.35, color);
        planetGrad.addColorStop(1, 'rgba(0,0,0,0)');

        ctx.fillStyle = planetGrad;
        ctx.beginPath();
        ctx.arc(screenX, screenY, glowRadius, 0, Math.PI * 2);
        ctx.fill();

        // Pulsing alert ring for critical or hovered nodes
        if (isCritical || isHovered) {
          ctx.strokeStyle = isHovered ? '#C084FC' : `rgba(239, 68, 68, ${0.8 * perspective})`;
          ctx.lineWidth = (isHovered ? 2.5 : 1.5) * perspective;
          ctx.beginPath();
          ctx.arc(screenX, screenY, planetSize * (isHovered ? 3.2 : 2.8), 0, Math.PI * 2);
          ctx.stroke();
        }

        // 3c. Auto-LOD Label Rendering (Render full badge if critical, warned, searched, or hovered)
        const showLabel = !isHighDensity || isCritical || isWarning || hasActiveSearch || isHovered;
        if (showLabel) {
          ctx.fillStyle = isHovered 
            ? 'rgba(139, 92, 246, 0.75)'
            : (isCritical 
                ? 'rgba(239, 68, 68, 0.4)' 
                : (hasActiveSearch ? 'rgba(14, 165, 233, 0.4)' : 'rgba(15, 23, 42, 0.88)'));
          ctx.strokeStyle = isHovered ? '#C084FC' : (isCritical ? '#EF4444' : (hasActiveSearch ? '#38BDF8' : 'rgba(255, 255, 255, 0.2)'));
          ctx.lineWidth = isHovered ? 1.5 : 1;
          
          const labelText = isCritical && c.problematic_pods_count > 0 
            ? `${c.name} (${c.problematic_pods_count} crash)` 
            : `${c.name}`;
          ctx.font = `bold ${Math.round((isHovered ? 12 : 11) * perspective)}px Outfit, sans-serif`;
          const textWidth = ctx.measureText(labelText).width;
          
          const pillX = screenX - textWidth / 2 - 7;
          const pillY = screenY + planetSize + 5;
          ctx.beginPath();
          ctx.roundRect(pillX, pillY, textWidth + 14, 18 * perspective, 5);
          ctx.fill();
          ctx.stroke();

          ctx.fillStyle = '#FFFFFF';
          ctx.fillText(labelText, pillX + 7, pillY + 12 * perspective);
        }
      });

      projectedClustersRef.current = projected;
      animationFrameId = requestAnimationFrame(render);
    };

    render();
    return () => cancelAnimationFrame(animationFrameId);
  }, [displayClusters, rotation, hasActiveSearch, hoveredCluster, totalClusters, isHighDensity]);

  return (
    <div 
      style={{ width: '100%', height: '100%', position: 'relative', cursor: isDraggingRef.current ? 'grabbing' : 'grab' }}
      onMouseDown={handleMouseDown}
      onMouseMove={handleMouseMove}
      onMouseUp={handleMouseUp}
      onMouseEnter={() => setIsHoveredOverCanvas(true)}
      onMouseLeave={() => { setIsHoveredOverCanvas(false); setHoveredCluster(null); isDraggingRef.current = false; }}
    >
      <canvas ref={canvasRef} style={{ width: '100%', height: '100%', display: 'block' }} />

      {/* Floating 3D Holographic Telemetry HUD on Hover */}
      {hoveredCluster && (
        <div style={{
          position: 'fixed',
          left: `${mousePos.x}px`,
          top: `${mousePos.y - 14}px`,
          transform: 'translate(-50%, -100%)',
          background: 'rgba(15, 23, 42, 0.96)',
          backdropFilter: 'blur(16px)',
          border: '1px solid rgba(139, 92, 246, 0.55)',
          borderRadius: '12px',
          padding: '12px 16px',
          boxShadow: '0 15px 35px rgba(0, 0, 0, 0.8), 0 0 20px rgba(139, 92, 246, 0.35)',
          zIndex: 9999,
          pointerEvents: 'none',
          minWidth: '230px',
          fontSize: '0.8rem',
          color: '#E2E8F0'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
            <strong style={{ color: '#FFFFFF', fontSize: '0.88rem' }}>{hoveredCluster.name}</strong>
            <span className={`badge ${hoveredCluster.overall_status === 'Healthy' ? 'badge-healthy' : 'badge-critical'}`} style={{ fontSize: '0.68rem', padding: '2px 6px' }}>
              {hoveredCluster.overall_status}
            </span>
          </div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginBottom: '6px' }}>
            {hoveredCluster.provider || 'Kubernetes'} • 3D Telemetry
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px', fontSize: '0.72rem', background: '#070A12', padding: '6px 8px', borderRadius: '6px' }}>
            <div>Nodes: <span style={{ color: '#38BDF8', fontWeight: 700 }}>{hoveredCluster.ready_nodes || 0}/{hoveredCluster.total_nodes || 0}</span></div>
            <div>Pods: <span style={{ color: '#A7F3D0', fontWeight: 700 }}>{hoveredCluster.total_pods || 0}</span></div>
            <div>Failing: <span style={{ color: (hoveredCluster.problematic_pods_count || 0) > 0 ? '#EF4444' : '#10B981', fontWeight: 700 }}>{hoveredCluster.problematic_pods_count || 0}</span></div>
            <div>Action: <span style={{ color: '#C084FC', fontWeight: 700 }}>⚡ Click to Inspect</span></div>
          </div>
        </div>
      )}

      {/* Interactive 3D Fleet Quick-Dock Carousel HUD (Bottom Bar) */}
      {displayClusters.length > 0 && (
        <div style={{
          position: 'absolute',
          bottom: '16px',
          left: '50%',
          transform: 'translateX(-50%)',
          background: 'rgba(15, 23, 42, 0.85)',
          backdropFilter: 'blur(12px)',
          border: '1px solid rgba(139, 92, 246, 0.3)',
          borderRadius: '30px',
          padding: '6px 14px',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          maxWidth: '90%',
          overflowX: 'auto',
          zIndex: 20,
          boxShadow: '0 8px 24px rgba(0,0,0,0.6)'
        }}>
          <div style={{ fontSize: '0.7rem', color: '#94A3B8', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.5px', whiteSpace: 'nowrap', display: 'flex', alignItems: 'center', gap: '4px' }}>
            <Layers size={13} color="#C084FC" />
            <span>Select:</span>
          </div>

          <ClusterCombobox
            clusters={displayClusters}
            selectedCluster={hoveredCluster}
            onSelectCluster={onSelectCluster}
            align="top"
            placeholder="Search 3D galaxy..."
          />

          <div style={{ display: 'flex', gap: '6px', overflowX: 'auto', padding: '2px 0' }}>
            {displayClusters.map((c) => {
              const isCrit = c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2;
              const isWarn = c.overall_status === 'Warning' || (c.problematic_pods_count || 0) > 0;
              const isSelected = hoveredCluster && (hoveredCluster.cluster_id || hoveredCluster.name) === (c.cluster_id || c.name);

              return (
                <button
                  key={`dock-${c.cluster_id || c.name}`}
                  onClick={(e) => handleClusterPillClick(c, e)}
                  onMouseEnter={() => setHoveredCluster(c)}
                  onMouseLeave={() => setHoveredCluster(null)}
                  style={{
                    background: isSelected 
                      ? 'rgba(139, 92, 246, 0.4)' 
                      : (isCrit ? 'rgba(239, 68, 68, 0.18)' : (isWarn ? 'rgba(245, 158, 11, 0.15)' : 'rgba(30, 41, 59, 0.75)')),
                    border: `1px solid ${isSelected ? '#C084FC' : (isCrit ? '#EF4444' : (isWarn ? '#F59E0B' : 'rgba(255,255,255,0.12)'))}`,
                    borderRadius: '20px',
                    padding: '4px 10px',
                    fontSize: '0.72rem',
                    color: '#FFFFFF',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    whiteSpace: 'nowrap',
                    transition: 'all 0.15s ease',
                    boxShadow: isSelected ? '0 0 10px rgba(192, 132, 252, 0.4)' : 'none'
                  }}
                  title={`Click to inspect ${c.name}`}
                >
                  <span style={{
                    width: '6px',
                    height: '6px',
                    borderRadius: '50%',
                    background: isCrit ? '#EF4444' : (isWarn ? '#F59E0B' : '#10B981'),
                    boxShadow: isCrit ? '0 0 6px #EF4444' : 'none'
                  }} />
                  <span style={{ fontWeight: isSelected ? 800 : 600 }}>{c.name}</span>
                  {c.problematic_pods_count > 0 && (
                    <span style={{ fontSize: '0.62rem', background: '#EF4444', padding: '1px 4px', borderRadius: '4px', fontWeight: 800 }}>
                      {c.problematic_pods_count}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
