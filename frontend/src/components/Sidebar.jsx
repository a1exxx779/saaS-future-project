import React from 'react';
import { LayoutGrid, Orbit, Server, AlertOctagon, Layers, Cpu, Bell, Settings, Activity, ShieldCheck, ShieldAlert, GitBranch, FileText, HelpCircle, CheckSquare, Users } from 'lucide-react';
import useSystemStatus from '../hooks/useSystemStatus';

export default function Sidebar({ activeTab, setActiveTab }) {
  const { version, ready, loaded } = useSystemStatus();
  const statusColor = !loaded ? 'var(--text-muted)' : ready ? '#34D399' : '#F87171';
  const statusText = !loaded ? 'Checking backend…' : ready ? 'Backend ready' : 'Backend not ready';
  const StatusIcon = loaded && !ready ? ShieldAlert : ShieldCheck;
  const menuItems = [
    { id: 'overview', label: 'OVERVIEW', icon: LayoutGrid },
    { id: 'showcase', label: '3D SHOWCASE', icon: Orbit },
    { id: 'clusters', label: 'CLUSTERS', icon: Server },
    { id: 'gitops', label: 'GITOPS DRIFT', icon: GitBranch },
    { id: 'reports', label: 'REPORTS', icon: FileText },
    { id: 'incidents', label: 'INCIDENTS', icon: AlertOctagon },
    { id: 'approvals', label: 'APPROVALS', icon: CheckSquare },
    { id: 'pods', label: 'PODS', icon: Layers },
    { id: 'nodes', label: 'NODES', icon: Cpu },
    { id: 'namespaces', label: 'NAMESPACES', icon: Layers },
    { id: 'resources', label: 'RESOURCES', icon: Activity },
    { id: 'alerts', label: 'ALERTS', icon: Bell },
    { id: 'faq', label: 'FAQ & SECURITY', icon: HelpCircle },
    { id: 'audit', label: 'AUDIT LOG', icon: ShieldCheck },
    { id: 'organization', label: 'ORGANIZATION', icon: Users },
    { id: 'settings', label: 'SETTINGS', icon: Settings },
  ];

  return (
    <aside className="app-sidebar">
      <div>
        {/* Brand */}
        <div className="sidebar-brand">
          <div style={{
            width: '36px',
            height: '36px',
            borderRadius: '10px',
            background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 15px rgba(139, 92, 246, 0.5)'
          }}>
            <Activity size={20} color="#FFFFFF" />
          </div>
          <div>
            <h2 style={{ fontSize: '1.2rem', fontWeight: 800, letterSpacing: '0.05em', color: '#FFFFFF' }}>ZELQORA</h2>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="sidebar-menu">
          {menuItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <div 
                key={item.id} 
                role="button"
                tabIndex={0}
                aria-current={isActive ? 'page' : undefined}
                className={`sidebar-item ${isActive ? 'active' : ''}`}
                onClick={() => setActiveTab(item.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    setActiveTab(item.id);
                  }
                }}
              >
                <Icon size={18} color={isActive ? '#8B5CF6' : 'var(--text-muted)'} />
                <span>{item.label}</span>
              </div>
            );
          })}
        </nav>
      </div>

      {/* System Status Footer */}
      <div className="sidebar-footer">
        <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', fontWeight: 700, marginBottom: '6px' }}>
          SYSTEM STATUS
        </div>
        
        {/* Waveform Graphic */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '3px', height: '18px', marginBottom: '8px' }}>
          <div style={{ width: '3px', height: '40%', background: '#10B981', borderRadius: '2px' }} />
          <div style={{ width: '3px', height: '80%', background: '#10B981', borderRadius: '2px' }} />
          <div style={{ width: '3px', height: '100%', background: '#10B981', borderRadius: '2px' }} />
          <div style={{ width: '3px', height: '60%', background: '#10B981', borderRadius: '2px' }} />
          <div style={{ width: '3px', height: '90%', background: '#10B981', borderRadius: '2px' }} />
          <div style={{ width: '3px', height: '50%', background: '#10B981', borderRadius: '2px' }} />
        </div>

        <div role="status" style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.78rem', color: statusColor, fontWeight: 600 }}>
          <StatusIcon size={14} />
          <span>{statusText}</span>
        </div>

        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '10px' }}>
          ZELQORA {version ? `v${version}` : ''}
        </div>
      </div>
    </aside>
  );
}
