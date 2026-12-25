import React, { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import FleetHoneycombHeatmap from '../components/FleetHoneycombHeatmap';
import RecentIncidentsFeed from '../components/RecentIncidentsFeed';
import HealthMatrix from '../components/HealthMatrix';
import { soundFx } from '../utils/audioFx';

const WIDGET_ORDER_KEY = 'zelqora_widget_order';
const DEFAULT_WIDGET_ORDER = ['orbit_feed', 'matrix_map'];

// The saved order is kept only if it names known widgets; any widget it is
// missing is appended, so a stale or edited value can never hide a widget.
export function loadWidgetOrder() {
  try {
    const parsed = JSON.parse(localStorage.getItem(WIDGET_ORDER_KEY) || 'null');
    if (!Array.isArray(parsed)) return [...DEFAULT_WIDGET_ORDER];
    const known = parsed.filter((key, i) => DEFAULT_WIDGET_ORDER.includes(key) && parsed.indexOf(key) === i);
    return [...known, ...DEFAULT_WIDGET_ORDER.filter((key) => !known.includes(key))];
  } catch {
    return [...DEFAULT_WIDGET_ORDER];
  }
}

/**
 * @param {{
 *   filteredClusters: Array<any>,
 *   clusters: Array<any>,
 *   searchQuery: string,
 *   setSelectedCluster: (cluster: any) => void,
 *   onOpenIncidents: () => void,
 * }} props
 */
export default function OverviewPage({
  filteredClusters,
  clusters,
  searchQuery,
  setSelectedCluster,
  onOpenIncidents,
}) {
  const [widgetOrder, setWidgetOrder] = useState(loadWidgetOrder);
  const [draggedWidget, setDraggedWidget] = useState(null);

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
    localStorage.setItem(WIDGET_ORDER_KEY, JSON.stringify(newOrder));
  };

  const handleDragEnd = () => {
    soundFx.playClick();
    setDraggedWidget(null);
  };

  const resetWidgetOrder = () => {
    soundFx.playClick();
    setWidgetOrder([...DEFAULT_WIDGET_ORDER]);
    localStorage.setItem(WIDGET_ORDER_KEY, JSON.stringify(DEFAULT_WIDGET_ORDER));
  };

  return (
    <div className="zq-stack" style={{ gap: 'var(--space-6)' }}>
      {/* Only once the panels were dragged into another order. */}
      {widgetOrder.join() !== DEFAULT_WIDGET_ORDER.join() && (
        <button type="button" className="btn btn-secondary zq-layout-reset" onClick={resetWidgetOrder}>
          <RefreshCw size={14} aria-hidden="true" /> Reset the layout
        </button>
      )}

      {widgetOrder.map((widgetKey, idx) => {
        if (widgetKey === 'orbit_feed') {
          return (
            <div
              key="orbit_feed"
              draggable
              onDragStart={(e) => handleDragStart(e, idx)}
              onDragOver={(e) => handleDragOver(e, idx)}
              onDragEnd={handleDragEnd}
              className="overview-feed-grid"
            >
              <FleetHoneycombHeatmap
                clusters={filteredClusters}
                onSelectCluster={setSelectedCluster}
              />
              <RecentIncidentsFeed
                searchQuery={searchQuery}
                clusterCount={clusters.length}
                onOpenIncidents={() => {
                  soundFx.playClick();
                  onOpenIncidents();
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
              style={{ cursor: 'grab', transition: 'transform 0.2s ease' }}
            >
              <HealthMatrix clusterCount={clusters.length} />
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}
