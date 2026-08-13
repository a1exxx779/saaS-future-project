import React, { useRef, useEffect, useState } from 'react';
import { SearchX } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function FleetUniverse3D({ clusters, searchQuery, onSelectCluster }) {
  const canvasRef = useRef(null);
  const [rotation, setRotation] = useState({ x: 0.2, y: 0 });
  const isDraggingRef = useRef(false);
  const lastMousePosRef = useRef({ x: 0, y: 0 });

  const hasActiveSearch = Boolean(searchQuery && searchQuery.trim().length > 0);
  const displayClusters = hasActiveSearch ? clusters : (clusters && clusters.length > 0 ? clusters : [
    { cluster_id: "cluster-01", name: "prod-us-west", overall_status: "Healthy", provider: "Azure AKS" },
    { cluster_id: "cluster-02", name: "prod-eu-central", overall_status: "Warning", provider: "AWS EKS" },
    { cluster_id: "cluster-03", name: "client-y-prod", overall_status: "Critical", provider: "Red Hat OpenShift" },
    { cluster_id: "cluster-04", name: "client-p-south", overall_status: "Healthy", provider: "Google GKE" },
    { cluster_id: "cluster-05", name: "staging-us", overall_status: "Healthy", provider: "Azure AKS" }
  ]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let animationFrameId;
    let angleOffset = 0;

    // Generate 120 background 3D stars
    const stars = Array.from({ length: 120 }, () => ({
      x: (Math.random() - 0.5) * 1000,
      y: (Math.random() - 0.5) * 1000,
      z: Math.random() * 800 + 100,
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
      ctx.fillStyle = '#FFFFFF';
      stars.forEach((star) => {
        const perspective = 400 / (star.z + 1);
        const sx = centerX + star.x * perspective;
        const sy = centerY + star.y * perspective;
        if (sx >= 0 && sx <= width && sy >= 0 && sy <= height) {
          const alpha = Math.min(1, Math.max(0.1, 1 - star.z / 900));
          ctx.fillStyle = `rgba(192, 132, 252, ${alpha * 0.7})`;
          ctx.beginPath();
          ctx.arc(sx, sy, star.size * perspective * 1.5, 0, Math.PI * 2);
          ctx.fill();
        }
      });

      // 2. Draw 3D Central Star (ZELQORA Core)
      const coreGrad = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, 55);
      coreGrad.addColorStop(0, '#FFFFFF');
      coreGrad.addColorStop(0.3, '#C084FC');
      coreGrad.addColorStop(0.6, '#8B5CF6');
      coreGrad.addColorStop(1, 'rgba(59, 130, 246, 0)');

      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(centerX, centerY, 55, 0, Math.PI * 2);
      ctx.fill();

      // 3. Draw 3D Orbiting Planet Clusters
      angleOffset += 0.004;
      const radiusBase = Math.min(width, height) * 0.38;

      displayClusters.forEach((c, idx) => {
        const total = displayClusters.length;
        const angle = (idx / total) * Math.PI * 2 + angleOffset;
        const rawX = Math.cos(angle) * (radiusBase + (idx % 2 === 0 ? 30 : -20));
        const rawZ = Math.sin(angle) * (radiusBase * 0.45);
        const rawY = Math.sin(angle * 2) * 25;

        // Apply 3D Camera Rotation Matrix
        const cosX = Math.cos(rotation.x);
        const sinX = Math.sin(rotation.x);
        const cosY = Math.cos(rotation.y);
        const sinY = Math.sin(rotation.y);

        const rotX = rawX * cosY - rawZ * sinY;
        const rotZ = rawX * sinY + rawZ * cosY;
        const rotY = rawY * cosX - rotZ * sinX;
        const finalZ = rawY * sinX + rotZ * cosX + 500;

        const perspective = 500 / finalZ;
        const screenX = centerX + rotX * perspective;
        const screenY = centerY + rotY * perspective;
        const planetSize = Math.max(6, 14 * perspective);

        const color = c.overall_status === 'Healthy' ? '#10B981' : (c.overall_status === 'Warning' ? '#F59E0B' : '#EF4444');

        // Draw connecting energy laser beam
        ctx.strokeStyle = hasActiveSearch ? `rgba(56, 189, 248, ${0.6 * perspective})` : `rgba(${c.overall_status === 'Healthy' ? '16, 185, 129' : '239, 68, 68'}, ${0.25 * perspective})`;
        ctx.lineWidth = (hasActiveSearch ? 2 : 1.2) * perspective;
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(screenX, screenY);
        ctx.stroke();

        // Draw 3D Planet Glow Sphere
        const planetGrad = ctx.createRadialGradient(screenX, screenY, 0, screenX, screenY, planetSize * 1.8);
        planetGrad.addColorStop(0, '#FFFFFF');
        planetGrad.addColorStop(0.4, color);
        planetGrad.addColorStop(1, 'rgba(0,0,0,0)');

        ctx.fillStyle = planetGrad;
        ctx.beginPath();
        ctx.arc(screenX, screenY, planetSize * 1.8, 0, Math.PI * 2);
        ctx.fill();

        // Draw Planet Label Pill
        ctx.fillStyle = hasActiveSearch ? 'rgba(14, 165, 233, 0.4)' : 'rgba(15, 23, 42, 0.85)';
        ctx.strokeStyle = hasActiveSearch ? '#38BDF8' : 'rgba(255, 255, 255, 0.15)';
        ctx.lineWidth = 1;
        const labelText = `${c.name}`;
        ctx.font = `${Math.round(11 * perspective)}px Outfit, sans-serif`;
        const textWidth = ctx.measureText(labelText).width;
        
        const pillX = screenX - textWidth / 2 - 8;
        const pillY = screenY + planetSize + 6;
        ctx.beginPath();
        ctx.roundRect(pillX, pillY, textWidth + 16, 18 * perspective, 6);
        ctx.fill();
        ctx.stroke();

        ctx.fillStyle = '#FFFFFF';
        ctx.fillText(labelText, pillX + 8, pillY + 12 * perspective);
      });

      animationFrameId = requestAnimationFrame(render);
    };

    render();
    return () => cancelAnimationFrame(animationFrameId);
  }, [displayClusters, rotation, hasActiveSearch]);

  const handleMouseDown = (e) => {
    isDraggingRef.current = true;
    lastMousePosRef.current = { x: e.clientX, y: e.clientY };
  };

  const handleMouseMove = (e) => {
    if (!isDraggingRef.current) return;
    const deltaX = e.clientX - lastMousePosRef.current.x;
    const deltaY = e.clientY - lastMousePosRef.current.y;
    lastMousePosRef.current = { x: e.clientX, y: e.clientY };

    setRotation((prev) => ({
      x: Math.max(-0.6, Math.min(0.6, prev.x + deltaY * 0.005)),
      y: prev.y + deltaX * 0.008
    }));
  };

  const handleMouseUp = () => {
    isDraggingRef.current = false;
  };

  if (hasActiveSearch && displayClusters.length === 0) {
    return (
      <div style={{
        width: '100%',
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: '12px',
        background: '#070A12'
      }}>
        <SearchX size={44} color="var(--accent-purple)" />
        <h4 style={{ fontSize: '1.1rem', color: '#FFFFFF' }}>No Clusters Found in 3D Galaxy</h4>
        <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
          No cluster nodes match query "{searchQuery}".
        </p>
      </div>
    );
  }

  return (
    <div 
      style={{ width: '100%', height: '100%', position: 'relative', cursor: 'grab' }}
      onMouseDown={handleMouseDown}
      onMouseMove={handleMouseMove}
      onMouseUp={handleMouseUp}
      onMouseLeave={handleMouseUp}
    >
      <canvas ref={canvasRef} style={{ width: '100%', height: '100%', display: 'block' }} />
      <div style={{ position: 'absolute', bottom: '14px', right: '18px', fontSize: '0.72rem', color: 'var(--text-muted)', background: 'rgba(0,0,0,0.6)', padding: '4px 8px', borderRadius: '6px', pointerEvents: 'none' }}>
        🖱️ Click & Drag to Orbit 3D Universe
      </div>
    </div>
  );
}
