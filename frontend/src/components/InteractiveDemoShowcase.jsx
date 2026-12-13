import React, { useState } from 'react';
import { ArrowRight, ArrowLeft, CheckCircle } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';

export default function InteractiveDemoShowcase({ onClose }) {
  const [activeSlide, setActiveSlide] = useState(0);

  const slides = [
    {
      id: "orbit",
      title: "1. 3D Fleet Universe & Real-Time Topology",
      tagline: "Multi-Cluster Observability in One View",
      description: "See every Kubernetes cluster you connect orbiting in a live 3D WebGL starfield. Beams connect clusters to the core and change color with each cluster's health state.",
      highlightColor: "var(--accent-cyan)",
      highlightRgb: "var(--rgb-cyan-500)",
      badge: "Real-Time 3D Starfield",
      points: [
        "Interactive 3D camera rotation and zoom controls",
        "Live updates over Server-Sent Events (SSE)",
        "Instant cluster health matrix"
      ]
    },
    {
      id: "ai_healing",
      title: "2. AI Copilot & 1-Liner Auto-Healing",
      tagline: "Instant Root-Cause Diagnostics & Rolling Fixes",
      description: "When pod crashes strike (OOMKilled, CrashLoopBackOff, ImagePullBackOff), ZELQORA's AI engine diagnoses root causes in milliseconds and generates copyable 1-liner remediation commands or triggers automated rolling rollouts.",
      highlightColor: "var(--accent-purple)",
      highlightRgb: "var(--rgb-violet-500)",
      badge: "Autonomous Remediation",
      points: [
        "Rolling restarts and memory limit adjustments, with a note on whether users will notice",
        "Dry-run safety previews before applying fixes",
        "Integrated pod log inspection & stack trace analyzer"
      ]
    },
    {
      id: "siren_audio",
      title: "3. Incident Siren Sentinel & Web Audio API",
      tagline: "Procedural Sci-Fi Synthesizer & Visual Emergency Strobes",
      description: "Experience ambient operational awareness with procedural Web Audio API synthesized audio profiles (Witty DevOps, Executive Summary, Standard SRE) and ambient edge red pulsing sirens during critical production outages.",
      highlightColor: "var(--color-red-500)",
      highlightRgb: "var(--rgb-red-500)",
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
      highlightColor: "var(--color-emerald-500)",
      highlightRgb: "var(--rgb-emerald-500)",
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
    <Modal
      onClose={onClose}
      maxWidth="860px"
      ariaLabel="Interactive Feature Demo"
      overlayStyle={{ backdropFilter: 'blur(16px)', zIndex: 4500 }}
      contentStyle={{
        background: 'var(--color-ink-950)',
        border: `1px solid ${current.highlightColor}`,
        boxShadow: `0 0 50px rgba(${current.highlightRgb}, 0.2)`,
        borderRadius: '24px',
        padding: '0',
        overflow: 'hidden',
        transition: 'all 0.3s ease'
      }}
      headerStyle={{
        background: 'var(--color-slate-900)',
        padding: '16px 24px',
        borderBottom: '1px solid var(--border-color)',
        marginBottom: 0
      }}
      headerContent={(
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <span className="badge" style={{ background: `rgba(${current.highlightRgb}, 0.133)`, color: current.highlightColor, border: `1px solid rgba(${current.highlightRgb}, 0.333)`, fontWeight: 700 }}>
            {current.badge}
          </span>
          <span style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            Interactive Feature Demo • Step {activeSlide + 1} of {slides.length}
          </span>
        </div>
      )}
    >

        {/* Slide Body */}
        <div style={{ padding: '32px' }}>
          <div style={{ fontSize: '0.85rem', fontWeight: 700, color: current.highlightColor, textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '6px' }}>
            {current.tagline}
          </div>
          <h2 style={{ fontSize: '1.6rem', fontWeight: 800, color: 'var(--color-white)', marginBottom: '14px' }}>
            {current.title}
          </h2>
          <p style={{ fontSize: '0.95rem', color: 'var(--text-secondary)', lineHeight: '1.6', marginBottom: '24px' }}>
            {current.description}
          </p>

          {/* Interactive Feature Highlights */}
          <div style={{ background: 'rgba(var(--rgb-white), 0.03)', border: '1px solid var(--border-color)', borderRadius: '14px', padding: '20px', marginBottom: '28px' }}>
            <h4 style={{ fontSize: '0.9rem', color: 'var(--color-white)', marginBottom: '12px' }}>Key Capabilities:</h4>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {current.points.map((pt, i) => (
                <div key={i} style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '0.88rem', color: 'var(--color-slate-50)' }}>
                  <CheckCircle size={16} color={current.highlightColor} />
                  <span>{pt}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Progress Indicators */}
          <div style={{ display: 'flex', gap: '8px', marginBottom: '24px' }}>
            {slides.map((s, idx) => (
              <button
                type="button"
                key={s.id}
                aria-label={`Slide ${idx + 1}`}
                aria-current={activeSlide === idx ? 'step' : undefined}
                onClick={() => { soundFx.playClick(); setActiveSlide(idx); }}
                style={{
                  flex: 1,
                  border: 'none',
                  padding: 0,
                  height: '6px',
                  borderRadius: '3px',
                  background: activeSlide === idx ? current.highlightColor : 'rgba(var(--rgb-white), 0.15)',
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
              <button 
                className="btn btn-primary" 
                onClick={nextSlide}
                style={{ background: `linear-gradient(135deg, ${current.highlightColor}, var(--color-blue-500))`, color: 'var(--color-white)', padding: '10px 18px' }}
              >
                <span>{activeSlide === slides.length - 1 ? 'Enter Dashboard' : 'Next Feature'}</span>
                <ArrowRight size={16} />
              </button>
            </div>
          </div>
        </div>
    </Modal>
  );
}
