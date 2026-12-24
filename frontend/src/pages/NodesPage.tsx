import { FleetListNotice, FleetListPager } from '../components/FleetListParts';
import { useFleetList } from '../hooks/useFleetList';

export interface NodesPageProps {
  clusterCount: number;
}

export default function NodesPage({ clusterCount }: NodesPageProps) {
  const list = useFleetList('nodes', { clusterCount, pageSize: 50 });

  return (
    <div className="zq-page-card">
      <h3 className="zq-page-title">Nodes Capacity &amp; Kubelet Versions</h3>
      <FleetListNotice list={list} name="nodes" />
      {list.items && (
        <table className="data-table">
          <thead>
            <tr>
              <th>Node Name</th>
              <th>Status</th>
              <th>Cluster</th>
              <th>Role</th>
              <th>Kubelet Version</th>
              <th>CPU Capacity</th>
              <th>RAM Capacity</th>
            </tr>
          </thead>
          <tbody>
            {list.items.length === 0 ? (
              <tr>
                <td colSpan={7} className="zq-empty-cell">
                  No connected cluster nodes found. Connect a cluster or run agent.py.
                </td>
              </tr>
            ) : (
              list.items.map((node, idx) => (
                <tr key={`${node.cluster_id}-${node.name}-${idx}`}>
                  <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{node.name}</td>
                  <td>
                    <span className={`badge badge-${node.status === 'Ready' ? 'healthy' : 'warning'}`}>
                      {node.status}
                    </span>
                  </td>
                  <td>{node.cluster_name}</td>
                  <td>{node.role || 'worker'}</td>
                  <td>{node.kubelet_version || 'v1.29.0'}</td>
                  <td>{node.cpu_capacity || '4 cores'}</td>
                  <td>{node.memory_capacity || '16Gi'}</td>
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
