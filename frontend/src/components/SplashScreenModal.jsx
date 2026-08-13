import React, { useState } from 'react';
import { Sparkles, Terminal, BookOpen, Orbit, Bot, Shield, Zap, X, Check, ArrowRight, Play, Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function SplashScreenModal({ onClose, onOpenTerminal, onOpenDocs, onOpenPresentation }) {
  const [dontShowAgain, setDontShowAgain] = useState(false);

  const handleDismiss = () => {
    soundFx.playClick();
    if (dontShowAgain) {
      localStorage.setItem('zelqora_hide_splash', 'true');
    }
    onClose();
  };

  return (
    <div className="modal-overlay" onClick={handleDismiss} style={{ backdropFilter: 'blur(12px)', zIndex: 4000 }}>
      <div 
        className="modal-content" 
        style={{ 
          maxWidth: '860px', 
          background: 'linear-gradient(135deg, #070A12 0%, #0F172A 100%)', 
          border: '1px solid rgba(139, 92, 246, 0.4)',
          boxShadow: '0 0 60px rgba(139, 92, 246, 0.3)',
          padding: '36px',
          borderRadius: '24px',
          position: 'relative',
          overflow: 'hidden'
        }} 
        onClick={(e) => e.stopPropagation()}
      >
        {/* Background Ambient Glow */}
        <div style={{
          position: 'absolute',
          top: '-80px',
          right: '-80px',
          width: '260px',
          height: '260px',
          background: 'radial-gradient(circle, rgba(139, 92, 246, 0.25) 0%, transparent 70%)',
          pointerEvents: 'none'
        }} />

        {/* Header with Close */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '20px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
            <div style={{
              width: '44px',
              height: '44px',
              borderRadius: '12px',
              background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 20px rgba(139, 92, 246, 0.6)'
            }}>
              <Activity size={24} color="#FFFFFF" />
            </div>
            <div>
              <div style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--accent-cyan)', letterSpacing: '0.1em', textTransform: 'uppercase' }}>
                Fleet Intelligence & Autonomous Remediation
              </div>
              <h2 style={{ fontSize: '1.8rem', fontWeight: 800, color: '#FFFFFF', letterSpacing: '0.02em', margin: 0 }}>
                Welcome to ZELQORA
              </h2>
            </div>
          </div>
          <button className="close-btn" onClick={handleDismiss}><X size={20} /></button>
        </div>

        {/* Hero Tagline & Slogan */}
        <div style={{
          background: 'rgba(255, 255, 255, 0.04)',
          borderLeft: '4px solid var(--accent-purple)',
          padding: '16px 20px',
          borderRadius: '0 12px 12px 0',
          marginBottom: '28px'
        }}>
          <h3 style={{ fontSize: '1.15rem', color: '#FFFFFF', fontWeight: 700, marginBottom: '6px' }}>
            "From Pod Crashes to Autonomous Fleet Harmony in Sub-10ms."
          </h3>
          <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)', margin: 0, lineHeight: '1.5' }}>
            ZELQORA unifies multi-cluster observability across Azure AKS, AWS EKS, Google GKE, and Red Hat OpenShift into a single interactive 3D planetary topology with AI-powered zero-downtime auto-healing.
          </p>
        </div>

        {/* Feature Grid */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '16px', marginBottom: '32px' }}>
          {/* Card 1 */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '18px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(6, 182, 212, 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '12px' }}>
              <Orbit size={18} color="var(--accent-cyan)" />
            </div>
            <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', fontWeight: 700, marginBottom: '6px' }}>3D Fleet Universe</h4>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Live planetary orbital canvas rendering cluster health, node capacity, and energy particle streams in real time.
            </p>
          </div>

          {/* Card 2 */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '18px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(139, 92, 246, 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '12px' }}>
              <Bot size={18} color="var(--accent-purple)" />
            </div>
            <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', fontWeight: 700, marginBottom: '6px' }}>AI 1-Liner Fixes</h4>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Instant diagnosis of OOMKilled, CrashLoopBackOff, and ImagePullBackOff with 1-click zero-downtime kubectl fixes.
            </p>
          </div>

          {/* Card 3 */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '18px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(16, 185, 129, 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '12px' }}>
              <Shield size={18} color="#10B981" />
            </div>
            <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', fontWeight: 700, marginBottom: '6px' }}>Zero-Port Egress</h4>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Deploy into private enterprise VNets and OpenShift clusters without opening dangerous inbound firewall ports.
            </p>
          </div>
        </div>

        {/* Action CTA Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderTop: '1px solid var(--border-color)', paddingTop: '24px' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.82rem', color: 'var(--text-muted)', cursor: 'pointer' }}>
            <input 
              type="checkbox" 
              checked={dontShowAgain} 
              onChange={(e) => setDontShowAgain(e.target.checked)}
              style={{ width: '16px', height: '16px', cursor: 'pointer' }}
            />
            Don't show this welcome tour on startup
          </label>

          <div style={{ display: 'flex', gap: '10px' }}>
            <button 
              className="btn btn-secondary" 
              onClick={() => { soundFx.playClick(); onOpenDocs(); }}
              style={{ fontSize: '0.82rem', padding: '10px 14px', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <BookOpen size={15} />
              <span>Setup Guide</span>
            </button>

            <button 
              className="btn btn-secondary" 
              onClick={() => { soundFx.playClick(); onOpenTerminal(); }}
              style={{ fontSize: '0.82rem', padding: '10px 14px', borderColor: 'rgba(16, 185, 129, 0.4)', color: '#34D399', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <Terminal size={15} />
              <span>Web Terminal</span>
            </button>

            <button 
              className="btn btn-secondary" 
              onClick={() => { soundFx.playClick(); onOpenPresentation(); }}
              style={{ fontSize: '0.82rem', padding: '10px 14px', borderColor: 'rgba(6, 182, 212, 0.4)', color: 'var(--accent-cyan)', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <Play size={14} />
              <span>Interactive Demo</span>
            </button>

            <button 
              className="btn btn-primary" 
              onClick={handleDismiss}
              style={{ fontSize: '0.82rem', padding: '10px 16px', background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)' }}
            >
              <span>Enter Dashboard</span>
              <ArrowRight size={15} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
