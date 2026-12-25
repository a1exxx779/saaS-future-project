import React, { useState } from 'react';
import { BookOpen, Orbit, Shield, Zap, DollarSign, ArrowRight, Activity } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';

export default function SplashScreenModal({ onClose, onOpenDocs }) {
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
        background: 'var(--bg-card)',
        border: '1px solid rgba(var(--rgb-violet-500), 0.45)',
        padding: '36px',
        borderRadius: 'var(--radius-lg)',
        position: 'relative',
        overflow: 'hidden'
      }}
      headerStyle={{ alignItems: 'flex-start', marginBottom: '20px', position: 'relative', zIndex: 1 }}
      headerContent={(
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '46px',
            height: '46px',
            borderRadius: 'var(--radius-lg)',
            background: 'var(--accent-soft)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
            <Activity size={24} color="var(--color-white)" />
          </div>
          <div>
            <div style={{ fontSize: 'var(--text-xs)', fontWeight: 700, color: 'var(--accent-cyan)', letterSpacing: '0.1em', textTransform: 'uppercase' }}>
              Kubernetes fleet reliability
            </div>
            <h2 id="splash-screen-modal-title" style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-white)', letterSpacing: '0.02em', margin: 0 }}>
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
          <h3 style={{ fontSize: 'var(--text-lg)', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>
            From pod crashes to reviewed, automated fixes
          </h3>
          <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)', margin: 0, lineHeight: '1.5' }}>
            ZELQORA shows the Kubernetes clusters you connect in one place, finds failing pods, explains them, and proposes or applies the fixes you allow.
          </p>
        </div>

        {/* What ZELQORA does */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '14px', marginBottom: '28px' }}>
          {/* The fleet */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: 'var(--radius-sm)', background: 'rgba(var(--rgb-cyan-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <Orbit size={18} color="var(--accent-cyan)" />
            </div>
            <h4 style={{ fontSize: 'var(--text-base)', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>Every cluster in one place</h4>
            <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Health, nodes, pods and usage of each cluster, also as a 3D view.
            </p>
          </div>

          {/* Fixes */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: 'var(--radius-sm)', background: 'rgba(var(--rgb-amber-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <Zap size={18} color="var(--color-amber-500)" />
            </div>
            <h4 style={{ fontSize: 'var(--text-base)', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>Fixes you approve</h4>
            <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              A failing pod gets a diagnosis and, where one is safe, a fix. You choose what runs without asking.
            </p>
          </div>

          {/* Security */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: 'var(--radius-sm)', background: 'rgba(var(--rgb-emerald-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <Shield size={18} color="var(--color-emerald-500)" />
            </div>
            <h4 style={{ fontSize: 'var(--text-base)', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>No open ports</h4>
            <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              The agent calls ZELQORA over HTTPS. Nothing has to reach into your cluster.
            </p>
          </div>

          {/* Reports */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.35)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
            <div style={{ width: '32px', height: '32px', borderRadius: 'var(--radius-sm)', background: 'rgba(var(--rgb-violet-500), 0.15)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: '10px' }}>
              <DollarSign size={18} color="var(--accent-purple)" />
            </div>
            <h4 style={{ fontSize: 'var(--text-base)', color: 'var(--color-white)', fontWeight: 700, marginBottom: '6px' }}>Reports and idle costs</h4>
            <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', lineHeight: '1.4', margin: 0 }}>
              Measured incidents and recovery times, and an estimate of what unused capacity costs.
            </p>
          </div>
        </div>

        {/* Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderTop: '1px solid var(--border-color)', paddingTop: '22px' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)', color: 'var(--text-muted)', cursor: 'pointer' }}>
            <input 
              type="checkbox" 
              checked={dontShowAgain} 
              onChange={(e) => setDontShowAgain(e.target.checked)}
              style={{ width: '16px', height: '16px', cursor: 'pointer' }}
            />
            Don't show this again
          </label>

          <div style={{ display: 'flex', gap: '10px' }}>
            <button 
              className="btn btn-secondary" 
              onClick={() => { soundFx.playClick(); onOpenDocs(); }}
              style={{ fontSize: 'var(--text-xs)', padding: '10px 14px', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <BookOpen size={15} />
              <span>Setup guide</span>
            </button>

            <button 
              className="btn btn-primary" 
              onClick={handleDismiss}
              style={{ fontSize: 'var(--text-xs)', padding: '10px 18px', display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <span>Open the dashboard</span>
              <ArrowRight size={15} />
            </button>
          </div>
        </div>
    </Modal>
  );
}
