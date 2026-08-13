import React, { useState } from 'react';
import { ChevronLeft, Search, Shield, DollarSign, User, LogOut, Volume2, VolumeX, Sparkles, Terminal, BookOpen, HelpCircle } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function Header({ 
  user, 
  onRefresh, 
  onBackToOverview,
  onOpenAddModal, 
  onOpenIncidentsModal, 
  onOpenCostRadarModal,
  onOpenScorecardModal,
  onOpenSecurityModal,
  onOpenUpgradeModal,
  onOpenTerminalModal,
  onOpenDocsModal,
  onOpenSplashTour,
  onOpenAuthModal, 
  onLogout,
  searchQuery,
  onSearchChange,
  searchInputRef
}) {
  const [soundEnabled, setSoundEnabled] = useState(true);

  const toggleAudio = () => {
    const newState = soundFx.toggleSound();
    setSoundEnabled(newState);
    if (newState) soundFx.playClick();
  };

  return (
    <header className="app-header">
      <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
        <button 
          className="btn btn-secondary" 
          onClick={() => { soundFx.playClick(); onBackToOverview(); }} 
          style={{ padding: '6px 10px', borderRadius: '8px', cursor: 'pointer' }}
          title="Return to Fleet Overview"
        >
          <ChevronLeft size={18} />
        </button>
        <h2 
          onClick={() => { soundFx.playClick(); onBackToOverview(); }} 
          style={{ fontSize: '1.25rem', fontWeight: 800, color: '#FFFFFF', fontFamily: 'var(--font-heading)', cursor: 'pointer' }}
        >
          Fleet Overview
        </h2>
      </div>

      {/* Center Search Input with Keyboard Target */}
      <div className="search-bar">
        <Search size={16} color="var(--text-muted)" />
        <input 
          ref={searchInputRef}
          type="text" 
          className="search-input" 
          placeholder="Search clusters, namespaces, pods... (⌘K / Ctrl+K)" 
          value={searchQuery || ''}
          onChange={(e) => onSearchChange && onSearchChange(e.target.value)}
        />
      </div>

      {/* Right Controls */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
        {/* Sci-Fi Sound FX Toggle */}
        <button 
          className="btn btn-secondary" 
          onClick={toggleAudio}
          style={{ padding: '6px 10px', borderColor: soundEnabled ? 'rgba(139, 92, 246, 0.4)' : 'var(--border-color)', color: soundEnabled ? '#C084FC' : 'var(--text-muted)' }}
          title={soundEnabled ? "Mute Sci-Fi Audio FX" : "Enable Sci-Fi Audio FX"}
        >
          {soundEnabled ? <Volume2 size={16} /> : <VolumeX size={16} />}
        </button>

        {/* Live Kubernetes Web Terminal Button */}
        <button 
          className="btn btn-secondary" 
          onClick={() => { soundFx.playClick(); onOpenTerminalModal(); }}
          style={{ borderColor: 'rgba(16, 185, 129, 0.4)', color: '#34D399', fontSize: '0.8rem', padding: '6px 12px' }}
          title="Open Live Kubernetes Terminal"
        >
          <Terminal size={14} />
          <span>Terminal</span>
        </button>

        {/* Docs & Setup Manual Button */}
        <button 
          className="btn btn-secondary" 
          onClick={() => { soundFx.playClick(); onOpenDocsModal(); }}
          style={{ borderColor: 'rgba(139, 92, 246, 0.4)', color: '#C084FC', fontSize: '0.8rem', padding: '6px 12px' }}
          title="Open Live Cluster Setup Manual & Docs"
        >
          <BookOpen size={14} />
          <span>Docs & Setup</span>
        </button>

        {/* Welcome Tour Button */}
        <button 
          className="btn btn-secondary" 
          onClick={() => { soundFx.playClick(); onOpenSplashTour(); }}
          style={{ padding: '6px 10px', color: 'var(--text-muted)' }}
          title="Welcome Tour & Product Guide"
        >
          <HelpCircle size={16} />
        </button>

        {/* High-Converting Upgrade Button */}
        <button 
          className="btn btn-primary" 
          onClick={() => { soundFx.playClick(); onOpenUpgradeModal(); }}
          style={{ padding: '6px 14px', background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)', fontSize: '0.8rem', boxShadow: '0 0 15px rgba(139, 92, 246, 0.4)' }}
        >
          <Sparkles size={14} />
          <span>Upgrade Enterprise</span>
        </button>

        <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); onOpenSecurityModal(); }} style={{ borderColor: 'rgba(59, 130, 246, 0.4)', color: '#60A5FA', fontSize: '0.8rem', padding: '6px 12px' }}>
          <Shield size={14} />
          <span>Security</span>
        </button>

        <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); onOpenCostRadarModal(); }} style={{ borderColor: 'rgba(245, 158, 11, 0.4)', color: '#F59E0B', fontSize: '0.8rem', padding: '6px 12px' }}>
          <DollarSign size={14} />
          <span>Cost</span>
        </button>

        {/* User Profile Pill */}
        {user ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', background: 'rgba(255,255,255,0.06)', padding: '4px 12px', borderRadius: '20px', border: '1px solid var(--border-color)' }}>
            <User size={14} color="var(--accent-cyan)" />
            <span style={{ fontSize: '0.82rem', fontWeight: 600 }}>{user.full_name || 'Alex DevOps'}</span>
            <button 
              onClick={() => { soundFx.playClick(); onLogout(); }}
              style={{ background: 'transparent', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', marginLeft: '4px', border: 'none', cursor: 'pointer' }}
              title="Sign Out"
            >
              <LogOut size={14} />
            </button>
          </div>
        ) : (
          <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); onOpenAuthModal(); }} style={{ borderColor: 'var(--accent-blue)', color: 'var(--accent-blue)', fontSize: '0.8rem', padding: '6px 12px' }}>
            <User size={14} />
            <span>Sign In</span>
          </button>
        )}
      </div>
    </header>
  );
}
