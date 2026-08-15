import React from 'react';
import { Trash2 } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function ClustersPage({
  filteredClusters,
  searchQuery,
  setSearchQuery,
  setSelectedCluster,
  setShowAddModal,
  handleDeleteCluster,
  handleDeleteAllClusters
}) {
  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
        <h3 style={{ fontSize: '1.2rem' }}>Kubernetes Cluster Fleets ({filteredClusters.length})</h3>
        <div style={{ display: 'flex', gap: '10px', alignItems: 'center' }}>
          {filteredClusters.length > 0 && handleDeleteAllClusters && (
            <button 
              className="btn btn-secondary" 
              onClick={() => {
                soundFx.playClick();
                if (window.confirm(`⚠️ WARNING: Disconnect and remove ALL ${filteredClusters.length} cluster(s) from your ZELQORA fleet?`)) {
                  handleDeleteAllClusters();
                }
              }}
              style={{ borderColor: 'rgba(239, 68, 68, 0.5)', color: '#FCA5A5', padding: '6px 14px', fontSize: '0.82rem', display: 'flex', alignItems: 'center', gap: '6px' }}
              title="Bulk Disconnect & Remove All Clusters"
            >
              <Trash2 size={14} />
              <span>Remove All ({filteredClusters.length})</span>
            </button>
          )}
          <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowAddModal(true); }}>
            + Connect Cluster
          </button>
        </div>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>Cluster Name</th>
            <th>Status</th>
            <th>Provider</th>
            <th>Nodes</th>
            <th>Pod Crashes</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {filteredClusters.length === 0 ? (
            <tr>
              <td colSpan={6} style={{ textAlign: 'center', padding: '36px', color: 'var(--text-muted)' }}>
                No clusters matching "{searchQuery}"
                <button 
                  className="btn btn-secondary" 
                  onClick={() => setSearchQuery('')} 
                  style={{ marginLeft: '14px', fontSize: '0.75rem', padding: '4px 10px' }}
                >
                  Clear Search
                </button>
              </td>
            </tr>
          ) : (
            filteredClusters.map((c) => (
              <tr key={c.cluster_id || c.id}>
                <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{c.name}</td>
                <td>
                  <span className={`badge ${c.overall_status === 'Healthy' ? 'badge-healthy' : 'badge-critical'}`}>
                    {c.overall_status}
                  </span>
                </td>
                <td>{c.provider}</td>
                <td>{c.ready_nodes} / {c.total_nodes} Ready</td>
                <td style={{ color: c.problematic_pods_count > 0 ? '#EF4444' : '#10B981', fontWeight: 700 }}>
                  {c.problematic_pods_count}
                </td>
                <td style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <button className="btn btn-primary" onClick={() => { soundFx.playOrbitPing(); setSelectedCluster(c); }} style={{ padding: '4px 12px', fontSize: '0.8rem' }}>
                    Inspect
                  </button>
                  <button 
                    className="btn btn-secondary" 
                    onClick={(e) => {
                      e.stopPropagation();
                      if (window.confirm(`Disconnect and remove cluster '${c.name}' from your fleet?`)) {
                        handleDeleteCluster(c.cluster_id || c.id);
                      }
                    }}
                    style={{ padding: '4px 8px', fontSize: '0.8rem', borderColor: 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}
                    title="Disconnect & Remove Cluster"
                  >
                    <Trash2 size={13} />
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
