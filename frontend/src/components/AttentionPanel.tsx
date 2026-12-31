import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { FIXES_LIMIT, useAttention } from '../hooks/useAttention';
import { useNow } from '../hooks/useNow';
import type { FleetCluster } from '../hooks/useClusters';
import { listAttention } from '../utils/attention';
import type { AttentionRow } from '../utils/attention';
import { clusterState, reportedAgo } from '../utils/clusterState';
import { formatDuration, isOwned } from '../utils/incidents';
import { overviewHeadline } from '../utils/overviewHeadline';
import Placeholder, { AttentionShape } from './Placeholder';
import StateBadge from './StateBadge';

const SHOWN = 8;
/** How long what is below waits for the first answers. */
const WAIT_MS = 1000;
const LEVELS = { critical: 'Critical', warning: 'Warning', offline: 'No data' };

export interface AttentionPanelProps {
  /** The clusters that match the search. */
  clusters: FleetCluster[];
  /** Null until the clusters are loaded. */
  clusterCount: number | null;
  /** The clusters couldn't be loaded again: what is known about them may no longer be true. */
  clustersOld?: boolean;
  searchQuery: string;
  userEmail: string;
  onOpenCluster: (cluster: FleetCluster) => void;
  /** What is below, from the problems; null while they load. It appears together with the list, so the list doesn't push it
   * down, but doesn't wait long for it. */
  children?: (rows: AttentionRow[] | null) => ReactNode;
}

/** The first thing on the overview: whether something needs somebody, and what, the most urgent first. */
export default function AttentionPanel({ clusters, clusterCount, clustersOld = false, searchQuery, userEmail, onOpenCluster, children }: AttentionPanelProps) {
  const { incidents, fixes: allFixes, pods, search } = useAttention(clusterCount, searchQuery);
  const now = useNow();
  const [waited, setWaited] = useState(false);
  const known = clusterCount !== null;
  useEffect(() => {
    if (!known) return undefined;
    const timer = setTimeout(() => setWaited(true), WAIT_MS);
    return () => clearTimeout(timer);
  }, [known]);

  const text = search.toLowerCase();
  const fixes = (allFixes.data || []).filter((fix) =>
    [fix.pod_name, fix.namespace, fix.cluster_name, fix.action_type].some((field) => (field || '').toLowerCase().includes(text)));
  const sources = [
    { name: 'open incidents', ...incidents },
    { name: 'fixes waiting for approval', ...allFixes },
    { name: 'failures', data: pods.items, error: pods.error, reload: pods.reload },
  ];
  const failed = sources.filter((source) => source.error);
  const loading = !known || sources.some((source) => source.data === null && !source.error);
  const notLoaded = incidents.data ? incidents.data.open - incidents.data.rows.length : 0;
  // Every failing pod has an incident, soon after it is reported. More of them than incidents, and not all loaded: some aren't counted.
  const uncounted = incidents.data !== null && pods.items !== null && pods.total > Math.max(pods.items.length, incidents.data.open);
  const rows = listAttention({
    incidents: incidents.data?.rows || [],
    openIncidents: incidents.data ? incidents.data.open : Infinity, // not loaded: any failing pod may have one
    fixes,
    failingPods: pods.items || [],
    clusters,
  }, now);
  const { title, lead, calm } = loading
    ? { title: 'Checking your clusters', lead: '', calm: false }
    : overviewHeadline({ rows, notLoaded, unsure: failed.length > 0 || clustersOld || uncounted, clusters, search });

  // As many as the clusters report themselves, so that what is below is where it will be.
  const expected = known ? clusters.reduce((sum, c) => sum + (clusterState(c).health === 'offline' ? 1 : c.problematic_pods_count || 0), 0) : 4;
  return (
    <>
      <section className="zq-page-card" aria-labelledby="attention-title">
        <div className="zq-now">
          <div className="zq-now-words">
            <h2 id="attention-title" className="zq-now-title">{calm && <CheckCircle2 size={24} aria-hidden="true" />}{title}</h2>
            <p className="zq-now-lead">
              {/* A line of its own height while the answer isn't known, so that nothing moves when it is. */}
              {lead || (loading && '\u00a0')}
              {!loading && fixes.length > 0 && rows.some((row) => row.level) && (
                <>{lead && ' '}<Link to="/approvals">{fixes.length}{fixes.length >= FIXES_LIMIT && '+'} {fixes.length === 1 ? 'fix waits' : 'fixes wait'} for approval</Link></>
              )}
            </p>
          </div>
          {loading ? expected > 0 && <span className="zq-now-first" aria-hidden="true" /> : rows.length > 0 && <FirstButton rows={rows} onOpenCluster={onOpenCluster} />}
        </div>

        {failed.length > 0 && (
          <div className="zq-approvals-error" role="alert">
            <span>
              Couldn’t load the {failed.map((source) => source.name).join(', ')}: {failed[0].error} Something may be missing here.
            </span>
            <button type="button" className="btn btn-secondary" onClick={() => failed.forEach((source) => source.reload())}>Try again</button>
          </div>
        )}

        {loading ? (
          <Placeholder key={known ? 'lists' : 'clusters'} text={known ? 'Looking for failures, incidents and waiting fixes…' : 'Loading the clusters…'}>
            <AttentionShape rows={Math.min(SHOWN, Math.max(1, expected))} />
          </Placeholder>
        ) : rows.length > 0 && (
          <>
            <ul className="zq-attn-list">
              {rows.slice(0, SHOWN).map((row) => (
                <AttentionItem key={row.id} row={row} now={now} userEmail={userEmail} onOpenCluster={onOpenCluster} />
              ))}
            </ul>
            {rows.length > SHOWN && (
              <p className="zq-section-note">
                The {SHOWN} most urgent of {rows.length + notLoaded}. The rest: <Link to="/incidents">all incidents</Link>, <Link to="/pods">all failing pods</Link>.
              </p>
            )}
          </>
        )}
      </section>
      {known && (!loading || waited) && children?.(loading ? null : rows)}
    </>
  );
}

/** The one main button of the page. What it opens is the first row's own page. */
function FirstButton({ rows, onOpenCluster }: { rows: AttentionRow[]; onOpenCluster: (cluster: FleetCluster) => void }) {
  const [{ title, where, to, cluster, level, silent }] = rows;
  const text = rows.every((row) => !row.level) ? (rows.length === 1 ? 'Review the fix' : 'Review the fixes')
    : rows.length > 1 ? 'Start with the most urgent' : silent || (level && !to) ? 'Open the cluster' : 'Open the problem';
  const name = `${text}: ${title}, ${where}`;
  const look = 'btn btn-primary zq-now-first';
  return to ? <Link to={to} className={look} aria-label={name}>{text}</Link>
    : <button type="button" className={look} aria-label={name} onClick={() => cluster && onOpenCluster(cluster)}>{text}</button>;
}

function AttentionItem({ row, now, userEmail, onOpenCluster }: {
  row: AttentionRow; now: number; userEmail: string; onOpenCluster: (cluster: FleetCluster) => void;
}) {
  const { cluster, level, lastReport, owner, since, to } = row;
  const started = Date.parse(since || '');
  const when = lastReport && cluster ? `Last report ${reportedAgo(cluster, now)}`
    : Number.isNaN(started) ? '' : `${level ? 'Open' : 'Waiting'} for ${formatDuration(now - started)}`;
  const who = !isOwned(owner) ? '' : owner === userEmail ? 'Yours' : `With ${owner}`;

  return (
    <li className="zq-attn-item">
      <span className="zq-attn-level">
        {level ? <StateBadge health={level}>{LEVELS[level]}</StateBadge> : <span className="badge badge-decision">To approve</span>}
      </span>
      <div className="zq-attn-what">
        {to ? <Link to={to} className="zq-attn-link" data-row>{row.title}</Link>
          : <button type="button" className="zq-attn-link" data-row onClick={() => cluster && onOpenCluster(cluster)}>{row.title}</button>}
        {row.term && <> <span className="zq-attn-term">{row.term}</span></>}
        <div className="zq-attn-where">{row.where}</div>
      </div>
      <div className="zq-attn-when">
        {when && <div>{when}</div>}
        {who && <div>{who}</div>}
      </div>
      {row.fixWaiting && level && <Link to="/approvals" className="btn btn-secondary zq-attn-review">Review the fix</Link>}
    </li>
  );
}
