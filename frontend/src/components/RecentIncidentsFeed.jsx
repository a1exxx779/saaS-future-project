import React from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';

/**
 * @param {{
 *   onOpenIncidentsModal?: () => void,
 *   searchQuery?: string,
 *   clusters?: Array<object>,
 * }} props
 */
export default function RecentIncidentsFeed({ onOpenIncidentsModal, searchQuery, clusters = [] }) {
  // Dynamically aggregate all live cluster issues
  const allIncidents = (clusters || []).flatMap(c => (c.issues || []).map((issue, idx) => ({
    id: `inc-${c.cluster_id || c.id}-${idx}`,
    cluster: c.name,
    type: issue.status || 'Warning',
    target: issue.pod_name,
    severity: (issue.status === 'CrashLoopBackOff' || issue.status === 'OOMKilled') ? 'CRITICAL' : 'WARNING',
    time: issue.last_reason || 'Active'
  })));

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
        <h3 style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--color-white)' }}>Recent Live Incidents</h3>
        <button 
          onClick={onOpenIncidentsModal}
          style={{ background: 'transparent', border: 'none', color: 'var(--accent-blue)', fontSize: '0.82rem', fontWeight: 600, cursor: 'pointer' }}
        >
          View all ({incidents.length})
        </button>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', flex: 1, overflowY: 'auto' }}>
        {incidents.length === 0 ? (
          <div style={{ padding: '40px 16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
            <CheckCircle2 size={32} color="var(--color-emerald-500)" style={{ margin: '0 auto 10px', display: 'block' }} />
            <span aria-hidden="true">🟢</span> Zero active cluster incidents. All connected workloads healthy.
          </div>
        ) : (
          incidents.map((inc) => (
            <div key={inc.id} className="incident-card">
              <div className="zq-row-md incident-card-main">
                <div className="incident-card-icon" style={{
                  width: '36px',
                  height: '36px',
                  borderRadius: '8px',
                  background: inc.severity === 'CRITICAL' ? 'rgba(var(--rgb-red-500), 0.15)' : 'rgba(var(--rgb-amber-500), 0.15)',
                  border: `1px solid ${inc.severity === 'CRITICAL' ? 'rgba(var(--rgb-red-500), 0.3)' : 'rgba(var(--rgb-amber-500), 0.3)'}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center'
                }}>
                  <AlertTriangle size={18} color={inc.severity === 'CRITICAL' ? 'var(--color-red-500)' : 'var(--color-amber-500)'} />
                </div>
                <div className="incident-card-text">
                  <div style={{ fontWeight: 700, fontSize: '0.85rem', color: 'var(--color-white)' }}>{inc.type}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{inc.cluster} / {inc.target}</div>
                </div>
              </div>

              <div className="incident-card-status">
                <div style={{
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  color: inc.severity === 'CRITICAL' ? 'var(--color-red-500)' : 'var(--color-amber-500)',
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
