import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { differingPart, driftId, driftLabel } from '../utils/gitopsDrift';
import type { DriftItem } from '../utils/gitopsDrift';
import type { SortValue } from '../utils/sortRows';
import FleetTable, { InCluster } from './FleetTable';
import type { Column } from './FleetTable';

export interface DriftListProps {
  drifts: DriftItem[];
  clusters: FleetCluster[];
  setSelectedCluster: (cluster: FleetCluster) => void;
  triggerToast?: TriggerToast;
}

const SORT_BY: Record<string, (drift: DriftItem) => SortValue> = {
  workload: (d) => d.resource_name, cluster: (d) => d.cluster_name, difference: (d) => driftLabel(d.drift_type), repository: (d) => d.repository || '',
};

/** One side of a difference: what both sides have in common is muted, the rest stands out. */
function Side({ value, other }: { value: string; other: string }) {
  const [same, different] = differingPart(value, other);
  return <span className="zq-diff">{same && <span>{same}</span>}<mark>{different}</mark></span>;
}

/** Where running workloads differ from Git: both sides, and the command that brings the workload back to Git. */
export default function DriftList({ drifts, clusters, setSelectedCluster, triggerToast }: DriftListProps) {
  const [copied, setCopied] = useState<ReadonlySet<string>>(new Set());
  const { sort, onSort, page } = useLocalTable(drifts, SORT_BY, { key: 'workload', desc: false }, 50, { sort: 'sort', page: 'page' });

  // ZELQORA doesn't apply Git manifests: copying a command changes nothing in the cluster, so a copied difference is
  // still listed as one.
  const copyCommands = async (chosen: DriftItem[]) => {
    soundFx.playClick();
    try {
      await navigator.clipboard.writeText(chosen.map((d) => d.gitops_sync_command).join('\n'));
    } catch {
      triggerToast?.("The browser didn't allow copying. Select the command in the table instead.", 'error');
      return;
    }
    setCopied((prev) => new Set([...prev, ...chosen.map(driftId)]));
    triggerToast?.(
      chosen.length === 1
        ? `Copied the command that brings ${chosen[0].resource_name} back to Git. Run it against the cluster.`
        : `Copied ${chosen.length} commands. Run them against the clusters to match Git.`,
      'info'
    );
  };

  const columns: Column<DriftItem>[] = [
    { key: 'workload', title: 'Workload', sort: 'asc', cell: (d) => <div>{d.resource_name}<div className="zq-inc-muted">{d.resource_type} in {d.namespace}</div></div> },
    { key: 'cluster', title: 'Cluster', sort: 'asc', className: 'zq-table-short', cell: (d) => <div><InCluster id={d.cluster_id} name={d.cluster_name} clusters={clusters} onOpen={setSelectedCluster} /></div> },
    ...(drifts.some((d) => d.repository) ? [{ key: 'repository', title: 'Repository', sort: 'asc', cell: (d) => <div className="zq-cell-long">{d.repository}</div> } as Column<DriftItem>] : []),
    { key: 'difference', title: 'Difference', sort: 'asc', cell: (d) => driftLabel(d.drift_type) },
    { key: 'git', title: 'In Git', className: 'zq-table-short', cell: (d) => <Side value={d.git_value} other={d.live_value} /> },
    { key: 'running', title: 'Running', className: 'zq-table-short', cell: (d) => <Side value={d.live_value} other={d.git_value} /> },
    {
      key: 'command', title: 'Command to match Git', className: 'zq-table-wide', cell: (d) => {
        const isCopied = copied.has(driftId(d));
        return (
          <div>
            <code className="zq-command">{d.gitops_sync_command}</code>
            <button
              type="button" className="btn btn-secondary zq-btn-copy" onClick={() => copyCommands([d])}
              aria-label={`Copy the command for ${d.resource_name}: ${driftLabel(d.drift_type).toLowerCase()}`}
            >
              {isCopied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />} {isCopied ? 'Copied' : 'Copy'}
            </button>
          </div>
        );
      },
    },
  ];

  return (
    <FleetTable
      title="Differences from Git" name="differences" clusters={clusters} list={{ ...page, error: '', reload: () => {} }} columns={columns} rowKey={driftId}
      sort={sort} onSort={onSort} empty=""
    >
      {drifts.length > 1 && (
        <button type="button" className="btn btn-secondary" onClick={() => copyCommands(drifts)}><Copy size={14} aria-hidden="true" /> Copy all commands</button>
      )}
    </FleetTable>
  );
}
