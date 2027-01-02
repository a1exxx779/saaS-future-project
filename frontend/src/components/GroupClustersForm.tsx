import { useState } from 'react';
import type { FleetCluster } from '../hooks/useClusters';
import type { AccessChange, IdpGroup } from '../types/api';
import { CHOOSE_ONE, clustersToSend } from '../utils/clusterAccess';
import AccessForm from './AccessForm';
import ClusterChoice from './ClusterChoice';

export interface GroupClustersFormProps {
  group: IdpGroup;
  clusters: FleetCluster[];
  userId?: string;
  send: (body: object) => Promise<AccessChange>;
  onSaved: (done: AccessChange) => Promise<void>;
  onCancel: () => void;
}

/** Chooses the clusters that a group's role is for. */
export default function GroupClustersForm({ group, clusters, userId, send, onSaved, onCancel }: GroupClustersFormProps) {
  const [v, setV] = useState({ all_clusters: group.all_clusters !== false, cluster_ids: group.cluster_ids || [] });
  return (
    <AccessForm
      label={`Clusters of the group ${group.name}`} choice={JSON.stringify(v)} missing={!v.all_clusters && !v.cluster_ids.length ? CHOOSE_ONE : ''} action="Save the clusters"
      none="Nobody’s access changes now. Whoever joins the group gets these clusters." userId={userId} clusters={clusters} onCancel={onCancel} onSaved={onSaved}
      send={(preview) => send({ role: group.role, ...clustersToSend(v), preview })}
    >
      <p className="zq-section-note">The role that <strong>{group.name}</strong> gives is only for the clusters you choose here.</p>
      <ClusterChoice all={v.all_clusters} ids={v.cluster_ids} clusters={clusters} onChange={(change) => setV((prev) => ({ ...prev, ...change }))} />
    </AccessForm>
  );
}
