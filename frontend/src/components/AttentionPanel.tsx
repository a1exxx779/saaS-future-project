import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { FIXES_LIMIT, useAttention } from '../hooks/useAttention';
import { useNow } from '../hooks/useNow';
import type { FleetCluster } from '../hooks/useClusters';
import { isSilentAgent, listAttention } from '../utils/attention';
import type { AttentionRow } from '../utils/attention';
import { clusterState, describeFreshness, reportedAgo } from '../utils/clusterState';
import { formatDuration, isOwned } from '../utils/incidents';
import Placeholder, { AttentionShape } from './Placeholder';

const SHOWN = 8;
/** How long what is below waits for the first answers. */
const WAIT_MS = 1000;
const LEVELS = { critical: 'Critical', warning: 'Warning', offline: 'No data' };

export interface AttentionPanelProps {
  /** The clusters that match the search. */
  clusters: FleetCluster[];
  /** Null until the clusters are loaded. */
  clusterCount: number | null;
  searchQuery: string;
  userEmail: string;
  onOpenCluster: (cluster: FleetCluster) => void;
  /** What is below. It appears together with the list, so the list doesn't push it down, but doesn't wait long for it. */
  children?: ReactNode;
}

/** The first thing on the overview: what needs somebody, the most urgent first. */
export default function AttentionPanel({ clusters, clusterCount, searchQuery, userEmail, onOpenCluster, children }: AttentionPanelProps) {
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
  const loading = sources.some((source) => source.data === null && !source.error);
  const rows = listAttention({
    incidents: incidents.data?.rows || [],
    openIncidents: incidents.data ? incidents.data.open : Infinity, // not loaded: any failing pod may have one
    fixes,
    failingPods: pods.items || [],
    clusters,
  });
  const failingPods = pods.total - (pods.items || []).filter(isSilentAgent).length;
  const counts = [
    { page: '/approvals', count: fixes.length, one: 'fix to approve', many: 'fixes to approve', more: (allFixes.data?.length || 0) >= FIXES_LIMIT },
    { page: '/incidents', count: incidents.data?.open || 0, one: 'open incident', many: 'open incidents' },
    { page: '/pods', count: failingPods, one: 'failure', many: 'failures' },
  ].filter(({ count }) => count > 0);

  if (!known) {
    return (
      <section className="zq-page-card" aria-labelledby="attention-title">
        <div className="zq-attn-head"><h2 id="attention-title" className="zq-page-title">Needs attention</h2></div>
        <Placeholder text="Loading the clusters…"><AttentionShape rows={4} /></Placeholder>
      </section>
    );
  }
  // As many as the clusters report themselves, so that what is below is where it will be.
  const expected = clusters.reduce((sum, c) => sum + (clusterState(c).health === 'offline' ? 1 : c.problematic_pods_count || 0), 0);
  return (
    <>
      <section className="zq-page-card" aria-labelledby="attention-title">
        <div className="zq-attn-head">
          <h2 id="attention-title" className="zq-page-title">Needs attention</h2>
          {!loading && counts.length > 0 && (
            <ul className="zq-attn-counts">
              {counts.map(({ page, count, one, many, more }) => (
                <li key={page}><Link to={page}><strong>{count}{more && '+'}</strong> {count === 1 ? one : many}</Link></li>
              ))}
            </ul>
          )}
        </div>

        {failed.length > 0 && (
          <div className="zq-approvals-error" role="alert">
            <span>
              Couldn’t load the {failed.map((source) => source.name).join(', ')}: {failed[0].error} Something may be missing here.
            </span>
            <button type="button" className="btn btn-secondary" onClick={() => failed.forEach((source) => source.reload())}>Try again</button>
          </div>
        )}

        {loading ? <Placeholder text="Looking for failures, incidents and waiting fixes…"><AttentionShape rows={Math.min(SHOWN, Math.max(1, expected))} /></Placeholder>
          : rows.length > 0 ? (
            <>
              <ul className="zq-attn-list">
                {rows.slice(0, SHOWN).map((row) => (
                  <AttentionItem key={row.id} row={row} now={now} userEmail={userEmail} onOpenCluster={onOpenCluster} />
                ))}
              </ul>
              {rows.length > SHOWN && (
                <p className="zq-section-note">The {SHOWN} most urgent of {rows.length}{(incidents.data?.open || 0) > (incidents.data?.rows.length || 0) && ' or more'}. The links above open the complete lists.</p>
              )}
            </>
          )
            : search ? <p className="zq-section-note">Nothing that needs attention matches “{search}”.</p>
              : failed.length === 0 && (
                <p className="zq-attn-calm">
                  <CheckCircle2 size={20} aria-hidden="true" />
                  <span>
                    <strong>Nothing right now.</strong> Nothing is failing, no incident is open and no fix waits for approval.{' '}
                    {describeFreshness(clusters, now)}
                  </span>
                </p>
              )}
      </section>
      {(!loading || waited) && children}
    </>
  );
}

function AttentionItem({ row, now, userEmail, onOpenCluster }: {
  row: AttentionRow; now: number; userEmail: string; onOpenCluster: (cluster: FleetCluster) => void;
}) {
  const { cluster, level, lastReport, owner, since, to } = row;
  const started = Date.parse(since || '');
  const when = lastReport && cluster ? `Last report ${reportedAgo(cluster, now)}`
    : Number.isNaN(started) ? '' : `${level ? 'Open' : 'Waiting'} for ${formatDuration(now - started)}`;
  const who = owner === undefined ? '' : !isOwned(owner) ? 'Nobody has it' : owner === userEmail ? 'Yours' : `With ${owner}`;

  return (
    <li className="zq-attn-item">
      <span className="zq-attn-level">
        {level
          ? <span className={`badge badge-${level}`}><span className={`pulse-dot ${level}`} aria-hidden="true" />{LEVELS[level]}</span>
          : <span className="badge badge-decision">To approve</span>}
      </span>
      <div className="zq-attn-what">
        {to ? <Link to={to} className="zq-attn-link" data-row>{row.title}</Link>
          : <button type="button" className="zq-attn-link" data-row onClick={() => cluster && onOpenCluster(cluster)}>{row.title}</button>}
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
