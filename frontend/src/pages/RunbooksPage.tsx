import { useCallback, useEffect, useState } from 'react';
import { Pencil, Play, Plus } from 'lucide-react';
import { getJson } from '../api/fleetLists';
import { request } from '../api/request';
import AutomationGuide from '../components/AutomationGuide';
import ConfirmButton from '../components/ConfirmButton';
import FleetTable from '../components/FleetTable';
import type { Column } from '../components/FleetTable';
import ReadyMadeRunbooks from '../components/ReadyMadeRunbooks';
import RunbookEditor from '../components/RunbookEditor';
import RunbookRunForm from '../components/RunbookRunForm';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import { canOperate, hasRole } from '../utils/roles';
import { DEFAULT_LIMITS } from '../utils/runbooks';
import type { ReadyMadeRunbook, Runbook, RunbookList } from '../utils/runbooks';
import type { SortValue } from '../utils/sortRows';
import '../styles/forms.css';

export interface RunbooksPageProps {
  clusters?: FleetCluster[];
  user?: { role?: string } | null;
  triggerToast?: TriggerToast;
}

const NONE: FleetCluster[] = [];
const SORT_BY: Record<string, (rb: Runbook) => SortValue> = { name: (rb) => rb.name };

/**
 * An organization's own fixes, made of steps from a fixed set (v4 item 20). Admins define them and link them to errors;
 * operators run them on a pod. Every run goes through the cluster's policy and, when it asks for it, waits for approval
 * like any fix; one proposed for a linked error always waits.
 */
export default function RunbooksPage({ clusters = NONE, user = null, triggerToast }: RunbooksPageProps) {
  const canEdit = hasRole(user, 'admin');
  const canRun = hasRole(user, 'operator');
  const [data, setData] = useState<RunbookList | null>(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState<{ form: 'edit' | 'run'; runbook: Runbook } | { form: 'new'; from?: ReadyMadeRunbook } | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await getJson<RunbookList>('/api/v1/runbooks'));
      setError('');
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const runbooks = data ? data.runbooks || [] : null;
  const { sort, onSort, page } = useLocalTable(runbooks, SORT_BY, { key: 'name', desc: false }, 20, { sort: 'sort', page: 'page' });
  const triggerKinds = data?.trigger_kinds || [];
  const readyMade = data?.ready_made || [];
  const howToStart = readyMade.length ? ' Start from a ready-made one below, or create your own.' : ' Create one to define your own fix.';
  const editing = open?.form === 'new' || open?.form === 'edit';
  const close = () => setOpen(null);

  const saved = (rb: Runbook) => {
    triggerToast?.(open?.form === 'new' ? 'Runbook created.' : `Runbook saved (version ${rb.version}).`, 'success');
    close();
    load();
  };
  const remove = async (rb: Runbook) => {
    try {
      await request(`/api/v1/runbooks/${rb.id}`, 'Could not delete the runbook.', 'DELETE');
      triggerToast?.(`Runbook "${rb.name}" deleted.`, 'success');
      setOpen((o) => (o && o.form !== 'new' && o.runbook.id === rb.id ? null : o));
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const columns: Column<Runbook>[] = [
    {
      key: 'name', title: 'Runbook', sort: 'asc', cell: (rb) => (
        <div>{rb.name}<div className="zq-inc-muted">Version {rb.version}</div>{rb.description && <div className="zq-inc-muted">{rb.description}</div>}</div>
      ),
    },
    { key: 'steps', title: 'Steps', className: 'zq-table-wide', cell: (rb) => <ol className="zq-runbook-summary">{(rb.step_texts || []).map((text, i) => <li key={i}>{text}</li>)}</ol> },
    {
      key: 'triggers', title: 'Proposed for', cell: (rb) => (rb.triggers?.length
        ? <ul className="zq-runbook-summary">{rb.triggers.map((kind) => <li key={kind}>{triggerKinds.find((k) => k.kind === kind)?.label || kind}</li>)}</ul>
        : <span className="zq-inc-muted">Run by hand only</span>),
    },
  ];
  if (canRun) {
    columns.push({
      key: 'actions', title: 'Actions', cell: (rb) => (
        <div className="zq-row-actions">
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => setOpen({ form: 'run', runbook: rb })} aria-label={`Run ${rb.name}`}><Play size={12} aria-hidden="true" /> Run</button>
          {canEdit && <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => setOpen({ form: 'edit', runbook: rb })} aria-label={`Edit ${rb.name}`}><Pencil size={12} aria-hidden="true" /> Edit</button>}
          {canEdit && <ConfirmButton action="Delete" name={rb.name} what="It can’t be run or proposed any more. A run that already started goes on." onConfirm={() => remove(rb)} />}
        </div>
      ),
    });
  }

  return (
    <div className="zq-stack-lg">
      <AutomationGuide here="runbooks" />
      <FleetTable expected={3}
        title="Runbooks" name="runbooks" clusters={NONE} list={{ ...page, error, reload: load }} columns={columns} rowKey={(rb) => rb.id} sort={sort} onSort={onSort}
        note={[
          'The agent checks each change before the next step, and stops when one fails.',
          data?.min_agent_version && `Needs agent ${data.min_agent_version} or later.`,
          !canEdit && 'Only an organization admin can add, change or delete them.',
        ].filter(Boolean).join(' ')}
        empty={`No runbooks yet.${canEdit && !editing ? howToStart : ''}`}
        above={open && (open.form === 'run' ? (
          <RunbookRunForm key={`run ${open.runbook.id}`} runbook={open.runbook} clusters={clusters.filter((c) => canOperate(user, c.cluster_id))} onClose={close} triggerToast={triggerToast} />
        ) : (
          <RunbookEditor
            key={open.form === 'new' ? 'new' : `edit ${open.runbook.id}`} runbook={open.form === 'new' ? null : open.runbook}
            from={open.form === 'new' ? open.from : undefined} runbooks={runbooks || []}
            stepTypes={(data?.step_types || []).map((s) => s.type)} triggerKinds={triggerKinds} limits={{ ...DEFAULT_LIMITS, ...data?.limits }}
            onSaved={saved} onCancel={close}
          />
        ))}
      >
        {/* What a runbook can be made of comes with the list. */}
        {canEdit && (data || !error) && !editing && (
          <button type="button" className="btn btn-primary" disabled={!data} onClick={() => setOpen({ form: 'new' })}><Plus size={14} aria-hidden="true" /> New runbook</button>
        )}
      </FleetTable>
      {/* Not beside an open editor: choosing one would replace what is typed there. */}
      {canEdit && !editing && <ReadyMadeRunbooks readyMade={readyMade} runbooks={runbooks || []} onUse={(from) => setOpen({ form: 'new', from })} />}
    </div>
  );
}
