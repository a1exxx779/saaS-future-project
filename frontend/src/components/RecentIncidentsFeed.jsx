import React from 'react';
import { AlertOctagon, Server, AlertTriangle } from 'lucide-react';

export default function RecentIncidentsFeed({ onOpenIncidentsModal, searchQuery }) {
  const allIncidents = [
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

  const query = (searchQuery || '').toLowerCase().trim();
  const incidents = query ? allIncidents.filter(inc => 
    inc.cluster.toLowerCase().includes(query) ||
    inc.type.toLowerCase().includes(query) ||
    inc.target.toLowerCase().includes(query) ||
    inc.severity.toLowerCase().includes(query)
  ) : allIncidents;

  return (
    <div className="incidents-feed" style={{ height: '440px' }}>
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
        {incidents.length === 0 ? (
          <div style={{ padding: '24px 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.82rem' }}>
            No incidents match search filter
          </div>
        ) : (
          incidents.map((inc) => (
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
                  <div style={{ fontWeight: 700, fontSize: '0.85rem', color: '#FFFFFF' }}>{inc.type}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{inc.target}</div>
                </div>
              </div>

              <div style={{ textAlign: 'right' }}>
                <div style={{
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  color: inc.severity === 'CRITICAL' ? '#EF4444' : '#F59E0B',
                  marginBottom: '2px'
                }}>
                  {inc.severity}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{inc.time}</div>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
