import React from 'react';
import { Bot, DollarSign, ShieldCheck, Award, Zap, ChevronRight, Activity } from 'lucide-react';

export default function LandingHero({ onGetStarted, onExploreDemo }) {
  return (
    <div style={{
      background: 'linear-gradient(180deg, rgba(15, 23, 42, 0.9) 0%, rgba(30, 41, 59, 0.4) 100%)',
      border: '1px solid var(--border-color)',
      borderRadius: '20px',
      padding: '40px 32px',
      marginBottom: '32px',
      boxShadow: '0 20px 50px rgba(0,0,0,0.4)',
      position: 'relative',
      overflow: 'hidden'
    }}>
      {/* Background Ambient Glow */}
      <div style={{
        position: 'absolute',
        top: '-100px',
        right: '-100px',
        width: '350px',
        height: '350px',
        background: 'radial-gradient(circle, rgba(59, 130, 246, 0.2) 0%, rgba(0,0,0,0) 70%)',
        pointerEvents: 'none'
      }} />

      <div style={{ maxWidth: '800px' }}>
        <span className="badge badge-healthy" style={{ marginBottom: '16px', fontSize: '0.85rem', display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
          <Activity size={14} color="#10B981" /> NEXT-GEN KUBERNETES FLEET INTELLIGENCE
        </span>

        <h1 style={{ fontSize: '2.4rem', fontWeight: 800, color: '#F8FAFC', lineHeight: '1.25', marginBottom: '14px', fontFamily: 'var(--font-heading)' }}>
          Stop Drowning in Datadog Data.<br />
          <span style={{ background: 'linear-gradient(90deg, #60A5FA, #A7F3D0)', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent' }}>
            Get Instant K8s Fixes & Cost Radar.
          </span>
        </h1>

        <p style={{ fontSize: '1.05rem', color: 'var(--text-secondary)', lineHeight: '1.6', marginBottom: '28px' }}>
          ZELQORA monitors your AKS, EKS, and private VNet Kubernetes clusters with 3-second traffic light health, AI pod crash diagnoses with copy-paste 1-liner fixes, and built-in cost leak audits.
        </p>

        {/* Feature Cards Grid */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '16px', marginBottom: '32px' }}>
          <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
            <Bot size={22} color="var(--accent-cyan)" style={{ marginBottom: '8px' }} />
            <div style={{ fontWeight: 700, color: '#F8FAFC', fontSize: '0.95rem' }}>AI Root-Cause & 1-Liner Fixes</div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '4px' }}>
              Turn 20-min pod crash debugging into 5-sec kubectl copy-paste commands.
            </div>
          </div>

          <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
            <DollarSign size={22} color="#F59E0B" style={{ marginBottom: '8px' }} />
            <div style={{ fontWeight: 700, color: '#F8FAFC', fontSize: '0.95rem' }}>Idle Cost Leak Radar</div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '4px' }}>
              Automatically spot orphaned PVCs & abandoned staging workloads ($145+/mo savings).
            </div>
          </div>

          <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
            <ShieldCheck size={22} color="#60A5FA" style={{ marginBottom: '8px' }} />
            <div style={{ fontWeight: 700, color: '#F8FAFC', fontSize: '0.95rem' }}>Container Security Audit</div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '4px' }}>
              AquaSec-style root UID 0 & vulnerability scanner rating cluster security (84/100).
            </div>
          </div>

          <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
            <Award size={22} color="#10B981" style={{ marginBottom: '8px' }} />
            <div style={{ fontWeight: 700, color: '#F8FAFC', fontSize: '0.95rem' }}>1-Click Agency Scorecards</div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '4px' }}>
              Shareable 99.98% uptime SLA certificates for agency clients.
            </div>
          </div>
        </div>

        {/* CTA Buttons */}
        <div style={{ display: 'flex', gap: '14px', alignItems: 'center' }}>
          <button className="btn btn-primary" onClick={onGetStarted} style={{ padding: '12px 24px', fontSize: '0.95rem' }}>
            <Zap size={18} />
            <span>Connect Your K8s Fleet</span>
          </button>

          <button className="btn btn-secondary" onClick={onExploreDemo} style={{ padding: '12px 20px', fontSize: '0.95rem' }}>
            <span>Explore Demo Fleet</span>
            <ChevronRight size={18} />
          </button>
        </div>
      </div>
    </div>
  );
}
