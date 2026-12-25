import FleetUniverseOrbit from '../components/FleetUniverseOrbit';
import type { ClusterSummary } from '../types/api';

export interface ShowcasePageProps {
  filteredClusters: ClusterSummary[];
  searchQuery: string;
  setSelectedCluster: (cluster: ClusterSummary | null) => void;
}

export default function ShowcasePage({ filteredClusters, searchQuery, setSelectedCluster }: ShowcasePageProps) {
  return <FleetUniverseOrbit clusters={filteredClusters} searchQuery={searchQuery} onSelectCluster={setSelectedCluster} />;
}
