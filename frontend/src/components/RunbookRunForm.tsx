import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Play } from 'lucide-react';
import { request } from '../api/request';
import { useClusterLoad } from '../hooks/useClusterLoad';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import type { Runbook } from '../utils/runbooks';
import { ClustersNotice } from './FleetListParts';

export interface RunbookRunFormProps {
  runbook: Runbook;
  clusters: FleetCluster[];
  onClose: () => void;
  triggerToast?: TriggerToast;
}

/** Runs a runbook for the workload of a pod. */
export default function RunbookRunForm({ runbook, clusters, onClose, triggerToast }: RunbookRunFormProps) {
  const known = useClusterLoad().loaded || clusters.length > 0;
  const [chosen, setChosen] = useState('');
  const clusterId = chosen || clusters[0]?.cluster_id || ''; // the clusters may come after the form
  const [namespace, setNamespace] = useState('default');
  const [pod, setPod] = useState('');
  const [running, setRunning] = useState(false);
  const first = useRef<HTMLSelectElement>(null);
  useEffect(() => first.current?.focus(), []);

  const run = async (e: FormEvent) => {
    e.preventDefault();
    if (!clusterId || !pod.trim()) {
      triggerToast?.('Choose a cluster and name the pod to run the runbook for.', 'error');
      return;
    }
    setRunning(true);
    try {
      const { status } = await request<{ status?: string }>(`/api/v1/runbooks/${runbook.id}/run`, 'The runbook could not be started.', 'POST', {
        cluster_id: clusterId, namespace: namespace.trim() || 'default', pod_name: pod.trim(),
      });
      triggerToast?.(
        status === 'PENDING_APPROVAL'
          ? `"${runbook.name}" is waiting for approval on the Approvals page.`
          : `"${runbook.name}" was sent to the agent; it runs with the agent's next report.`,
        'success'
      );
      onClose();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
      setRunning(false);
    }
  };

  return (
    <form className="zq-inline-form" onSubmit={run} aria-label={`Run ${runbook.name}`}>
      <p className="zq-section-note">
        Run <strong>{runbook.name}</strong> (version {runbook.version}) on a pod’s workload. The cluster’s rules decide whether it starts at once or waits for approval.
      </p>
      {!known ? <ClustersNotice /> : clusters.length === 0 ? <p className="zq-section-note">No clusters are connected yet.</p> : (
        <div className="zq-tiles zq-tiles--fields">
          <label className="zq-field">
            <span>Cluster</span>
            <select ref={first} className="form-input" value={clusterId} onChange={(e) => setChosen(e.target.value)}>
              {clusters.map((c) => <option key={c.cluster_id} value={c.cluster_id}>{c.name || c.cluster_id}</option>)}
            </select>
          </label>
          <label className="zq-field">
            <span>Namespace</span>
            <input className="form-input" maxLength={253} value={namespace} onChange={(e) => setNamespace(e.target.value)} />
          </label>
          <label className="zq-field">
            <span>Pod</span>
            <input className="form-input" maxLength={253} placeholder="web-7d9f8b6c5d-abcde" value={pod} onChange={(e) => setPod(e.target.value)} />
          </label>
        </div>
      )}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={running || clusters.length === 0}><Play size={14} aria-hidden="true" /> {running ? 'Starting…' : 'Run'}</button>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={running}>Cancel</button>
      </div>
    </form>
  );
}
