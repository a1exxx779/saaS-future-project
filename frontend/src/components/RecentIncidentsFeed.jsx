import React from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { useFleetList } from '../hooks/useFleetList';
import { FleetListNotice } from './FleetListParts';

/**
 * @param {{
 *   onOpenIncidents?: () => void,
 *   searchQuery?: string,
 *   clusterCount: number,
 * }} props
 */
export default function RecentIncidentsFeed({ onOpenIncidents, searchQuery, clusterCount }) {
  // The first failing pods of the fleet; the Pods page has them all.
  const list = useFleetList('failing-pods', { clusterCount, pageSize: 50, search: searchQuery });
  const incidents = (list.items || []).map((issue, idx) => ({
    id: `inc-${issue.cluster_id}-${idx}`,
    cluster: issue.cluster_name,
    type: issue.status || 'Warning',
    target: issue.pod_name,
    severity: (issue.status === 'CrashLoopBackOff' || issue.status === 'OOMKilled') ? 'CRITICAL' : 'WARNING',
    time: issue.last_reason || 'Active'
  }));

  return (
    <div className="incidents-feed" style={{ height: '440px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: 700, color: 'var(--color-white)' }}>Recent Live Incidents</h3>
        <button 
          onClick={onOpenIncidents}
          style={{ background: 'transparent', border: 'none', color: 'var(--accent-blue)', fontSize: 'var(--text-xs)', fontWeight: 600, cursor: 'pointer' }}
        >
          View all incidents
        </button>
      </div>

      {/* Focusable, so the keyboard can scroll it. */}
      <div
        role="region"
        aria-label="Failing pods"
        tabIndex={0}
        style={{ display: 'flex', flexDirection: 'column', gap: '12px', flex: 1, overflowY: 'auto' }}
      >
        <FleetListNotice list={list} name="failing pods" />
        {!list.items ? null : incidents.length === 0 ? (
          <div style={{ padding: '40px 16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: 'var(--text-sm)' }}>
            <CheckCircle2 size={32} color="var(--color-emerald-500)" style={{ margin: '0 auto 10px', display: 'block' }} />
            {list.search
              ? `No failing pod matches “${list.search}”.`
              : 'Zero active cluster incidents. All connected workloads healthy.'}
          </div>
        ) : (
          incidents.map((inc) => (
            <div key={inc.id} className="incident-card">
              <div className="zq-row-md incident-card-main">
                <div className="incident-card-icon" style={{
                  width: '36px',
                  height: '36px',
                  borderRadius: 'var(--radius-sm)',
                  background: inc.severity === 'CRITICAL' ? 'rgba(var(--rgb-red-500), 0.15)' : 'rgba(var(--rgb-amber-500), 0.15)',
                  border: `1px solid ${inc.severity === 'CRITICAL' ? 'rgba(var(--rgb-red-500), 0.3)' : 'rgba(var(--rgb-amber-500), 0.3)'}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center'
                }}>
                  <AlertTriangle size={18} color={inc.severity === 'CRITICAL' ? 'var(--color-red-500)' : 'var(--color-amber-500)'} />
                </div>
                <div className="incident-card-text">
                  <div style={{ fontWeight: 700, fontSize: 'var(--text-sm)', color: 'var(--color-white)' }}>{inc.type}</div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>{inc.cluster} / {inc.target}</div>
                </div>
              </div>

              <div className="incident-card-status">
                <div style={{
                  fontSize: 'var(--text-2xs)',
                  fontWeight: 700,
                  color: inc.severity === 'CRITICAL' ? 'var(--color-red-500)' : 'var(--color-amber-500)',
                  marginBottom: '2px'
                }}>
                  {inc.severity}
                </div>
                <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>{inc.time}</div>
              </div>
            </div>
          ))
        )}
        {list.items && list.total > incidents.length && (
          <p className="zq-empty-cell">The first {incidents.length} of {list.total} failing pods. The Pods page has them all.</p>
        )}
      </div>
    </div>
  );
}
