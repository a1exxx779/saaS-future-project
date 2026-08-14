import React from 'react';
import FleetUniverseOrbit from '../components/FleetUniverseOrbit';
import RecentIncidentsFeed from '../components/RecentIncidentsFeed';
import HealthMatrix from '../components/HealthMatrix';
import WorldHeatmap from '../components/WorldHeatmap';
import { RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function OverviewPage({
  widgetOrder,
  setWidgetOrder,
  draggedWidget,
  setDraggedWidget,
  filteredClusters,
  clusters,
  searchQuery,
  setSearchQuery,
  setSelectedCluster,
  setShowIncidentsModal,
  triggerToast
}) {
  const handleDragStart = (e, index) => {
    setDraggedWidget(index);
    e.dataTransfer.effectAllowed = 'move';
  };

  const handleDragOver = (e, index) => {
    e.preventDefault();
    if (draggedWidget === null || draggedWidget === index) return;
    const newOrder = [...widgetOrder];
    const draggedItem = newOrder.splice(draggedWidget, 1)[0];
    newOrder.splice(index, 0, draggedItem);
    setDraggedWidget(index);
    setWidgetOrder(newOrder);
    localStorage.setItem('zelqora_widget_order', JSON.stringify(newOrder));
  };

  const handleDragEnd = () => {
    soundFx.playClick();
    setDraggedWidget(null);
  };

  const resetWidgetOrder = () => {
    soundFx.playClick();
    const defaultOrder = ['orbit_feed', 'matrix_map'];
    setWidgetOrder(defaultOrder);
    localStorage.setItem('zelqora_widget_order', JSON.stringify(defaultOrder));
    if (triggerToast) triggerToast("Dashboard widget layout reset to default!", "info");
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
        <button 
          className="btn btn-secondary" 
          onClick={resetWidgetOrder}
          style={{ fontSize: '0.75rem', padding: '4px 10px', color: 'var(--text-muted)' }}
          title="Reset layout order"
        >
          <RefreshCw size={12} />
          <span>Reset Widgets</span>
        </button>
      </div>

      {widgetOrder.map((widgetKey, idx) => {
        if (widgetKey === 'orbit_feed') {
          return (
            <div 
              key="orbit_feed"
              draggable
              onDragStart={(e) => handleDragStart(e, idx)}
              onDragOver={(e) => handleDragOver(e, idx)}
              onDragEnd={handleDragEnd}
              style={{
                display: 'grid',
                gridTemplateColumns: '2.5fr 1fr',
                gap: '20px',
                cursor: 'grab',
                transition: 'transform 0.2s ease'
              }}
            >
              <FleetUniverseOrbit 
                clusters={filteredClusters} 
                searchQuery={searchQuery}
                onClearSearch={() => setSearchQuery('')}
                onSelectCluster={(c) => setSelectedCluster(c)} 
              />
              <RecentIncidentsFeed 
                searchQuery={searchQuery}
                clusters={clusters}
                onOpenIncidentsModal={() => { soundFx.playClick(); setShowIncidentsModal(true); }} 
              />
            </div>
          );
        }

        if (widgetKey === 'matrix_map') {
          return (
            <div 
              key="matrix_map"
              draggable
              onDragStart={(e) => handleDragStart(e, idx)}
              onDragOver={(e) => handleDragOver(e, idx)}
              onDragEnd={handleDragEnd}
              className="analytics-grid"
              style={{ cursor: 'grab', transition: 'transform 0.2s ease' }}
            >
              <HealthMatrix clusters={clusters} />
              <WorldHeatmap clusters={clusters} />
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}
