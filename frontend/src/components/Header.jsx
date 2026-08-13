import React from 'react';
import { ChevronLeft, Search, Shield, DollarSign, Award, User, LogOut } from 'lucide-react';

export default function Header({ 
  user, 
  onRefresh, 
  onBackToOverview,
  onOpenAddModal, 
  onOpenIncidentsModal, 
  onOpenCostRadarModal,
  onOpenScorecardModal,
  onOpenSecurityModal,
  onOpenAuthModal, 
  onLogout,
  searchQuery,
  onSearchChange,
  searchInputRef
}) {
  return (
    <header className="app-header">
      <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
        <button 
          className="btn btn-secondary" 
          onClick={onBackToOverview} 
          style={{ padding: '6px 10px', borderRadius: '8px', cursor: 'pointer' }}
          title="Return to Fleet Overview"
        >
          <ChevronLeft size={18} />
        </button>
        <h2 
          onClick={onBackToOverview} 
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
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
        <button className="btn btn-secondary" onClick={onOpenSecurityModal} style={{ borderColor: 'rgba(59, 130, 246, 0.4)', color: '#60A5FA', fontSize: '0.8rem', padding: '6px 12px' }}>
          <Shield size={14} />
          <span>Security Audit</span>
        </button>

        <button className="btn btn-secondary" onClick={onOpenCostRadarModal} style={{ borderColor: 'rgba(245, 158, 11, 0.4)', color: '#F59E0B', fontSize: '0.8rem', padding: '6px 12px' }}>
          <DollarSign size={14} />
          <span>Cost Radar</span>
        </button>

        <button className="btn btn-secondary" onClick={onOpenScorecardModal} style={{ borderColor: 'rgba(16, 185, 129, 0.4)', color: '#10B981', fontSize: '0.8rem', padding: '6px 12px' }}>
          <Award size={14} />
          <span>SLA Scorecard</span>
        </button>

        {/* User Profile Pill */}
        {user ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', background: 'rgba(255,255,255,0.06)', padding: '4px 12px', borderRadius: '20px', border: '1px solid var(--border-color)' }}>
            <User size={14} color="var(--accent-cyan)" />
            <span style={{ fontSize: '0.82rem', fontWeight: 600 }}>{user.full_name || 'Alex DevOps'}</span>
            <button 
              onClick={onLogout}
              style={{ background: 'transparent', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', marginLeft: '4px', border: 'none', cursor: 'pointer' }}
              title="Sign Out"
            >
              <LogOut size={14} />
            </button>
          </div>
        ) : (
          <button className="btn btn-secondary" onClick={onOpenAuthModal} style={{ borderColor: 'var(--accent-blue)', color: 'var(--accent-blue)', fontSize: '0.8rem', padding: '6px 12px' }}>
            <User size={14} />
            <span>Sign In</span>
          </button>
        )}
      </div>
    </header>
  );
}
