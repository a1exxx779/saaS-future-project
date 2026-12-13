import React, { useState } from 'react';
import { BookOpen, Orbit, Shield, Zap, DollarSign, ArrowRight, Play, Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';

export default function SplashScreenModal({ onClose, onOpenDocs, onOpenPresentation }) {
  const [dontShowAgain, setDontShowAgain] = useState(false);

  const handleDismiss = () => {
    soundFx.playClick();
    if (dontShowAgain) {
      localStorage.setItem('zelqora_hide_splash', 'true');
    }
    onClose();
  };

  return (
    <Modal
      onClose={handleDismiss}
      maxWidth="880px"
      ariaLabelledBy="splash-screen-modal-title"
      overlayStyle={{ backdropFilter: 'blur(14px)' }}
      contentStyle={{
        background: 'linear-gradient(135deg, var(--color-ink-950) 0%, var(--color-slate-900) 100%)',
        border: '1px solid rgba(var(--rgb-violet-500), 0.45)',
        boxShadow: '0 0 70px rgba(var(--rgb-violet-500), 0.35)',
        padding: '36px',
        borderRadius: '24px',
        position: 'relative',
        overflow: 'hidden'
      }}
      headerStyle={{ alignItems: 'flex-start', marginBottom: '20px', position: 'relative', zIndex: 1 }}
      headerContent={(
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '46px',
            height: '46px',
            borderRadius: '12px',
            background: 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 20px rgba(var(--rgb-violet-500), 0.6)'
          }}>
            <Activity size={24} color="var(--color-white)" />
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--accent-cyan)', letterSpacing: '0.1em', textTransform: 'uppercase' }}>
              Fleet Intelligence & Autonomous Remediation
            </div>
            <h2 id="splash-screen-modal-title" style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--color-white)', letterSpacing: '0.02em', margin: 0 }}>
              Welcome to ZELQORA
            </h2>
          </div>
        </div>
      )}
    >
        {/* Background Ambient Glow */}
        <div style={{
          position: 'absolute',
          top: '-90px',
          right: '-90px',
          width: '280px',
          height: '280px',
          background: 'radial-gradient(circle, rgba(var(--rgb-violet-500), 0.28) 0%, transparent 70%)',
          pointerEvents: 'none'
        }} />

        {/* Hero Tagline & Slogan */}
        <div style={{
          background: 'rgba(var(--rgb-white), 0.04)',
          borderLeft: '4px solid var(--accent-purple)',
          padding: '16px 20px',
          borderRadius: '0 12px 12px 0',
          marginBottom: '26px'
        }}>
          <h3 style={{ fontSize: '1.15rem', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>
            "From pod crashes to reviewed, automated fixes."
          </h3>
          <p style={{ fontSize: '0.86rem', color: 'var(--text-secondary)', margin: 0, lineHeight: '1.5' }}>
            ZELQORA brings the Kubernetes clusters you connect into one dashboard and 3D topology, with incident detection, policy-gated remediation and an outbound-only agent.
          </p>
        </div>

        {/* 4-Pillar Modern Feature Grid */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '14px', marginBottom: '28px' }}>
          {/* Card 1: 3D Universe */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(var(--rgb-cyan-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <Orbit size={18} color="var(--accent-cyan)" />
            </div>
            <h4 style={{ fontSize: '0.9rem', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>3D Fleet Galaxy</h4>
            <p style={{ fontSize: '0.76rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Orbital view of cluster health and node capacity, with instant search.
            </p>
          </div>

          {/* Card 2: 1-Click Self-Healing */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(var(--rgb-amber-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <Zap size={18} color="var(--color-amber-500)" />
            </div>
            <h4 style={{ fontSize: '0.9rem', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>1-Click Self-Heal</h4>
            <p style={{ fontSize: '0.76rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Instantly resolve CrashLoopBackOff and OOMKilled via rolling restarts and dynamic memory limit scaling.
            </p>
          </div>

          {/* Card 3: Zero-Inbound Security */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(var(--rgb-emerald-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <Shield size={18} color="var(--color-emerald-500)" />
            </div>
            <h4 style={{ fontSize: '0.9rem', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>Zero-Port Egress</h4>
            <p style={{ fontSize: '0.76rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Outbound-only HTTPS polling with zero open inbound firewall ports, VPNs, or cluster secret exposure.
            </p>
          </div>

          {/* Card 4: FinOps & Reports */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'rgba(var(--rgb-violet-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <DollarSign size={18} color="var(--accent-purple)" />
            </div>
            <h4 style={{ fontSize: '0.9rem', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>FinOps & Reports</h4>
            <p style={{ fontSize: '0.76rem', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Idle-cost estimates for unattached storage and idle pods, plus measured incident and remediation reports.
            </p>
          </div>
        </div>

        {/* Action CTA Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderTop: '1px solid var(--border-color)', paddingTop: '22px' }}>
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
              onClick={() => { soundFx.playClick(); onOpenPresentation(); }}
              style={{ fontSize: '0.82rem', padding: '10px 14px', borderColor: 'rgba(var(--rgb-cyan-500), 0.4)', color: 'var(--accent-cyan)', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <Play size={14} />
              <span>Interactive Demo</span>
            </button>

            <button 
              className="btn btn-primary" 
              onClick={handleDismiss}
              style={{ fontSize: '0.82rem', padding: '10px 18px', background: 'linear-gradient(135deg, var(--color-violet-500), var(--color-cyan-500))', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <span>Enter Dashboard</span>
              <ArrowRight size={15} />
            </button>
          </div>
        </div>
    </Modal>
  );
}
