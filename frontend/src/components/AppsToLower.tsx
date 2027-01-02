import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../api/client';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import { costFixResult } from '../utils/costFixes';
import { formatDuration, formatTime } from '../utils/incidents';
import { usd } from '../utils/money';
import { describeAction, describeRemediationStatus, fixBadge, fixDetails } from '../utils/remediationStatus';
import type { SortValue } from '../utils/sortRows';
import { formatCores, formatMemory } from '../utils/usage';
import { count } from '../utils/words';
import Bar from './Bar';
import FleetTable, { InCluster } from './FleetTable';
import type { Column } from './FleetTable';

/** CPU in cores, memory in MiB; only what can be lowered. */
type Amounts = { cpu?: number; memory?: number };

/** A container that asks for more than twice what it ever used, as the cluster's agent measured it (from 1.29.0 on). */
export interface AppToLower {
  id: string;
  cluster_id: string;
  cluster_name: string;
  namespace: string;
  kind: string;
  name: string;
  container: string;
  copies: number;
  measured_seconds: number;
  asked: Amounts;
  used: Amounts;
  lower_to: Amounts;
  monthly_saving_usd: number;
  /** Why the agent can't change this app; null when it can. */
  cannot: string | null;
  /** The app's open fix, of any kind, or how the last one for its costs ended. */
  fix: {
    action_id: string;
    action_type: string;
    status: string;
    for_costs: boolean;
    open: boolean;
    rolled_back: boolean;
    details: string | null;
    completed_at: string | null;
    /** It ended after the cluster's last report, which still has the old figures. */
    newer_than_report: boolean;
  } | null;
}

export interface AppsReport {
  /** Undefined from a server that doesn't name apps yet. */
  apps?: AppToLower[];
  /** What isn't known, by cluster. */
  apps_notes?: { cluster_id: string; cluster_name: string; texts: string[] }[];
  /** How many clusters could be checked. */
  apps_checked?: number;
}

const NONE: AppToLower[] = [];
const SORT_BY: Record<string, (app: AppToLower) => SortValue> = {
  app: (a) => `${a.namespace}/${a.name} ${a.container}`,
  cluster: (a) => a.cluster_name,
  saving: (a) => a.monthly_saving_usd,
};
const both = (amounts: Amounts) => [
  amounts.cpu !== undefined && formatCores(Number(amounts.cpu.toFixed(3))),
  amounts.memory !== undefined && formatMemory(amounts.memory),
].filter(Boolean).join(' and ');

function Used({ used, asked, measured }: { used: Amounts; asked: Amounts; measured: number }) {
  return (
    <div>
      {asked.cpu !== undefined && used.cpu !== undefined && <div>{Number(used.cpu.toFixed(3))} of {formatCores(asked.cpu)}<Bar value={used.cpu} max={asked.cpu} /></div>}
      {asked.memory !== undefined && used.memory !== undefined && <div>{formatMemory(used.memory)} of {formatMemory(asked.memory)}<Bar value={used.memory} max={asked.memory} /></div>}
      <div className="zq-inc-muted">Measured for {formatDuration(measured * 1000)}</div>
    </div>
  );
}

/** What became of the app's fix. Null when there is none. */
function FixState({ app, linkRef }: { app: AppToLower; linkRef?: (link: HTMLAnchorElement | null) => void }) {
  const { fix } = app;
  if (!fix) return null;
  const label = fix.for_costs ? costFixResult(fix.status) : describeRemediationStatus(fix.status).label;
  const details = fixDetails(fix.details);
  return (
    <div>
      {!fix.for_costs && <div>Another fix is open: {describeAction(fix.action_type)}</div>}
      <span className={`badge ${fixBadge(fix.status)}`}>{label}</span>
      {!fix.open && <div className="zq-inc-muted">{formatTime(fix.completed_at)}</div>}
      {!fix.open && fix.status !== 'COMPLETED' && fix.status !== 'REJECTED' && details && <div>{details}</div>}
      {fix.status === 'COMPLETED' && <div>{fix.newer_than_report ? 'The cluster’s next report shows it.' : 'It still asks for too much.'}</div>}
      {fix.open && <div><Link ref={linkRef} to="/approvals">Open Approvals</Link></div>}
    </div>
  );
}

export interface AppsToLowerProps {
  report: AppsReport;
  clusters: FleetCluster[];
  setSelectedCluster: (cluster: FleetCluster) => void;
  canPropose: boolean;
  /** Loads the page's figures again. */
  reload: () => Promise<void>;
}

/** The apps that ask for much more than they use, and the button that proposes a lower request. Nothing when no cluster has an agent. */
export default function AppsToLower({ report, clusters, setSelectedCluster, canPropose, reload }: AppsToLowerProps) {
  const apps = report.apps || NONE;
  const notes = report.apps_notes || [];
  const { sort, onSort, page } = useLocalTable(apps, SORT_BY, { key: 'saving', desc: true }, 50, { sort: 'apps_sort', page: 'apps_page' });
  const [sending, setSending] = useState('');
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);
  const [said, setSaid] = useState('');
  // The button that was pressed goes away: the keyboard continues at the link in its place.
  const proposed = useRef('');

  if (!report.apps || (!apps.length && !notes.length && !report.apps_checked)) return null;

  const propose = async (app: AppToLower) => {
    setSending(app.id);
    setProblem(null);
    setSaid('');
    let text = '';
    try {
      const { cluster_id, namespace, kind, name, container } = app;
      const res = await apiFetch('/api/v1/cost-radar/lower-request', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cluster_id, namespace, kind, name, container }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) text = typeof data?.detail === 'string' ? data.detail : `The server answered ${res.status}.`;
    } catch {
      text = 'The server can’t be reached.';
    }
    if (text) setProblem({ id: app.id, text });
    else {
      proposed.current = app.id;
      setSaid(`Proposed for ${app.namespace}/${app.name}. It waits for approval.`);
      await reload();
    }
    setSending('');
  };

  const columns: Column<AppToLower>[] = [
    {
      key: 'app', title: 'App', sort: 'asc', cell: (a) => (
        <div>{a.namespace}/{a.name}<div className="zq-inc-muted">Container {a.container}, {count(a.copies, 'copy', 'copies')}</div></div>
      ),
    },
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (a) => <div><InCluster id={a.cluster_id} name={a.cluster_name} clusters={clusters} onOpen={setSelectedCluster} /></div> },
    { key: 'used', title: 'Most it used, of what it asks for', cell: (a) => <Used used={a.used} asked={a.asked} measured={a.measured_seconds} /> },
    { key: 'lower', title: 'Enough for each copy', cell: (a) => <div>{both(a.lower_to)}</div> },
    { key: 'saving', title: 'Saving, estimated', sort: 'desc', cell: (a) => <div>{usd(a.monthly_saving_usd)} a&nbsp;month</div> },
    {
      key: 'propose', title: 'What to do', cell: (a) => {
        const done = a.fix?.status === 'COMPLETED' && a.fix.newer_than_report;
        return (
          <div className="zq-lower-do">
            <FixState app={a} linkRef={(link) => {
              if (!link || proposed.current !== a.id) return;
              proposed.current = '';
              link.focus();
            }} />
            {a.cannot ? <p>{a.cannot}</p> : canPropose && !a.fix?.open && !done && (
              <button
                type="button" className="btn btn-secondary" aria-describedby="lower-request-does" disabled={sending !== ''} onClick={() => propose(a)}
                aria-label={`Propose a lower request for ${a.namespace}/${a.name}, container ${a.container}`}
              >
                {sending === a.id ? 'Proposing…' : 'Propose a lower request'}
              </button>
            )}
            {problem?.id === a.id && <p className="zq-inc-refusal" role="alert">Couldn’t propose it. {problem.text}</p>}
          </div>
        );
      },
    },
  ];

  return (
    <FleetTable
      title="Apps that ask for too much" name="apps" clusters={clusters} list={{ ...page, error: '', reload: () => {} }} columns={columns} rowKey={(a) => a.id}
      sort={sort} onSort={onSort}
      note="They ask for more than twice the most they used. What they ask for is kept free for them, so it costs the same whether they use it or not. This is part of the idle cost above."
      empty={report.apps_checked ? 'No app asks for more than twice what it uses.' : 'No cluster could be checked yet.'}
      above={(
        <>
          {apps.length > 0 && (
            <p id="lower-request-does" className="zq-section-note zq-lower-does">
              {canPropose ? '“Propose a lower request” only puts the change on the Approvals page.' : 'An operator can propose the lower request here. It then waits on the Approvals page.'}{' '}
              Once somebody approves it, the app’s pods are replaced by ones that ask for less, and it is undone if they don’t get ready. What an app does
              less often than it was measured, such as once a week, isn’t in the numbers. The bill gets lower once the cluster needs fewer or smaller nodes.
            </p>
          )}
          <p className="zq-visually-hidden" role="status">{said}</p>
        </>
      )}
      below={notes.length > 0 && (
        <ul className="zq-lower-notes" aria-label="What isn’t known">
          {notes.map((n) => <li key={n.cluster_id}><strong>{n.cluster_name}</strong>: {n.texts.join(' ')}</li>)}
        </ul>
      )}
    />
  );
}
