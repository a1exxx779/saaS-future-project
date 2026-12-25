import React, { useState } from 'react';
import { Trash2, LayoutGrid, Table, Grid } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import ClusterCard from '../components/ClusterCard';
import FleetHoneycombHeatmap from '../components/FleetHoneycombHeatmap';
import FleetCompactTable from '../components/FleetCompactTable';

export default function ClustersPage({
  filteredClusters,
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
          <h3>Fleet Clusters ({filteredClusters.length})</h3>
          <span>Enterprise Density Engine</span>
        </div>

        <div className="clusters-toolbar-actions">
          {/* Density Mode Switcher (Cards | Table | Honeycomb) */}
          <div className="view-switch" role="group" aria-label="Cluster view">
            {[
              { mode: 'cards', label: 'Cards', icon: LayoutGrid, tip: 'Rich 3D Card Grid View' },
              { mode: 'table', label: 'Table', icon: Table, tip: 'High-Density Spreadsheet View (1,000+ Clusters)' },
              { mode: 'honeycomb', label: 'Honeycomb', icon: Grid, tip: 'Compact Honeycomb Status Matrix' },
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

          {filteredClusters.length > 0 && handleDeleteAllClusters && (
            <button
              type="button"
              className="btn btn-secondary clusters-remove-all-btn"
              onClick={() => {
                soundFx.playClick();
                if (window.confirm(`WARNING: Disconnect and remove ALL ${filteredClusters.length} cluster(s) from your ZELQORA fleet?`)) {
                  handleDeleteAllClusters();
                }
              }}
              title="Bulk Disconnect & Remove All Clusters"
            >
              <Trash2 size={13} />
              <span>Remove All ({filteredClusters.length})</span>
            </button>
          )}

          <button type="button" className="btn btn-primary clusters-connect-btn" onClick={() => { soundFx.playClick(); setShowAddModal(true); }}>
            + Connect Cluster
          </button>
        </div>
      </div>

      {/* VIEW MODE 1: RICH CARD GRID */}
      {viewMode === 'cards' && (
        <div>
          {filteredClusters.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '48px', color: 'var(--text-muted)', background: 'var(--bg-card)', borderRadius: 'var(--radius-lg)' }}>
              No clusters matching "{searchQuery}"
              <button 
                className="btn btn-secondary" 
                onClick={() => setSearchQuery('')} 
                style={{ marginLeft: '14px', fontSize: 'var(--text-2xs)', padding: '4px 10px' }}
              >
                Clear Search
              </button>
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

      {/* VIEW MODE 2: HIGH-DENSITY COMPACT TABLE */}
      {viewMode === 'table' && (
        <FleetCompactTable 
          clusters={filteredClusters}
          onSelectCluster={(c) => { soundFx.playOrbitPing(); setSelectedCluster(c); }}
          handleDeleteCluster={handleDeleteCluster}
        />
      )}

      {/* VIEW MODE 3: INTERACTIVE HONEYCOMB HEATMAP */}
      {viewMode === 'honeycomb' && (
        <FleetHoneycombHeatmap 
          clusters={filteredClusters}
          onSelectCluster={(c) => { soundFx.playOrbitPing(); setSelectedCluster(c); }}
        />
      )}
    </div>
  );
}
