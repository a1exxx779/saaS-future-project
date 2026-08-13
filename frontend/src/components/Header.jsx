import React from 'react';
import { Activity, Plus, RefreshCw, Bell, ShieldAlert } from 'lucide-react';

export default function Header({ onRefresh, onOpenAddModal, onOpenIncidentsModal, onTestAlert, loading }) {
  return (
    <header className="app-header">
      <div className="brand">
        <div className="brand-icon">
          <Activity size={24} color="#FFFFFF" />
        </div>
        <div>
          <h1 className="brand-title">K8s Pulse</h1>
          <p className="brand-subtitle">Multi-Cluster Health Check & Pod Crash Sentinel</p>
        </div>
      </div>

      <div className="header-actions">
        <button className="btn btn-secondary" onClick={onOpenIncidentsModal}>
          <ShieldAlert size={16} color="#EF4444" />
          <span>Incident Log</span>
        </button>

        <button className="btn btn-secondary" onClick={onTestAlert}>
          <Bell size={16} />
          <span>Test Slack Alert</span>
        </button>

        <button className="btn btn-secondary" onClick={onRefresh} disabled={loading}>
          <RefreshCw size={16} className={loading ? "spin" : ""} />
          <span>{loading ? "Refreshing..." : "Refresh Status"}</span>
        </button>

        <button className="btn btn-primary" onClick={onOpenAddModal}>
          <Plus size={16} />
          <span>Add Cluster</span>
        </button>
      </div>
    </header>
  );
}
