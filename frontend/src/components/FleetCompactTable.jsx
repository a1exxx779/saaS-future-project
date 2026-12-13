import React, { useState } from 'react';
import { Trash2, ArrowUpDown } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function FleetCompactTable({
  clusters,
  onSelectCluster,
  handleDeleteCluster,
}) {
  const [sortField, setSortField] = useState('problematic_pods_count');
  const [sortAsc, setSortAsc] = useState(false); // Default: Failing clusters first!
  const [statusFilter, setStatusFilter] = useState('ALL');

  const handleSort = (field) => {
    soundFx.playClick();
    if (sortField === field) {
      setSortAsc(!sortAsc);
    } else {
      setSortField(field);
      setSortAsc(true);
    }
  };

  // Status filtering
  let filtered = clusters.filter(c => {
    if (statusFilter === 'OFFLINE') return c.overall_status === 'Offline';
    if (statusFilter === 'CRITICAL') return (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && c.overall_status !== 'Offline';
    if (statusFilter === 'WARNING') return (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Offline';
    if (statusFilter === 'HEALTHY') return c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && c.overall_status !== 'Offline';
    return true;
  });

  // Sorting
  filtered.sort((a, b) => {
    let valA = a[sortField];
    let valB = b[sortField];

    if (typeof valA === 'string') {
      valA = valA.toLowerCase();
      valB = (valB || '').toLowerCase();
      return sortAsc ? valA.localeCompare(valB) : valB.localeCompare(valA);
    }

    valA = valA || 0;
    valB = valB || 0;
    return sortAsc ? valA - valB : valB - valA;
  });

  const offlineCount = clusters.filter(c => c.overall_status === 'Offline').length;

  return (
    <div style={{
      background: 'var(--bg-card)',
      border: '1px solid var(--border-color)',
      borderRadius: '16px',
      overflow: 'hidden'
    }}>
      {/* Table Triage Toolbar */}
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        padding: '16px 20px',
        borderBottom: '1px solid var(--border-color)',
        background: 'var(--color-ink-900)',
        flexWrap: 'wrap',
        gap: '12px'
      }}>
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          <button
            className={`btn ${statusFilter === 'ALL' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => { soundFx.playClick(); setStatusFilter('ALL'); }}
            style={{ fontSize: '0.75rem', padding: '4px 10px' }}
          >
            All Fleets ({clusters.length})
          </button>
          <button
            className={`btn ${statusFilter === 'CRITICAL' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => { soundFx.playClick(); setStatusFilter('CRITICAL'); }}
            style={{ fontSize: '0.75rem', padding: '4px 10px', borderColor: statusFilter === 'CRITICAL' ? 'var(--color-red-500)' : 'rgba(var(--rgb-red-500), 0.4)', color: 'var(--color-red-300)' }}
          >
            <span aria-hidden="true">🔴</span> Critical Only ({clusters.filter(c => (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && c.overall_status !== 'Offline').length})
          </button>
          <button
            className={`btn ${statusFilter === 'WARNING' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => { soundFx.playClick(); setStatusFilter('WARNING'); }}
            style={{ fontSize: '0.75rem', padding: '4px 10px', borderColor: statusFilter === 'WARNING' ? 'var(--color-amber-500)' : 'rgba(var(--rgb-amber-500), 0.4)', color: 'var(--color-amber-200)' }}
          >
            <span aria-hidden="true">🟡</span> Warnings ({clusters.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Offline').length})
          </button>
          <button
            className={`btn ${statusFilter === 'HEALTHY' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => { soundFx.playClick(); setStatusFilter('HEALTHY'); }}
            style={{ fontSize: '0.75rem', padding: '4px 10px', color: 'var(--color-emerald-200)' }}
          >
            <span aria-hidden="true">🟢</span> Healthy ({clusters.filter(c => c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && c.overall_status !== 'Offline').length})
          </button>
          {offlineCount > 0 && (
            <button
              className={`btn ${statusFilter === 'OFFLINE' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => { soundFx.playClick(); setStatusFilter('OFFLINE'); }}
              style={{ fontSize: '0.75rem', padding: '4px 10px', borderColor: statusFilter === 'OFFLINE' ? 'var(--color-slate-500)' : 'rgba(var(--rgb-slate-500), 0.4)', color: 'var(--color-slate-400)' }}
            >
              <span aria-hidden="true">⚪</span> Offline ({offlineCount})
            </button>
          )}
        </div>

        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          Showing {filtered.length} of {clusters.length} clusters (Sorted by {sortField} {sortAsc ? '▲' : '▼'})
        </div>
      </div>

      {/* High-Density Data Table: scrolls sideways inside its card when the screen is narrower than the table */}
      <div className="table-scroll" role="region" aria-label="Clusters table" tabIndex={0}>
      <table className="data-table" style={{ margin: 0 }}>
        <thead>
          <tr style={{ background: 'var(--color-slate-900)' }}>
            <th onClick={() => handleSort('name')} style={{ cursor: 'pointer' }}>
              <div className="zq-row-xs">
                Cluster Name <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('overall_status')} style={{ cursor: 'pointer' }}>
              <div className="zq-row-xs">
                Status <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('provider')} style={{ cursor: 'pointer' }}>
              <div className="zq-row-xs">
                Provider <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('ready_nodes')} style={{ cursor: 'pointer' }}>
              <div className="zq-row-xs">
                Nodes Ready <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('total_pods')} style={{ cursor: 'pointer' }}>
              <div className="zq-row-xs">
                Total Pods <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('problematic_pods_count')} style={{ cursor: 'pointer' }}>
              <div className="zq-row-xs">
                Failing Pods <ArrowUpDown size={12} />
              </div>
            </th>
            <th>Quick Actions</th>
          </tr>
        </thead>
        <tbody>
          {filtered.length === 0 ? (
            <tr>
              <td colSpan={7} style={{ textAlign: 'center', padding: '36px', color: 'var(--text-muted)' }}>
                No clusters matching the current filter.
              </td>
            </tr>
          ) : (
            filtered.map((c) => {
              const isOffline = c.overall_status === 'Offline';
              const isHealthy = !isOffline && c.overall_status === 'Healthy';
              const isWarning = !isOffline && c.overall_status === 'Warning';
              const dotColor = isOffline ? 'var(--color-slate-500)' : (isHealthy ? 'var(--color-emerald-500)' : (isWarning ? 'var(--color-amber-500)' : 'var(--color-red-500)'));
              const badgeClass = isOffline ? 'badge-offline' : (isHealthy ? 'badge-healthy' : (isWarning ? 'badge-warning' : 'badge-critical'));

              return (
                <tr 
                  key={c.cluster_id || c.id}
                  onClick={() => { soundFx.playOrbitPing(); if (onSelectCluster) onSelectCluster(c); }}
                  style={{ cursor: 'pointer', transition: 'background 0.15s ease' }}
                >
                  <td style={{ fontWeight: 700, color: 'var(--color-slate-50)' }}>
                    <div className="zq-row">
                      <span style={{
                        width: '8px',
                        height: '8px',
                        borderRadius: '50%',
                        background: dotColor,
                        boxShadow: isOffline ? 'none' : `0 0 6px ${dotColor}`
                      }} />
                      <span>{c.name}</span>
                    </div>
                  </td>
                  <td>
                    <span className={`badge ${badgeClass}`}>
                      {c.overall_status}
                    </span>
                  </td>
                  <td style={{ color: 'var(--text-muted)', fontSize: '0.8rem' }}>{c.provider}</td>
                  <td style={{ color: isOffline ? 'var(--text-muted)' : (c.ready_nodes === c.total_nodes ? 'var(--color-emerald-500)' : 'var(--color-amber-500)'), fontWeight: 600 }}>
                    {c.ready_nodes} / {c.total_nodes}
                  </td>
                  <td style={{ color: isOffline ? 'var(--text-muted)' : 'var(--color-slate-200)', fontWeight: 600 }}>{c.total_pods}</td>
                  <td>
                    <span style={{
                      fontWeight: 800,
                      color: isOffline ? 'var(--text-muted)' : (c.problematic_pods_count > 0 ? 'var(--color-red-500)' : 'var(--color-emerald-500)'),
                      background: (!isOffline && c.problematic_pods_count > 0) ? 'rgba(var(--rgb-red-500), 0.12)' : 'transparent',
                      padding: (!isOffline && c.problematic_pods_count > 0) ? '2px 8px' : '0',
                      borderRadius: '4px'
                    }}>
                      {isOffline ? '—' : (c.problematic_pods_count || 0)}
                    </span>
                  </td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <button 
                        className="btn btn-primary"
                        onClick={() => { soundFx.playOrbitPing(); if (onSelectCluster) onSelectCluster(c); }}
                        style={{ padding: '3px 10px', fontSize: '0.75rem' }}
                      >
                        Inspect
                      </button>
                      {handleDeleteCluster && (
                        <button
                          className="btn btn-secondary"
                          onClick={() => {
                            soundFx.playClick();
                            if (window.confirm(`Disconnect and remove cluster '${c.name}'?`)) {
                              handleDeleteCluster(c.cluster_id || c.id);
                            }
                          }}
                          style={{ padding: '3px 6px', fontSize: '0.75rem', borderColor: 'rgba(var(--rgb-red-500), 0.3)', color: 'var(--color-red-300)' }}
                          title="Disconnect Cluster"
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
      </div>
    </div>
  );
}
