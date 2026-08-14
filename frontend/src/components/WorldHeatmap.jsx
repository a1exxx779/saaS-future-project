import React from 'react';
import { ShieldCheck, AlertTriangle } from 'lucide-react';

export default function WorldHeatmap({ clusters = [] }) {
  // Aggregate all live issues
  const allIssues = (clusters || []).flatMap(c => (c.issues || []).map(i => ({
    ...i,
    clusterName: c.name,
    isCritical: i.status === 'CrashLoopBackOff' || i.status === 'OOMKilled'
  })));

  const totalIncidents = allIssues.length;

  return (
    <div className="analytics-card" style={{ position: 'relative', overflow: 'hidden' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
        <h4 style={{ fontSize: '0.95rem', fontWeight: 700, color: '#FFFFFF' }}>Incident Heatmap</h4>
        <span style={{ fontSize: '0.75rem', color: totalIncidents > 0 ? '#EF4444' : '#10B981', fontWeight: 600 }}>
          {totalIncidents === 0 ? '🟢 All Systems Normal' : `🚨 ${totalIncidents} Active Hotspots`}
        </span>
      </div>

      {/* SVG Dark World Map */}
      <div style={{ width: '100%', height: '170px', position: 'relative', background: 'rgba(0,0,0,0.3)', borderRadius: '10px', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <svg viewBox="0 0 800 400" style={{ width: '100%', height: '100%', opacity: 0.6 }}>
          {/* World Continents Outline Paths */}
          <path fill="rgba(255,255,255,0.08)" d="M150,120 Q180,100 220,130 Q250,170 200,220 Q160,250 140,200 Z" />
          <path fill="rgba(255,255,255,0.08)" d="M220,240 Q250,220 280,260 Q270,330 240,350 Q210,320 220,240 Z" />
          <path fill="rgba(255,255,255,0.08)" d="M420,100 Q480,80 520,120 Q500,180 440,160 Q410,130 420,100 Z" />
          <path fill="rgba(255,255,255,0.08)" d="M440,190 Q500,180 520,240 Q480,310 440,280 Q420,230 440,190 Z" />
          <path fill="rgba(255,255,255,0.08)" d="M550,100 Q680,60 750,140 Q720,240 620,220 Q560,180 550,100 Z" />
          <path fill="rgba(255,255,255,0.08)" d="M660,260 Q720,250 740,310 Q700,340 650,310 Z" />

          {/* Dynamic Glowing Incident Hotspots */}
          {totalIncidents > 0 && (
            <>
              <circle cx="210" cy="150" r="14" fill="url(#redGlow)" opacity="0.9" />
              <circle cx="210" cy="150" r="4" fill="#EF4444" />
            </>
          )}

          <defs>
            <radialGradient id="redGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#EF4444" stopOpacity="1" />
              <stop offset="100%" stopColor="#EF4444" stopOpacity="0" />
            </radialGradient>
            <radialGradient id="yellowGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#F59E0B" stopOpacity="1" />
              <stop offset="100%" stopColor="#F59E0B" stopOpacity="0" />
            </radialGradient>
          </defs>
        </svg>

        {totalIncidents === 0 && (
          <div style={{ position: 'absolute', display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-muted)', fontSize: '0.8rem' }}>
            <ShieldCheck size={18} color="#10B981" />
            <span>Fleet health 100% — Zero global incidents</span>
          </div>
        )}

        {/* Legend Scale Bar */}
        <div style={{ position: 'absolute', bottom: '10px', right: '12px', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{ fontSize: '0.68rem', color: 'var(--text-muted)' }}>Low</span>
          <div style={{ width: '60px', height: '6px', borderRadius: '3px', background: 'linear-gradient(90deg, #10B981, #F59E0B, #EF4444)' }} />
          <span style={{ fontSize: '0.68rem', color: 'var(--text-muted)' }}>High</span>
        </div>
      </div>
    </div>
  );
}
