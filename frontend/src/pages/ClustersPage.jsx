import React, { useState } from 'react';
import { Trash2, LayoutGrid, Table, Grid } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import ClusterCard from '../components/ClusterCard';
import FleetHoneycombHeatmap from '../components/FleetHoneycombHeatmap';
import FleetCompactTable from '../components/FleetCompactTable';

export default function ClustersPage({
  filteredClusters,
  clusterCount,
  searchQuery,
  setSearchQuery,
  setSelectedCluster,
  setShowAddModal,
  handleDeleteCluster,
  handleDeleteAllClusters
}) {
  const [viewMode, setViewMode] = useState(() => {
    return localStorage.getItem('zelqora_fleet_view_mode') || 'cards';
  });

  const changeViewMode = (mode) => {
    soundFx.playClick();
    setViewMode(mode);
    localStorage.setItem('zelqora_fleet_view_mode', mode);
  };

  return (
    <div className="zq-stack-lg">
      {/* Top Toolbar with Density Switcher (wraps onto two rows on a phone) */}
      <div className="clusters-toolbar">
        <div className="clusters-toolbar-title">
          <h3>Clusters ({filteredClusters.length === clusterCount ? clusterCount : `${filteredClusters.length} of ${clusterCount}`})</h3>
        </div>

        <div className="clusters-toolbar-actions">
          {/* Density Mode Switcher (Cards | Table | Honeycomb) */}
          <div className="view-switch" role="group" aria-label="Cluster view">
            {[
              { mode: 'cards', label: 'Cards', icon: LayoutGrid, tip: 'A card for each cluster' },
              { mode: 'table', label: 'Table', icon: Table, tip: 'A row for each cluster, for large fleets' },
              { mode: 'honeycomb', label: 'Honeycomb', icon: Grid, tip: 'A tile for each cluster, colored by its health' },
            ].map(({ mode, label, icon: Icon, tip }) => (
              <button
                key={mode}
                type="button"
                className={`view-switch-btn ${viewMode === mode ? 'is-active' : ''}`}
                onClick={() => changeViewMode(mode)}
                aria-pressed={viewMode === mode}
                title={tip}
              >
                <Icon size={14} aria-hidden="true" />
                <span>{label}</span>
              </button>
            ))}
          </div>

          {/* Removes every cluster, also the ones a search hides: the button counts them all. */}
          {clusterCount > 0 && handleDeleteAllClusters && (
            <button
              type="button"
              className="btn btn-secondary clusters-remove-all-btn"
              onClick={() => {
                soundFx.playClick();
                if (window.confirm(`Disconnect and remove all ${clusterCount} clusters from ZELQORA?${filteredClusters.length < clusterCount ? '\n\nThis includes the clusters your search hides.' : ''}`)) {
                  handleDeleteAllClusters();
                }
              }}
              title="Disconnect and remove all clusters"
            >
              <Trash2 size={13} />
              <span>Remove All ({clusterCount})</span>
            </button>
          )}

          <button type="button" className="btn btn-primary clusters-connect-btn" onClick={() => { soundFx.playClick(); setShowAddModal(true); }}>
            + Connect Cluster
          </button>
        </div>
      </div>

      {/* Cards */}
      {viewMode === 'cards' && (
        <div>
          {filteredClusters.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '48px', color: 'var(--text-muted)', background: 'var(--bg-card)', borderRadius: 'var(--radius-lg)' }}>
              {clusterCount === 0 ? 'No cluster is connected yet.' : (
                <>
                  No cluster matches “{searchQuery}”.{' '}
                  <button type="button" className="btn btn-secondary zq-btn-copy" onClick={() => setSearchQuery('')}>Clear the search</button>
                </>
              )}
            </div>
          ) : (
            <div className="clusters-grid">
              {filteredClusters.map((cluster) => (
                <ClusterCard 
                  key={cluster.cluster_id || cluster.id} 
                  cluster={cluster} 
                  onSelect={(c) => { soundFx.playOrbitPing(); setSelectedCluster(c); }} 
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Table */}
      {viewMode === 'table' && (
        <FleetCompactTable 
          clusters={filteredClusters}
          onSelectCluster={(c) => { soundFx.playOrbitPing(); setSelectedCluster(c); }}
          handleDeleteCluster={handleDeleteCluster}
        />
      )}

      {/* Honeycomb */}
      {viewMode === 'honeycomb' && (
        <FleetHoneycombHeatmap 
          clusters={filteredClusters}
          onSelectCluster={(c) => { soundFx.playOrbitPing(); setSelectedCluster(c); }}
        />
      )}
    </div>
  );
}
