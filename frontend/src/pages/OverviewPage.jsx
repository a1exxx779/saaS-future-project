import React, { useState } from 'react';
import { Orbit, RefreshCw, ArrowRight } from 'lucide-react';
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
 *   setShowIncidentsModal: (open?: boolean) => void,
 *   onOpenShowcase?: () => void,
 *   triggerToast?: (message: string, type?: any) => void,
 * }} props
 */
export default function OverviewPage({
  filteredClusters,
  clusters,
  searchQuery,
  setSelectedCluster,
  setShowIncidentsModal,
  onOpenShowcase,
  triggerToast,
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
              className="overview-feed-grid"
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
              style={{ cursor: 'grab', transition: 'transform 0.2s ease' }}
            >
              <HealthMatrix clusters={clusters} />
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}
