import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
import { apiFetch } from '../api/client';
import FixApproval from '../components/FixApproval';
import FixInGit, { PullRequestLink } from '../components/FixInGit';
import FixRules from '../components/FixRules';
import SendToGit from '../components/SendToGit';
import type { FleetCluster } from '../hooks/useClusters';
import { useFixDecisions } from '../hooks/useFixDecisions';
import type { FixDecisions } from '../hooks/useFixDecisions';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import { Count } from '../components/FleetTable';
import Placeholder, { CardsShape } from '../components/Placeholder';
import type { Fix, UserResponse } from '../types/api';
import { formatDuration, formatTime } from '../utils/incidents';
import { describeAction, describeRemediationStatus, fixBadge, fixDetails, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

const REFRESH_MS = 30_000;
/** The most fixes the server lists; it puts those that wait first. */
const LIST_LIMIT = 50;
const RECENT_SHOWN = 10;

export interface ApprovalsPageProps {
  clusters?: FleetCluster[];
  user?: UserResponse | null;
  triggerToast?: TriggerToast;
}

const placeOf = (fix: Fix) => `${fix.namespace || 'default'}/${fix.pod_name}`;

function WaitingFix({ fix, canAct, decisions, now }: { fix: Fix; canAct: boolean; decisions: FixDecisions; now: number }) {
  const title = `fix-${fix.action_id}`;
  const inGit = fix.status === 'PULL_REQUEST';
  const asked = Date.parse((inGit ? fix.approved_at : fix.queued_at) || '');
  return (
    <li>
      <article className="zq-inc-fix" aria-labelledby={title}>
        <div className="zq-inc-fix-title">
          <h3 id={title}>
            {describeAction(fix.action_type)}{' '}
            <span>{placeOf(fix)}{fix.cluster_name && ` on ${fix.cluster_name}`}</span>
          </h3>
          {!Number.isNaN(asked) && <span className="zq-inc-muted">{inGit ? 'In Git' : 'Waiting'} for {formatDuration(now - asked)}</span>}
        </div>
        {fix.reason && <p className="zq-inc-text">{fix.reason}</p>}
        {fix.incident_id && (
          <Link to={`/incidents?incident=${encodeURIComponent(fix.incident_id)}`} className="zq-appr-incident" aria-describedby={title}>
            See the incident: the error, its logs and the diagnosis
          </Link>
        )}
        {!inGit && fix.proposed_command && <code className="approval-review-code">{fix.proposed_command}</code>}
        {inGit ? <FixInGit fix={fix} canAct={canAct} decisions={decisions} describedBy={title} />
          : <FixApproval fix={fix} canAct={canAct} decisions={decisions} describedBy={title} />}
      </article>
    </li>
  );
}

function RecentFixes({ fixes, canAct, decisions }: { fixes: Fix[]; canAct: boolean; decisions: FixDecisions }) {
  const [all, setAll] = useState(false);
  return (
    <section className="zq-page-card" aria-labelledby="recent-fixes-title">
      <h2 id="recent-fixes-title" className="zq-page-title">Recent fixes</h2>
      <table className="data-table zq-stack-table zq-appr-recent">
        <thead><tr><th>Fix</th><th>Result</th><th>Decided by</th><th>When</th></tr></thead>
        <tbody>
          {fixes.slice(0, all ? undefined : RECENT_SHOWN).map((fix) => {
            return (
              <tr key={fix.action_id}>
                <td>
                  <strong id={`recent-${fix.action_id}`}>{describeAction(fix.action_type)}</strong>
                  <div>{placeOf(fix)}{fix.cluster_name && ` on ${fix.cluster_name}`}</div>
                </td>
                <td data-label="Result">
                  <div>
                    <span className={`badge ${fixBadge(fix.status)}`}>{describeRemediationStatus(fix.status).label}</span>
                    {fix.rolled_back && <p>The change was undone automatically.</p>}
                    {fixDetails(fix.verification_details) && <p>{fixDetails(fix.verification_details)}</p>}
                    <PullRequestLink fix={fix} describedBy={`recent-${fix.action_id}`} />
                    {canAct && fix.can_open_pull_request && (
                      <div className="zq-row-actions zq-git-recent"><SendToGit fix={fix} decisions={decisions} describedBy={`recent-${fix.action_id}`} /></div>
                    )}
                  </div>
                </td>
                <td data-label="Decided by">{fix.approved_by || (fix.status === 'EXPIRED' ? 'Nobody' : 'No approval needed')}</td>
                <td data-label="When">{formatTime(fix.completed_at || fix.approved_at || fix.queued_at)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {fixes.length > RECENT_SHOWN && (
        <button type="button" className="btn btn-secondary zq-appr-more" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? `Show the last ${RECENT_SHOWN}` : `Show ${fixes.length - RECENT_SHOWN} more`}
        </button>
      )}
    </section>
  );
}

/** The fixes that wait for a decision, what became of the recent ones, and what ZELQORA may do on each cluster. */
export default function ApprovalsPage({ clusters = [], user = null, triggerToast }: ApprovalsPageProps) {
  const now = useNow();
  const [fixes, setFixes] = useState<Fix[] | null>(null);
  const [loading, setLoading] = useState(false);
  // Why the list couldn't be loaded. The last list shown stays: an empty one would read as "nothing to approve".
  const [error, setError] = useState('');
  const request = useRef(0);

  const load = useCallback(async () => {
    const id = ++request.current;
    setLoading(true);
    let problem = '';
    let listed: Fix[] | null = null;
    try {
      const res = await apiFetch('/api/v1/remediations/approvals');
      const data = await res.json().catch(() => null);
      if (res.ok && Array.isArray(data?.approvals)) listed = data.approvals;
      else problem = `Couldn't load the approvals: ${data?.detail || `the server answered ${res.status}`}.`;
    } catch {
      problem = "Couldn't load the approvals: the server can't be reached.";
    }
    if (request.current !== id) return; // a later request answers instead
    if (listed) setFixes(listed);
    setError(problem);
    setLoading(false);
  }, []);

  // Also when a fix's status changed on the server: a result, a regression, or a waiting fix that expired.
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, load);
    return () => {
      request.current += 1;
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, load);
    };
  }, [load]);

  const decisions = useFixDecisions(load, triggerToast);
  const canAct = user?.role !== 'viewer';
  const waiting = (fixes || []).filter((fix) => fix.status === 'PENDING_APPROVAL');
  const inGit = (fixes || []).filter((fix) => fix.status === 'PULL_REQUEST');
  const recent = (fixes || []).filter((fix) => fix.status !== 'PENDING_APPROVAL' && fix.status !== 'PULL_REQUEST');

  return (
    <div className="zq-stack-lg">
      <section className="zq-page-card" aria-labelledby="waiting-fixes-title">
        <div className="zq-inc-bar">
          <h2 id="waiting-fixes-title" className="zq-page-title">
            Waiting for approval
            <Count of={fixes && `${waiting.length}${waiting.length >= LIST_LIMIT ? '+' : ''}`} />
          </h2>
          <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>
            <RefreshCw size={14} aria-hidden="true" /> Refresh
          </button>
        </div>
        {error && (
          <div className="zq-approvals-error" role="alert">
            <span>{error}{fixes && ' The list below may be out of date.'}</span>
            <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>Try again</button>
          </div>
        )}
        {!fixes && !error && <Placeholder text="Loading the approvals…"><CardsShape /></Placeholder>}
        {fixes && waiting.length === 0 && (
          <p className="zq-empty-cell">Nothing waits for approval. A fix appears here when a cluster’s rules ask for one.</p>
        )}
        {waiting.length > 0 && (
          <>
            <p className="zq-section-note">Nothing runs until somebody approves it. A fix nobody decides on expires, and so does one whose error went away.</p>
            <ul className="zq-appr-list">
              {waiting.map((fix) => <WaitingFix key={fix.action_id} fix={fix} canAct={canAct} decisions={decisions} now={now} />)}
            </ul>
          </>
        )}
      </section>

      {inGit.length > 0 && (
        <section className="zq-page-card" aria-labelledby="fixes-in-git-title">
          <h2 id="fixes-in-git-title" className="zq-page-title">Waiting in Git<span className="zq-inc-count">{inGit.length}</span></h2>
          <ul className="zq-appr-list">
            {inGit.map((fix) => <WaitingFix key={fix.action_id} fix={fix} canAct={canAct} decisions={decisions} now={now} />)}
          </ul>
        </section>
      )}

      {recent.length > 0 && <RecentFixes fixes={recent} canAct={canAct} decisions={decisions} />}
      <FixRules clusters={clusters} user={user} triggerToast={triggerToast} />
    </div>
  );
}
