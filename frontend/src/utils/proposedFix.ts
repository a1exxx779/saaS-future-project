import { fetchFleetList, getJson } from '../api/fleetLists';
import { inferDeploymentName } from './deploymentName';
import type { ClusterOverview, PodIssue } from '../types/api';

/** The clusters where a pod of this workload is failing (by exact pod or deployment name). */
export async function clustersFailing(workload: string, namespace: string): Promise<string[]> {
  const { items } = await fetchFleetList('failing-pods', { workload, namespace, limit: 200 });
  return [...new Set(items.map((pod) => pod.cluster_id))];
}

/** The open issue a proposed command is for, with its fix plan; null when no cluster, or more than one, has it. */
export async function issueForTarget(workload: string, namespace: string): Promise<PodIssue | null> {
  const clusterIds = await clustersFailing(workload, namespace);
  if (clusterIds.length !== 1) return null;
  const cluster = await getJson<ClusterOverview>(`/api/v1/clusters/${encodeURIComponent(clusterIds[0])}`);
  return (cluster.issues || []).find(
    (i) => i.namespace === namespace && (i.pod_name === workload || inferDeploymentName(i.pod_name) === workload),
  ) || null;
}
