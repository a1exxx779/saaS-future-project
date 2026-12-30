import { Link } from 'react-router-dom';
import { ClustersNotice } from '../components/FleetListParts';
import FleetMap from '../components/FleetMap';
import { BoxShape } from '../components/Placeholder';
import type { FleetCluster } from '../hooks/useClusters';
import '../styles/fleet-map.css';

export interface ShowcasePageProps {
  filteredClusters: FleetCluster[];
  /** All of them, with or without a search. */
  clusterCount: number;
  /** The clusters were loaded at least once. */
  loaded: boolean;
  searchQuery: string;
  setSelectedCluster: (cluster: FleetCluster) => void;
}

/** The 3D view: optional, and loaded only when it is opened. */
export default function ShowcasePage({ filteredClusters, clusterCount, loaded, searchQuery, setSelectedCluster }: ShowcasePageProps) {
  if (filteredClusters.length > 0) return <FleetMap clusters={filteredClusters} onSelectCluster={setSelectedCluster} />;
  return (
    <section className="zq-page-card" aria-labelledby="fleet-map-title">
      <h2 id="fleet-map-title" className="zq-page-title">Your clusters</h2>
      {clusterCount > 0 ? <p className="zq-section-note">No cluster matches “{searchQuery.trim()}”.</p>
        : loaded ? <p className="zq-section-note">There is no cluster yet. The <Link to="/">Overview</Link> has the first steps.</p>
          : <ClustersNotice shape={<BoxShape tall />} />}
    </section>
  );
}
