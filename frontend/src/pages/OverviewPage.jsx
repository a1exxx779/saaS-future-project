import React from 'react';
import { Orbit, RefreshCw, ArrowRight } from 'lucide-react';
import FleetHoneycombHeatmap from '../components/FleetHoneycombHeatmap';
import RecentIncidentsFeed from '../components/RecentIncidentsFeed';
import HealthMatrix from '../components/HealthMatrix';
import WorldHeatmap from '../components/WorldHeatmap';
import { soundFx } from '../utils/audioFx';

export default function OverviewPage({
  widgetOrder,
  setWidgetOrder,
  draggedWidget,
  setDraggedWidget,
  filteredClusters,
  clusters,
  searchQuery,
  setSelectedCluster,
  setShowIncidentsModal,
  onOpenShowcase,
  triggerToast,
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
    if (triggerToast) triggerToast('Dashboard widget layout reset to default!', 'info');
  };

  return (
    <div className="zq-stack" style={{ gap: 'var(--space-6)' }}>
      <div className="zq-showcase-callout">
        <div className="zq-row" style={{ gap: 'var(--space-3)' }}>
          <Orbit size={22} color="var(--accent-cyan)" />
          <div>
            <div style={{ fontWeight: 700, fontSize: 'var(--text-base)', color: 'var(--text-primary)' }}>
              3D Fleet Universe &amp; Orbital Starfield
            </div>
            <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>
              Interactive 3D topology moved to dedicated <code>/showcase</code> route to keep operational triage lightweight.
            </div>
          </div>
        </div>

        <div className="zq-row-wrap">
          {onOpenShowcase && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                soundFx.playClick();
                onOpenShowcase();
              }}
            >
              <span>Open 3D Showcase</span>
              <ArrowRight size={15} />
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={resetWidgetOrder}
            style={{ fontSize: '0.75rem', padding: '6px 10px', color: 'var(--text-muted)' }}
            title="Reset layout order"
          >
            <RefreshCw size={12} />
            <span>Reset Widgets</span>
          </button>
        </div>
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
                gridTemplateColumns: '2fr 1fr',
                gap: 'var(--space-5)',
                cursor: 'grab',
                transition: 'transform 0.2s ease',
              }}
            >
              <FleetHoneycombHeatmap
                clusters={filteredClusters}
                onSelectCluster={setSelectedCluster}
              />
              <RecentIncidentsFeed
                searchQuery={searchQuery}
                clusters={clusters}
                onOpenIncidentsModal={() => {
                  soundFx.playClick();
                  setShowIncidentsModal(true);
                }}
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
