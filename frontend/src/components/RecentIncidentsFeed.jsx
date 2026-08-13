import React from 'react';
import { AlertOctagon, Server, AlertTriangle } from 'lucide-react';

export default function RecentIncidentsFeed({ onOpenIncidentsModal }) {
  const incidents = [
    {
      id: "inc-01",
      cluster: "client-x-prod",
      type: "CrashLoopBackOff",
      target: "payments-api",
      severity: "CRITICAL",
      time: "2m ago"
    },
    {
      id: "inc-02",
      cluster: "client-y-prod",
      type: "OOMKilled (137)",
      target: "reporting-worker",
      severity: "CRITICAL",
      time: "5m ago"
    },
    {
      id: "inc-03",
      cluster: "prod-eu-central",
      type: "Node NotReady",
      target: "ip-10-0-2-15",
      severity: "WARNING",
      time: "12m ago"
    }
  ];

  return (
    <div className="incidents-feed" style={{ height: '420px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <h3 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#FFFFFF' }}>Recent Incidents</h3>
        <button 
          onClick={onOpenIncidentsModal}
          style={{ background: 'transparent', border: 'none', color: 'var(--accent-blue)', fontSize: '0.82rem', fontWeight: 600, cursor: 'pointer' }}
        >
          View all
        </button>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', flex: 1, overflowY: 'auto' }}>
        {incidents.map((inc) => (
          <div key={inc.id} className="incident-card">
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              <div style={{
                width: '36px',
                height: '36px',
                borderRadius: '8px',
                background: inc.severity === 'CRITICAL' ? 'rgba(239, 68, 68, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                border: `1px solid ${inc.severity === 'CRITICAL' ? 'rgba(239, 68, 68, 0.3)' : 'rgba(245, 158, 11, 0.3)'}`,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}>
                <AlertTriangle size={18} color={inc.severity === 'CRITICAL' ? '#EF4444' : '#F59E0B'} />
              </div>
              <div>
                <div style={{ fontSize: '0.85rem', fontWeight: 600, color: '#FFFFFF' }}>{inc.cluster}</div>
                <div style={{ fontSize: '0.78rem', color: inc.severity === 'CRITICAL' ? '#EF4444' : '#F59E0B', fontWeight: 700 }}>
                  {inc.type}
                </div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{inc.target}</div>
              </div>
            </div>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{inc.time}</span>
          </div>
        ))}
      </div>

      <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', textAlign: 'center', paddingTop: '8px', borderTop: '1px solid var(--border-color)' }}>
        + 2 more incidents active
      </div>
    </div>
  );
}
