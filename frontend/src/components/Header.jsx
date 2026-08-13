import React from 'react';
import { Activity, Plus, RefreshCw, Bell, ShieldAlert, User, LogOut, DollarSign, Award, Shield } from 'lucide-react';

export default function Header({ 
  user, 
  onRefresh, 
  onOpenAddModal, 
  onOpenIncidentsModal, 
  onOpenCostRadarModal,
  onOpenScorecardModal,
  onOpenSecurityModal,
  onOpenAuthModal, 
  onLogout,
  onTestAlert, 
  loading 
}) {
  return (
    <header className="app-header">
      <div className="brand">
        <div className="brand-icon">
          <Activity size={24} color="#FFFFFF" />
        </div>
        <div>
          <h1 className="brand-title">ZELQORA</h1>
          <p className="brand-subtitle">Kubernetes Fleet Intelligence</p>
        </div>
      </div>

      <div className="header-actions">
        <button className="btn btn-secondary" onClick={onOpenSecurityModal} style={{ borderColor: 'rgba(59, 130, 246, 0.4)', color: '#60A5FA' }}>
          <Shield size={16} />
          <span>Security Audit (84/100)</span>
        </button>

        <button className="btn btn-secondary" onClick={onOpenCostRadarModal} style={{ borderColor: 'rgba(245, 158, 11, 0.4)', color: '#F59E0B' }}>
          <DollarSign size={16} />
          <span>Cost Radar ($145/mo)</span>
        </button>

        <button className="btn btn-secondary" onClick={onOpenScorecardModal} style={{ borderColor: 'rgba(16, 185, 129, 0.4)', color: '#10B981' }}>
          <Award size={16} />
          <span>99.98% SLA</span>
        </button>

        <button className="btn btn-secondary" onClick={onOpenIncidentsModal}>
          <ShieldAlert size={16} color="#EF4444" />
          <span>Incident Log</span>
        </button>

        <button className="btn btn-secondary" onClick={onTestAlert}>
          <Bell size={16} />
          <span>Test Alert</span>
        </button>

        <button className="btn btn-secondary" onClick={onRefresh} disabled={loading}>
          <RefreshCw size={16} className={loading ? "spin" : ""} />
          <span>{loading ? "Refreshing..." : "Refresh"}</span>
        </button>

        <button className="btn btn-primary" onClick={onOpenAddModal}>
          <Plus size={16} />
          <span>Add Cluster</span>
        </button>

        {/* User Auth Section */}
        {user ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', background: 'rgba(255,255,255,0.06)', padding: '6px 14px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <User size={16} color="var(--accent-cyan)" />
            <span style={{ fontSize: '0.85rem', fontWeight: 600 }}>{user.full_name || user.email}</span>
            <button 
              onClick={onLogout}
              style={{ background: 'transparent', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', marginLeft: '6px' }}
              title="Sign Out"
            >
              <LogOut size={16} />
            </button>
          </div>
        ) : (
          <button className="btn btn-secondary" onClick={onOpenAuthModal} style={{ borderColor: 'var(--accent-blue)', color: 'var(--accent-blue)' }}>
            <User size={16} />
            <span>Sign In</span>
          </button>
        )}
      </div>
    </header>
  );
}
