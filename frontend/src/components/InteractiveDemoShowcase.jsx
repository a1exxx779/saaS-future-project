import React, { useState } from 'react';
import { Play, Sparkles, Orbit, Bot, Shield, Terminal, Volume2, ArrowRight, ArrowLeft, CheckCircle, X } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function InteractiveDemoShowcase({ onClose, onOpenUpgrade, onOpenTerminal }) {
  const [activeSlide, setActiveSlide] = useState(0);

  const slides = [
    {
      id: "orbit",
      title: "1. 3D Fleet Universe & Real-Time Topology",
      tagline: "Sub-10ms Multi-Cluster Planetary Observability",
      description: "Visualize dozens of Kubernetes clusters across Azure AKS, AWS EKS, and Red Hat OpenShift orbiting in a live 3D WebGL starfield. Energy particle beams connect clusters to the core, reflecting real-time network throughput and health states.",
      highlightColor: "var(--accent-cyan)",
      badge: "Real-Time 3D Starfield",
      points: [
        "Interactive 3D camera rotation and zoom controls",
        "Sub-10ms Server-Sent Events (SSE) live updates",
        "Instant cluster health matrix and global heatmap"
      ]
    },
    {
      id: "ai_healing",
      title: "2. AI Copilot & 1-Liner Auto-Healing",
      tagline: "Instant Root-Cause Diagnostics & Zero-Downtime Fixes",
      description: "When pod crashes strike (OOMKilled, CrashLoopBackOff, ImagePullBackOff), ZELQORA's AI engine diagnoses root causes in milliseconds and generates copyable 1-liner remediation commands or triggers automated rolling rollouts.",
      highlightColor: "var(--accent-purple)",
      badge: "Autonomous Remediation",
      points: [
        "Zero-downtime rolling restarts and memory limit adjustments",
        "Dry-run safety previews before applying fixes",
        "Integrated pod log inspection & stack trace analyzer"
      ]
    },
    {
      id: "siren_audio",
      title: "3. Incident Siren Sentinel & Web Audio API",
      tagline: "Procedural Sci-Fi Synthesizer & Visual Emergency Strobes",
      description: "Experience ambient operational awareness with procedural Web Audio API synthesized audio profiles (Witty DevOps, Executive Summary, Standard SRE) and ambient edge red pulsing sirens during critical production outages.",
      highlightColor: "#EF4444",
      badge: "Ambient Siren Sentinel",
      points: [
        "Synthesized in-browser audio without external MP3 files",
        "Distinctive peaceful yet serious persona tone profiles",
        "Screen-edge ambient red pulse siren flash"
      ]
    },
    {
      id: "terminal",
      title: "4. Live In-Browser Kubernetes Web Terminal",
      tagline: "Secure Read-Only Diagnostic CLI at Your Fingertips",
      description: "Directly execute safe diagnostic kubectl commands (`kubectl get pods`, `kubectl top nodes`, `kubectl logs`) in an authentic cyberpunk terminal emulator with command history navigation and syntax highlighting.",
      highlightColor: "#10B981",
      badge: "Sandboxed Web Terminal",
      points: [
        "Read-only ServiceAccount RBAC protection",
        "Command history cycling with Up/Down arrows",
        "Live simulated container stdout/stderr log stream"
      ]
    }
  ];

  const current = slides[activeSlide];

  const nextSlide = () => {
    soundFx.playClick();
    if (activeSlide < slides.length - 1) {
      setActiveSlide(activeSlide + 1);
    } else {
      onClose();
    }
  };

  const prevSlide = () => {
    soundFx.playClick();
    if (activeSlide > 0) {
      setActiveSlide(activeSlide - 1);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose} style={{ backdropFilter: 'blur(16px)', zIndex: 4500 }}>
      <div 
        className="modal-content" 
        style={{ 
          maxWidth: '860px', 
          background: '#070A12', 
          border: `1px solid ${current.highlightColor}`,
          boxShadow: `0 0 50px ${current.highlightColor}33`,
          borderRadius: '24px',
          padding: '0',
          overflow: 'hidden',
          transition: 'all 0.3s ease'
        }} 
        onClick={(e) => e.stopPropagation()}
      >
        {/* Presentation Header Bar */}
        <div style={{
          background: '#0F172A',
          padding: '16px 24px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          borderBottom: '1px solid var(--border-color)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span className="badge" style={{ background: `${current.highlightColor}22`, color: current.highlightColor, border: `1px solid ${current.highlightColor}55`, fontWeight: 700 }}>
              {current.badge}
            </span>
            <span style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
              Interactive Feature Demo • Step {activeSlide + 1} of {slides.length}
            </span>
          </div>
          <button className="close-btn" onClick={onClose}><X size={18} /></button>
        </div>

        {/* Slide Body */}
        <div style={{ padding: '32px' }}>
          <div style={{ fontSize: '0.85rem', fontWeight: 700, color: current.highlightColor, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '6px' }}>
            {current.tagline}
          </div>
          <h2 style={{ fontSize: '1.6rem', fontWeight: 800, color: '#FFFFFF', marginBottom: '14px' }}>
            {current.title}
          </h2>
          <p style={{ fontSize: '0.95rem', color: 'var(--text-secondary)', lineHeight: '1.6', marginBottom: '24px' }}>
            {current.description}
          </p>

          {/* Interactive Feature Highlights */}
          <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '20px', marginBottom: '28px' }}>
            <h4 style={{ fontSize: '0.9rem', color: '#FFFFFF', marginBottom: '12px' }}>Key Capabilities:</h4>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {current.points.map((pt, i) => (
                <div key={i} style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '0.88rem', color: '#F8FAFC' }}>
                  <CheckCircle size={16} color={current.highlightColor} />
                  <span>{pt}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Progress Indicators */}
          <div style={{ display: 'flex', gap: '8px', marginBottom: '24px' }}>
            {slides.map((s, idx) => (
              <div 
                key={s.id}
                onClick={() => { soundFx.playClick(); setActiveSlide(idx); }}
                style={{
                  flex: 1,
                  height: '6px',
                  borderRadius: '3px',
                  background: activeSlide === idx ? current.highlightColor : 'rgba(255,255,255,0.15)',
                  cursor: 'pointer',
                  transition: 'background 0.3s ease'
                }}
              />
            ))}
          </div>

          {/* Footer Controls */}
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderTop: '1px solid var(--border-color)', paddingTop: '20px' }}>
            <button 
              className="btn btn-secondary" 
              onClick={prevSlide}
              disabled={activeSlide === 0}
              style={{ opacity: activeSlide === 0 ? 0.4 : 1, cursor: activeSlide === 0 ? 'not-allowed' : 'pointer' }}
            >
              <ArrowLeft size={16} />
              <span>Previous</span>
            </button>

            <div style={{ display: 'flex', gap: '12px' }}>
              {activeSlide === 3 && onOpenTerminal && (
                <button 
                  className="btn btn-secondary" 
                  onClick={() => { onClose(); onOpenTerminal(); }}
                  style={{ borderColor: 'rgba(16, 185, 129, 0.4)', color: '#34D399' }}
                >
                  <Terminal size={14} />
                  <span>Try Live Terminal</span>
                </button>
              )}

              <button 
                className="btn btn-primary" 
                onClick={nextSlide}
                style={{ background: `linear-gradient(135deg, ${current.highlightColor}, #3B82F6)`, color: '#FFFFFF' }}
              >
                <span>{activeSlide === slides.length - 1 ? 'Finish Presentation' : 'Next Feature'}</span>
                <ArrowRight size={16} />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
