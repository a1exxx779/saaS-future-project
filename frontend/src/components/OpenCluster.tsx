import ClusterDetailModal from './ClusterDetailModal';
import { useClusterDetail } from '../hooks/useClusterDetail';
import type { FleetCluster } from '../hooks/useClusters';
import { TITLE_LEVEL, usePageTitle } from '../hooks/usePageTitle';
import type { UserResponse } from '../types/api';

export interface OpenClusterProps {
  /** The cluster as the list has it now. */
  summary: FleetCluster;
  user: UserResponse | null;
  onClose: () => void;
  onDeleteCluster: (clusterId: string) => Promise<void>;
  onNavigateApprovals: () => void;
}

/** The window of one cluster: its summary at once, its pods, nodes and namespaces when they have loaded. */
export default function OpenCluster({ summary, ...actions }: OpenClusterProps) {
  usePageTitle(summary.name, TITLE_LEVEL.cluster);
  const { detail, error, reload } = useClusterDetail(summary);
  // The counts and the pods come from the same report. When it can't be loaded, the summary is the newer of the two.
  const cluster = error ? { ...detail, ...summary } : { ...summary, ...detail };
  return <ClusterDetailModal cluster={cluster} detailLoaded={detail !== null} detailError={error} onReloadDetail={reload} {...actions} />;
}
