import AttentionPanel from '../components/AttentionPanel';
import ClusterStates from '../components/ClusterStates';
import FirstSteps from '../components/FirstSteps';
import type { FleetCluster } from '../hooks/useClusters';
import type { UserResponse } from '../types/api';
import { canConnectClusters } from '../utils/roles';

export interface OverviewPageProps {
  user: UserResponse | null;
  clusters: FleetCluster[];
  /** The clusters that match the header's search. */
  filteredClusters: FleetCluster[];
  searchQuery: string;
  /** When the clusters were last loaded; null until then. */
  loadedAt: number | null;
  /** Why they couldn't be loaded just now. */
  loadError: string;
  onRetry: () => void;
  setSelectedCluster: (cluster: FleetCluster) => void;
  onConnectCluster: () => void;
  /** Adds the made-up cluster to try the app with. */
  onAddDemo: () => Promise<void>;
  onOpenDocs: () => void;
}

/** Whether something needs somebody, what it is, and then the state of each cluster. */
export default function OverviewPage({
  user, clusters, filteredClusters, searchQuery, loadedAt, loadError, onRetry, setSelectedCluster, onConnectCluster, onAddDemo, onOpenDocs,
}: OverviewPageProps) {
  if (!user) return <div className="zq-page-card"><p className="zq-section-note">Sign in to see your clusters.</p></div>;

  const known = loadedAt !== null || clusters.length > 0;
  const onlyDemo = clusters.length > 0 && clusters.every((c) => c.is_mock);
  return (
    <div className="zq-stack-lg">
      {loadError && (
        <div className="zq-approvals-error zq-overview-error" role="alert">
          <span>
            Couldn’t load the clusters: {loadError}
            {loadedAt !== null && ` What is shown is from ${new Date(loadedAt).toLocaleTimeString()}.`}
          </span>
          <button type="button" className="btn btn-secondary" onClick={onRetry}>Try again</button>
        </div>
      )}
      {known && clusters.length === 0
        ? <FirstSteps user={user} onConnectCluster={onConnectCluster} onAddDemo={onAddDemo} onOpenDocs={onOpenDocs} />
        : (known || !loadError) && (
          <>
            {onlyDemo && (
              <div className="zq-demo-note zq-demo-bar">
                <span>This is a demo: everything in it is made up.</span>
                {canConnectClusters(user) && <button type="button" className="btn btn-secondary" onClick={onConnectCluster}>Connect a real cluster</button>}
              </div>
            )}
            <AttentionPanel
              clusters={filteredClusters}
              clusterCount={known ? clusters.length : null}
              clustersOld={Boolean(loadError)}
              searchQuery={searchQuery}
              userEmail={user.email}
              onOpenCluster={setSelectedCluster}
            >
              {(rows) => <ClusterStates clusters={filteredClusters} rows={rows} searchQuery={searchQuery} onOpenCluster={setSelectedCluster} />}
            </AttentionPanel>
          </>
        )}
    </div>
  );
}
