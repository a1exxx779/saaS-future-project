import { BookOpen, Plus } from 'lucide-react';
import AttentionPanel from '../components/AttentionPanel';
import ClusterStates from '../components/ClusterStates';
import FleetSummaryBanner from '../components/FleetSummaryBanner';
import HealthMatrix from '../components/HealthMatrix';
import type { FleetCluster } from '../hooks/useClusters';
import type { TabId, UserResponse } from '../types/api';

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
  onNavigate: (page: TabId) => void;
  onConnectCluster: () => void;
  onOpenDocs: () => void;
}

/** What needs attention, then the state of the fleet and how fresh it is. A panel shows only when it has something to say. */
export default function OverviewPage({
  user, clusters, filteredClusters, searchQuery, loadedAt, loadError, onRetry, setSelectedCluster, onNavigate, onConnectCluster, onOpenDocs,
}: OverviewPageProps) {
  if (!user) return <div className="zq-page-card"><p className="zq-section-note">Sign in to see your clusters.</p></div>;

  const known = loadedAt !== null || clusters.length > 0;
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
      {!known ? !loadError && <p className="zq-section-note" role="status">Loading the clusters…</p>
        : clusters.length === 0 ? <NoClusters user={user} onConnectCluster={onConnectCluster} onOpenDocs={onOpenDocs} />
          : (
            <>
              <AttentionPanel
                clusters={filteredClusters}
                clusterCount={clusters.length}
                searchQuery={searchQuery}
                userEmail={user.email}
                onOpenCluster={setSelectedCluster}
              />
              <FleetSummaryBanner clusters={clusters} onNavigate={onNavigate} />
              <ClusterStates clusters={filteredClusters} searchQuery={searchQuery} onOpenCluster={setSelectedCluster} />
              <HealthMatrix clusterCount={clusters.length} />
            </>
          )}
    </div>
  );
}

function NoClusters({ user, onConnectCluster, onOpenDocs }: Pick<OverviewPageProps, 'onConnectCluster' | 'onOpenDocs'> & { user: UserResponse }) {
  const canConnect = ['admin', 'operator'].includes(String(user.role || '').toLowerCase());
  return (
    <section className="zq-page-card" aria-labelledby="no-clusters-title">
      <h2 id="no-clusters-title" className="zq-page-title">No cluster is connected yet</h2>
      <p className="zq-section-note">
        Once a cluster reports, this page shows what needs attention, the state of the fleet and how fresh the data is.
        {!canConnect && ' An operator or admin of your organization can connect one.'}
      </p>
      <div className="zq-overview-start">
        {canConnect && <button type="button" className="btn btn-primary" onClick={onConnectCluster}><Plus size={16} aria-hidden="true" /> Connect a cluster</button>}
        <button type="button" className="btn btn-secondary" onClick={onOpenDocs}><BookOpen size={16} aria-hidden="true" /> Open the setup guide</button>
      </div>
    </section>
  );
}
