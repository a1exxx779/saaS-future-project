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
      <h3 className="zq-page-title">Failing Pod Sentinel</h3>
      <FleetListNotice list={list} name="failing pods" />
      {list.items && (
        <table className="data-table">
          <thead>
            <tr>
              <th>Pod Name</th>
              <th>Cluster</th>
              <th>Namespace</th>
              <th>Status</th>
              <th>Restarts</th>
              <th>AI Copilot Fix</th>
            </tr>
          </thead>
          <tbody>
            {list.items.length === 0 ? (
              <tr>
                <td colSpan={6} className="zq-empty-cell">
                  {list.search
                    ? `No failing pod matches “${list.search}”.`
                    : <><span aria-hidden="true">🟢</span> Zero failing pods across all connected clusters.</>}
                </td>
              </tr>
            ) : (
              list.items.map((pod, idx) => (
                <tr key={`${pod.cluster_id}-${pod.namespace}-${pod.pod_name}-${idx}`}>
                  <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{pod.pod_name}</td>
                  <td style={{ color: 'var(--text-secondary)' }}>{pod.cluster_name}</td>
                  <td>{pod.namespace}</td>
                  <td>
                    <span className="badge badge-critical">{pod.status}</span>
                  </td>
                  <td style={{ color: 'var(--status-critical)', fontWeight: 700 }}>
                    {pod.restart_count ?? 0}
                  </td>
                  <td>
                    <code style={{ fontSize: 'var(--text-xs)', color: 'var(--text-code)', fontFamily: 'var(--font-mono)' }}>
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
