import React, { useState } from 'react';
import { Sparkles, Check, ShieldCheck, Zap, Server, Award, X } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function UpgradeModal({ onClose, onUpgradeSuccess }) {
  const [selectedPlan, setSelectedPlan] = useState('enterprise');
  const [isActivating, setIsActivating] = useState(false);

  const handleActivateTrial = () => {
    soundFx.playHealSweep();
    setIsActivating(true);
    setTimeout(() => {
      setIsActivating(false);
      if (onUpgradeSuccess) onUpgradeSuccess(selectedPlan);
      onClose();
    }, 1200);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '820px', padding: '32px', background: 'linear-gradient(135deg, #0F172A, #0B0F1D)', border: '1px solid rgba(139, 92, 246, 0.4)' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div style={{
              width: '40px',
              height: '40px',
              borderRadius: '12px',
              background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 20px rgba(139, 92, 246, 0.5)'
            }}>
              <Sparkles size={22} color="#FFFFFF" />
            </div>
            <div>
              <h2 style={{ fontSize: '1.4rem', fontWeight: 800, color: '#FFFFFF', fontFamily: 'var(--font-heading)' }}>
                Upgrade to ZELQORA Enterprise Fleet
              </h2>
              <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                Unlock AI 1-Liner Fixes, 99.98% SLA Certificates & Unlimited Cluster Monitoring
              </p>
            </div>
          </div>
          <button className="close-btn" onClick={onClose}><X size={20} /></button>
        </div>

        {/* Pricing Cards Grid */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '20px', margin: '24px 0' }}>
          {/* Plan 1: Starter */}
          <div 
            onClick={() => { soundFx.playClick(); setSelectedPlan('starter'); }}
            style={{
              background: selectedPlan === 'starter' ? 'rgba(59, 130, 246, 0.12)' : 'rgba(15, 23, 42, 0.6)',
              border: `2px solid ${selectedPlan === 'starter' ? 'var(--accent-blue)' : 'var(--border-color)'}`,
              borderRadius: '16px',
              padding: '24px',
              cursor: 'pointer',
              transition: 'all 0.2s ease'
            }}
          >
            <div style={{ fontSize: '0.8rem', color: 'var(--accent-cyan)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>Pro Team</div>
            <div style={{ fontSize: '2.2rem', fontWeight: 800, color: '#FFFFFF', margin: '8px 0', fontFamily: 'var(--font-heading)' }}>
              $49 <em style={{ fontSize: '0.9rem', fontStyle: 'normal', color: 'var(--text-muted)' }}>/ month</em>
            </div>
            <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '16px' }}>For growing dev teams managing up to 5 clusters</p>
            <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#10B981" /> 5 Monitored Clusters</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#10B981" /> Slack & Discord Alerts</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#10B981" /> AI Copilot Diagnoses</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#10B981" /> 24h Metrics Retention</li>
            </ul>
          </div>

          {/* Plan 2: Enterprise Fleet (Featured) */}
          <div 
            onClick={() => { soundFx.playClick(); setSelectedPlan('enterprise'); }}
            style={{
              background: selectedPlan === 'enterprise' ? 'rgba(139, 92, 246, 0.18)' : 'rgba(15, 23, 42, 0.6)',
              border: `2px solid ${selectedPlan === 'enterprise' ? 'var(--accent-purple)' : 'var(--border-color)'}`,
              borderRadius: '16px',
              padding: '24px',
              cursor: 'pointer',
              position: 'relative',
              boxShadow: selectedPlan === 'enterprise' ? '0 0 30px rgba(139, 92, 246, 0.3)' : 'none',
              transition: 'all 0.2s ease'
            }}
          >
            <div style={{ position: 'absolute', top: '-12px', right: '20px', background: 'linear-gradient(135deg, #8B5CF6, #3B82F6)', color: '#FFFFFF', padding: '3px 12px', borderRadius: '12px', fontSize: '0.72rem', fontWeight: 800 }}>MOST POPULAR</div>
            <div style={{ fontSize: '0.8rem', color: 'var(--accent-purple)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em' }}>Enterprise Fleet</div>
            <div style={{ fontSize: '2.2rem', fontWeight: 800, color: '#FFFFFF', margin: '8px 0', fontFamily: 'var(--font-heading)' }}>
              $299 <em style={{ fontSize: '0.9rem', fontStyle: 'normal', color: 'var(--text-muted)' }}>/ month</em>
            </div>
            <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '16px' }}>Unlimited clusters, AquaSec audit & SLA certificates</p>
            <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#8B5CF6" /> Unlimited K8s Clusters</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#8B5CF6" /> 1-Click Self-Healing Remediations</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#8B5CF6" /> AquaSec-Style Container Security Audit</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#8B5CF6" /> 99.98% Uptime SLA Certificate</li>
              <li style={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Check size={16} color="#8B5CF6" /> 24/7 Dedicated SRE Support</li>
            </ul>
          </div>
        </div>

        {/* Call-to-Action Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', paddingTop: '16px', borderTop: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '6px' }}>
            <ShieldCheck size={16} color="#10B981" />
            14-day free trial  •  No credit card required
          </div>

          <div style={{ display: 'flex', gap: '12px' }}>
            <button className="btn btn-secondary" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary" onClick={handleActivateTrial} disabled={isActivating} style={{ padding: '10px 24px', background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)' }}>
              <Zap size={16} />
              <span>{isActivating ? 'Activating Enterprise...' : 'Start 14-Day Free Trial'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
