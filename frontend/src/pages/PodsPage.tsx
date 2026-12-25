import { FleetListNotice, FleetListPager } from '../components/FleetListParts';
import { useFleetList } from '../hooks/useFleetList';

export interface PodsPageProps {
  clusterCount: number;
  /** The header's search box also searches here. */
  searchQuery?: string;
}

export default function PodsPage({ clusterCount, searchQuery = '' }: PodsPageProps) {
  const list = useFleetList('failing-pods', { clusterCount, pageSize: 50, search: searchQuery });

  return (
    <div className="zq-page-card">
      <h3 className="zq-page-title">Failing pods</h3>
      <FleetListNotice list={list} name="failing pods" />
      {list.items && (
        <table className="data-table zq-stack-table">
          <thead>
            <tr>
              <th>Pod</th>
              <th>Cluster</th>
              <th>Namespace</th>
              <th>Status</th>
              <th>Restarts</th>
              <th>Command to look into it</th>
            </tr>
          </thead>
          <tbody>
            {list.items.length === 0 ? (
              <tr>
                <td colSpan={6} className="zq-empty-cell">
                  {list.search
                    ? `No failing pod matches “${list.search}”.`
                    : 'No failing pods in any connected cluster.'}
                </td>
              </tr>
            ) : (
              list.items.map((pod, idx) => (
                <tr key={`${pod.cluster_id}-${pod.namespace}-${pod.pod_name}-${idx}`}>
                  <td className="zq-cell-name">{pod.pod_name}</td>
                  <td data-label="Cluster" className="zq-text-secondary">{pod.cluster_name}</td>
                  <td data-label="Namespace">{pod.namespace}</td>
                  <td data-label="Status">
                    <span className="badge badge-critical">{pod.status}</span>
                  </td>
                  <td data-label="Restarts" className="zq-pod-restarts">
                    {pod.restart_count ?? 0}
                  </td>
                  <td data-label="Command to look into it" className="zq-cell-long">
                    <code className="zq-pod-command">
                      kubectl describe pod {pod.pod_name} -n {pod.namespace}
                    </code>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      )}
      <FleetListPager list={list} name="failing pods" />
    </div>
  );
}
