import React, { useState } from 'react';
import { 
  ChevronLeft, Search, Shield, DollarSign, User, LogOut, Volume2, VolumeX, 
  Sparkles, Terminal, BookOpen, HelpCircle, FileText, GitBranch, Server 
} from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function Header({ 
  user, 
  clustersCount = 24,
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
  onOpenGitOpsModal,
  onOpenReportModal,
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
    <header className="app-header-container">
      {/* 1. Left: Navigation & Context Title */}
      <div className="header-left">
        <button 
          className="header-icon-btn" 
          onClick={() => { soundFx.playClick(); onBackToOverview(); }} 
          title="Return to Fleet Overview"
        >
          <ChevronLeft size={18} />
        </button>
        
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <h2 
            onClick={() => { soundFx.playClick(); onBackToOverview(); }} 
            className="header-title"
          >
            Fleet Overview
          </h2>
          <div className="header-badge-live">
            <span className="live-dot" />
            <span>{clustersCount} Clusters Monitored</span>
          </div>
        </div>
      </div>

      {/* 2. Center: Global Search Bar */}
      <div className="header-search-bar">
        <Search size={15} color="var(--text-muted)" />
        <input 
          ref={searchInputRef}
          type="text" 
          className="header-search-input" 
          placeholder="Search clusters, namespaces, pods... (Ctrl+K / ⌘K)" 
          value={searchQuery || ''}
          onChange={(e) => onSearchChange && onSearchChange(e.target.value)}
        />
        <kbd className="header-search-kbd">⌘K</kbd>
      </div>

      {/* 3. Right: Structured Action Button Groups */}
      <div className="header-actions-wrapper">
        {/* Group A: Core Ops Tools Segmented Pill */}
        <div className="header-btn-group ops-group">
          {/* GitOps Drift Button */}
          <button 
            className="header-action-btn gitops-btn" 
            onClick={() => { soundFx.playClick(); onOpenGitOpsModal && onOpenGitOpsModal(); }}
            title="GitOps Drift Sentinel & Continuous Auto-Reconciliation"
          >
            <GitBranch size={14} />
            <span>GitOps</span>
          </button>

          {/* Executive SLA & FinOps Report Button */}
          <button 
            className="header-action-btn report-btn" 
            onClick={() => { soundFx.playClick(); onOpenReportModal && onOpenReportModal(); }}
            title="Executive Fleet SLA & FinOps Health Report"
          >
            <FileText size={14} />
            <span>SLA Report</span>
          </button>

          {/* Live Kubernetes Web Terminal */}
          <button 
            className="header-action-btn terminal-btn" 
            onClick={() => { soundFx.playClick(); onOpenTerminalModal(); }}
            title="Open Interactive Kubernetes Web Terminal"
          >
            <Terminal size={14} />
            <span>Terminal</span>
          </button>

          {/* Security Audit Modal */}
          <button 
            className="header-action-btn security-btn" 
            onClick={() => { soundFx.playClick(); onOpenSecurityModal(); }} 
            title="CIS Benchmark & RBAC Security Audit"
          >
            <Shield size={14} />
            <span>Security</span>
          </button>

          {/* FinOps Cost Radar */}
          <button 
            className="header-action-btn cost-btn" 
            onClick={() => { soundFx.playClick(); onOpenCostRadarModal(); }} 
            title="FinOps Cloud Waste & Cost Radar"
          >
            <DollarSign size={14} />
            <span>Cost</span>
          </button>
        </div>

        {/* Group B: Knowledge & Guide Tools */}
        <div className="header-btn-group guide-group">
          {/* Docs & Setup Guide */}
          <button 
            className="header-action-btn docs-btn" 
            onClick={() => { soundFx.playClick(); onOpenDocsModal(); }}
            title="Live Cluster Setup Manual & Helm Guides"
          >
            <BookOpen size={14} />
            <span>Docs & Setup</span>
          </button>

          {/* Welcome Tour Trigger */}
          <button 
            className="header-icon-btn" 
            onClick={() => { soundFx.playClick(); onOpenSplashTour(); }}
            title="Welcome Interactive Product Tour"
          >
            <HelpCircle size={15} />
          </button>

          {/* Sci-Fi Sound FX Toggle */}
          <button 
            className="header-icon-btn" 
            onClick={toggleAudio}
            style={{ 
              borderColor: soundEnabled ? 'rgba(139, 92, 246, 0.4)' : 'var(--border-color)', 
              color: soundEnabled ? '#C084FC' : 'var(--text-muted)' 
            }}
            title={soundEnabled ? "Mute Sci-Fi Audio FX" : "Enable Sci-Fi Audio FX"}
          >
            {soundEnabled ? <Volume2 size={15} /> : <VolumeX size={15} />}
          </button>
        </div>

        {/* Group C: Enterprise CTA & Profile */}
        <div className="header-btn-group cta-group">
          {/* High-Converting Upgrade Button */}
          <button 
            className="header-upgrade-btn" 
            onClick={() => { soundFx.playClick(); onOpenUpgradeModal(); }}
            title="Upgrade to ZELQORA Enterprise Fleet"
          >
            <Sparkles size={14} />
            <span>Upgrade Enterprise</span>
          </button>

          {/* User Profile Pill / Sign In */}
          {user ? (
            <div className="header-user-pill">
              <User size={14} color="var(--accent-cyan)" />
              <span className="header-user-name">{user.full_name || 'Alex DevOps'}</span>
              <button 
                onClick={() => { soundFx.playClick(); onLogout(); }}
                className="header-logout-btn"
                title="Sign Out"
              >
                <LogOut size={13} />
              </button>
            </div>
          ) : (
            <button 
              className="header-signin-btn" 
              onClick={() => { soundFx.playClick(); onOpenAuthModal(); }}
              title="Sign In to ZELQORA Account"
            >
              <User size={14} />
              <span>Sign In</span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
