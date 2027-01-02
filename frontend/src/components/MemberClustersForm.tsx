import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import { CHOOSE_ONE, clustersToSend } from '../utils/clusterAccess';
import type { ClusterAccess } from '../utils/clusterAccess';
import { messageOf } from '../utils/incidents';
import ClusterChoice from './ClusterChoice';

export interface MemberClustersFormProps {
  /** The member's address in the API. */
  url: string;
  name: string;
  access: ClusterAccess;
  clusters: FleetCluster[];
  onSaved: () => void;
  onCancel: () => void;
}

/** Chooses the clusters a member sees. */
export default function MemberClustersForm({ url, name, access, clusters, onSaved, onCancel }: MemberClustersFormProps) {
  const [v, setV] = useState({ all_clusters: access.all_clusters !== false, cluster_ids: access.cluster_ids || [] });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => form.current?.querySelector('input')?.focus(), []);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const missing = !v.all_clusters && v.cluster_ids.length === 0;
    setError(missing ? CHOOSE_ONE : '');
    if (missing) return;
    setSaving(true);
    try {
      await request(url, 'Could not change which clusters they see.', 'PATCH', clustersToSend(v));
      onSaved();
    } catch (err) {
      setError(messageOf(err));
      setSaving(false);
    }
  };

  return (
    <form ref={form} className="zq-inline-form" onSubmit={save} aria-label={`Clusters ${name} sees`}>
      <p className="zq-section-note"><strong>{name}</strong> sees only the clusters you choose here. This counts at once, also where they are signed in now.</p>
      <ClusterChoice all={v.all_clusters} ids={v.cluster_ids} clusters={clusters} onChange={(change) => setV((prev) => ({ ...prev, ...change }))} />
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={saving}>Cancel</button>
      </div>
    </form>
  );
}
