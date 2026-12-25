import { useState } from 'react';
import { AlertTriangle, Check, Copy } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { driftId, driftLabel, driftSummary } from '../utils/gitopsDrift';
import type { DriftItem, GitDrift } from '../utils/gitopsDrift';
import type { TriggerToast } from '../hooks/useToast';

export interface DriftListProps {
  drift: GitDrift | null;
  loading: boolean;
  triggerToast?: TriggerToast;
}

/** What the comparison with Git found: each difference with the command that brings the workload back to Git. */
export default function DriftList({ drift, loading, triggerToast }: DriftListProps) {
  const [copied, setCopied] = useState<ReadonlySet<string>>(new Set());
  const drifts = drift?.drifts || [];
  const summary = driftSummary(drift);

  // ZELQORA doesn't apply Git manifests: copying a command changes nothing in the cluster, so a copied difference is
  // still listed as one.
  const copyCommands = async (chosen: DriftItem[]) => {
    const withCommand = chosen.filter((d) => d.gitops_sync_command);
    soundFx.playClick();
    try {
      await navigator.clipboard.writeText(withCommand.map((d) => d.gitops_sync_command).join('\n'));
    } catch {
      triggerToast?.("The browser didn't allow copying. Select the command in the table instead.", 'error');
      return;
    }
    setCopied((prev) => new Set([...prev, ...withCommand.map(driftId)]));
    triggerToast?.(
      withCommand.length === 1
        ? `Copied the command that brings ${withCommand[0].resource_name} back to Git. Run it against the cluster.`
        : `Copied ${withCommand.length} commands. Run them against the clusters to match Git.`,
      'info'
    );
  };

  return (
    <>
      <div className="zq-between zq-gitops-summary" role="status">
        <div>
          <div className={`zq-gitops-title zq-gitops-title--${loading ? 'unknown' : summary.tone}`}>
            {loading ? 'Comparing with Git…' : summary.title}
          </div>
          {!loading && <p className="zq-gitops-detail">{summary.detail}</p>}
        </div>
        {!loading && drifts.length > 1 && (
          <button type="button" className="btn btn-primary" onClick={() => copyCommands(drifts)}>
            <Copy size={14} aria-hidden="true" /> Copy all commands
          </button>
        )}
      </div>

      {drifts.length > 0 && (
        <table className="data-table zq-stack-table">
          <thead>
            <tr>
              <th>Workload</th>
              <th>Cluster</th>
              <th>Difference</th>
              <th>In Git</th>
              <th>Running</th>
              <th>Command to match Git</th>
            </tr>
          </thead>
          <tbody>
            {drifts.map((item) => {
              const id = driftId(item);
              const isCopied = copied.has(id);
              return (
                <tr key={id}>
                  <td className="zq-cell-name">
                    {item.resource_name}
                    <div className="zq-tile-note">{item.resource_type || 'Deployment'} in {item.namespace}</div>
                  </td>
                  <td data-label="Cluster">{item.cluster_name}</td>
                  <td data-label="Difference">
                    <span className="badge badge-warning"><AlertTriangle size={12} aria-hidden="true" /> {driftLabel(item.drift_type)}</span>
                  </td>
                  <td data-label="In Git" className="zq-cell-long">{item.git_declared}</td>
                  <td data-label="Running" className="zq-cell-long">{item.live_cluster_state}</td>
                  <td data-label="Command" className="zq-cell-long">
                    {item.gitops_sync_command ? (
                      <div>
                        <code className="zq-command">{item.gitops_sync_command}</code>
                        <button
                          type="button"
                          className="btn btn-secondary zq-btn-copy"
                          aria-label={`Copy the command for ${item.resource_name}: ${driftLabel(item.drift_type).toLowerCase()}`}
                          onClick={() => copyCommands([item])}
                        >
                          {isCopied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />} {isCopied ? 'Copied' : 'Copy'}
                        </button>
                      </div>
                    ) : 'None'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </>
  );
}
