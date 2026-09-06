import React, { useState } from 'react';
import { Trash2, ShieldCheck, AlertTriangle, ArrowUpDown, Zap, Search } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function FleetCompactTable({
  clusters,
  onSelectCluster,
  handleDeleteCluster,
  searchQuery,
  setSearchQuery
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
        background: '#090D16',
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
            style={{ fontSize: '0.75rem', padding: '4px 10px', borderColor: statusFilter === 'CRITICAL' ? '#EF4444' : 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}
          >
            🔴 Critical Only ({clusters.filter(c => (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2) && c.overall_status !== 'Offline').length})
          </button>
          <button
            className={`btn ${statusFilter === 'WARNING' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => { soundFx.playClick(); setStatusFilter('WARNING'); }}
            style={{ fontSize: '0.75rem', padding: '4px 10px', borderColor: statusFilter === 'WARNING' ? '#F59E0B' : 'rgba(245, 158, 11, 0.4)', color: '#FDE68A' }}
          >
            🟡 Warnings ({clusters.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Offline').length})
          </button>
          <button
            className={`btn ${statusFilter === 'HEALTHY' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => { soundFx.playClick(); setStatusFilter('HEALTHY'); }}
            style={{ fontSize: '0.75rem', padding: '4px 10px', color: '#A7F3D0' }}
          >
            🟢 Healthy ({clusters.filter(c => c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && c.overall_status !== 'Offline').length})
          </button>
          {offlineCount > 0 && (
            <button
              className={`btn ${statusFilter === 'OFFLINE' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => { soundFx.playClick(); setStatusFilter('OFFLINE'); }}
              style={{ fontSize: '0.75rem', padding: '4px 10px', borderColor: statusFilter === 'OFFLINE' ? '#64748B' : 'rgba(100, 116, 139, 0.4)', color: '#94A3B8' }}
            >
              ⚪ Offline ({offlineCount})
            </button>
          )}
        </div>

        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          Showing {filtered.length} of {clusters.length} clusters (Sorted by {sortField} {sortAsc ? '▲' : '▼'})
        </div>
      </div>

      {/* High-Density Data Table */}
      <table className="data-table" style={{ margin: 0 }}>
        <thead>
          <tr style={{ background: '#0F172A' }}>
            <th onClick={() => handleSort('name')} style={{ cursor: 'pointer' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                Cluster Name <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('overall_status')} style={{ cursor: 'pointer' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                Status <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('provider')} style={{ cursor: 'pointer' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                Provider <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('ready_nodes')} style={{ cursor: 'pointer' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                Nodes Ready <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('total_pods')} style={{ cursor: 'pointer' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                Total Pods <ArrowUpDown size={12} />
              </div>
            </th>
            <th onClick={() => handleSort('problematic_pods_count')} style={{ cursor: 'pointer' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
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
              const dotColor = isOffline ? '#64748B' : (isHealthy ? '#10B981' : (isWarning ? '#F59E0B' : '#EF4444'));
              const badgeClass = isOffline ? 'badge-offline' : (isHealthy ? 'badge-healthy' : (isWarning ? 'badge-warning' : 'badge-critical'));

              return (
                <tr 
                  key={c.cluster_id || c.id}
                  onClick={() => { soundFx.playOrbitPing(); if (onSelectCluster) onSelectCluster(c); }}
                  style={{ cursor: 'pointer', transition: 'background 0.15s ease' }}
                >
                  <td style={{ fontWeight: 700, color: '#F8FAFC' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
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
                  <td style={{ color: isOffline ? '#64748B' : (c.ready_nodes === c.total_nodes ? '#10B981' : '#F59E0B'), fontWeight: 600 }}>
                    {c.ready_nodes} / {c.total_nodes}
                  </td>
                  <td style={{ color: isOffline ? '#64748B' : '#E2E8F0', fontWeight: 600 }}>{c.total_pods}</td>
                  <td>
                    <span style={{
                      fontWeight: 800,
                      color: isOffline ? '#64748B' : (c.problematic_pods_count > 0 ? '#EF4444' : '#10B981'),
                      background: (!isOffline && c.problematic_pods_count > 0) ? 'rgba(239, 68, 68, 0.12)' : 'transparent',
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
                          style={{ padding: '3px 6px', fontSize: '0.75rem', borderColor: 'rgba(239, 68, 68, 0.3)', color: '#FCA5A5' }}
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
  );
}
