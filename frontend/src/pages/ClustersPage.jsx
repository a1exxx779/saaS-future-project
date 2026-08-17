import React, { useState, useEffect } from 'react';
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
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
      {/* Top Toolbar with Density Switcher */}
      <div style={{
        background: 'var(--bg-card)',
        border: '1px solid var(--border-color)',
        borderRadius: '16px',
        padding: '18px 24px',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '14px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <h3 style={{ fontSize: '1.25rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>
            Fleet Clusters ({filteredClusters.length})
          </h3>
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
            Enterprise Density Engine
          </span>
        </div>

        <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
          {/* Density Mode Switcher (Cards | Table | Honeycomb) */}
          <div style={{
            display: 'flex',
            background: '#090D16',
            border: '1px solid var(--border-color)',
            borderRadius: '8px',
            padding: '3px',
            gap: '2px'
          }}>
            <button
              onClick={() => changeViewMode('cards')}
              style={{
                background: viewMode === 'cards' ? 'linear-gradient(135deg, #3B82F6, #8B5CF6)' : 'transparent',
                color: viewMode === 'cards' ? '#FFFFFF' : 'var(--text-muted)',
                border: 'none',
                borderRadius: '6px',
                padding: '6px 10px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                fontSize: '0.78rem',
                fontWeight: 600
              }}
              title="Rich 3D Card Grid View"
            >
              <LayoutGrid size={14} />
              <span>Cards</span>
            </button>

            <button
              onClick={() => changeViewMode('table')}
              style={{
                background: viewMode === 'table' ? 'linear-gradient(135deg, #3B82F6, #8B5CF6)' : 'transparent',
                color: viewMode === 'table' ? '#FFFFFF' : 'var(--text-muted)',
                border: 'none',
                borderRadius: '6px',
                padding: '6px 10px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                fontSize: '0.78rem',
                fontWeight: 600
              }}
              title="High-Density Spreadsheet View (1,000+ Clusters)"
            >
              <Table size={14} />
              <span>Table</span>
            </button>

            <button
              onClick={() => changeViewMode('honeycomb')}
              style={{
                background: viewMode === 'honeycomb' ? 'linear-gradient(135deg, #3B82F6, #8B5CF6)' : 'transparent',
                color: viewMode === 'honeycomb' ? '#FFFFFF' : 'var(--text-muted)',
                border: 'none',
                borderRadius: '6px',
                padding: '6px 10px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                fontSize: '0.78rem',
                fontWeight: 600
              }}
              title="Compact Honeycomb Status Matrix"
            >
              <Grid size={14} />
              <span>Honeycomb</span>
            </button>
          </div>

          {filteredClusters.length > 0 && handleDeleteAllClusters && (
            <button 
              className="btn btn-secondary" 
              onClick={() => {
                soundFx.playClick();
                if (window.confirm(`⚠️ WARNING: Disconnect and remove ALL ${filteredClusters.length} cluster(s) from your ZELQORA fleet?`)) {
                  handleDeleteAllClusters();
                }
              }}
              style={{ borderColor: 'rgba(239, 68, 68, 0.5)', color: '#FCA5A5', padding: '6px 12px', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '6px' }}
              title="Bulk Disconnect & Remove All Clusters"
            >
              <Trash2 size={13} />
              <span>Remove All ({filteredClusters.length})</span>
            </button>
          )}

          <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowAddModal(true); }} style={{ padding: '6px 14px', fontSize: '0.85rem' }}>
            + Connect Cluster
          </button>
        </div>
      </div>

      {/* VIEW MODE 1: RICH CARD GRID */}
      {viewMode === 'cards' && (
        <div>
          {filteredClusters.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '48px', color: 'var(--text-muted)', background: 'var(--bg-card)', borderRadius: '16px' }}>
              No clusters matching "{searchQuery}"
              <button 
                className="btn btn-secondary" 
                onClick={() => setSearchQuery('')} 
                style={{ marginLeft: '14px', fontSize: '0.75rem', padding: '4px 10px' }}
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
          searchQuery={searchQuery}
          setSearchQuery={setSearchQuery}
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
