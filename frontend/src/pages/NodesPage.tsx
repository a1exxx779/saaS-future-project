import { FleetListNotice, FleetListPager } from '../components/FleetListParts';
import { useFleetList } from '../hooks/useFleetList';

export interface NodesPageProps {
  clusterCount: number;
}

export default function NodesPage({ clusterCount }: NodesPageProps) {
  const list = useFleetList('nodes', { clusterCount, pageSize: 50 });

  return (
    <div className="zq-page-card">
      <h3 className="zq-page-title">Nodes</h3>
      <FleetListNotice list={list} name="nodes" />
      {list.items && (
        <table className="data-table zq-stack-table">
          <thead>
            <tr>
              <th>Node</th>
              <th>Status</th>
              <th>Cluster</th>
              <th>Role</th>
              <th>Kubernetes version</th>
              <th>CPU</th>
              <th>Memory</th>
            </tr>
          </thead>
          <tbody>
            {list.items.length === 0 ? (
              <tr>
                <td colSpan={7} className="zq-empty-cell">
                  No nodes yet. They appear once a connected cluster's agent reports.
                </td>
              </tr>
            ) : (
              list.items.map((node, idx) => (
                <tr key={`${node.cluster_id}-${node.name}-${idx}`}>
                  <td className="zq-cell-name zq-cell-long">{node.name}</td>
                  <td data-label="Status">
                    <span className={`badge badge-${node.status === 'Ready' ? 'healthy' : 'warning'}`}>
                      {node.status}
                    </span>
                  </td>
                  <td data-label="Cluster">{node.cluster_name}</td>
                  <td data-label="Role">{node.role || 'Not reported'}</td>
                  <td data-label="Version">{node.kubelet_version || 'Not reported'}</td>
                  <td data-label="CPU">{node.cpu_capacity || 'Not reported'}</td>
                  <td data-label="Memory">{node.memory_capacity || 'Not reported'}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      )}
      <FleetListPager list={list} name="nodes" />
    </div>
  );
}
