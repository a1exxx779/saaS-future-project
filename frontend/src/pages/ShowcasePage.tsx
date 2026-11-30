import React from 'react';
import { Orbit, Play, ArrowLeft } from 'lucide-react';
import FleetUniverseOrbit from '../components/FleetUniverseOrbit';
import { soundFx } from '../utils/audioFx';
import type { ClusterOverview } from '../types/api';

export interface ShowcasePageProps {
  filteredClusters: ClusterOverview[];
  searchQuery: string;
  setSelectedCluster: (cluster: ClusterOverview | null) => void;
  onOpenPresentation: () => void;
  onBackToOverview: () => void;
}

export default function ShowcasePage({
  filteredClusters,
  searchQuery,
  setSelectedCluster,
  onOpenPresentation,
  onBackToOverview,
}: ShowcasePageProps) {
  return (
    <div className="zq-stack" style={{ gap: 'var(--space-6)' }}>
      <div className="zq-page-card zq-between">
        <div className="zq-row" style={{ gap: 'var(--space-3)' }}>
          <Orbit size={24} color="var(--accent-cyan)" />
          <div>
            <h2 style={{ margin: 0, fontSize: 'var(--text-xl)', fontWeight: 800, color: 'var(--text-primary)' }}>
              3D Fleet Universe &amp; Topology Showcase
            </h2>
            <p style={{ margin: '4px 0 0 0', fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
              Dedicated interactive Fibonacci orbital topology and 3D starfield view (`/showcase`)
            </p>
          </div>
        </div>

        <div className="zq-row-wrap">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              soundFx.playClick();
              onBackToOverview();
            }}
          >
            <ArrowLeft size={15} />
            <span>Operational Overview</span>
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              soundFx.playClick();
              onOpenPresentation();
            }}
          >
            <Play size={15} />
            <span>Launch Guided Tour</span>
          </button>
        </div>
      </div>

      <FleetUniverseOrbit
        clusters={filteredClusters}
        searchQuery={searchQuery}
        onSelectCluster={setSelectedCluster}
      />
    </div>
  );
}
