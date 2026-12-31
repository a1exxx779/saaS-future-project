import type { ReactNode } from 'react';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import type { IncidentDetail } from '../types/api';
import { timeAgo } from '../utils/clusterState';
import { otherKind } from '../utils/problemKind';
import { problemWords } from '../utils/problemWords';
import { describeEvent, formatTime, incidentDuration, splitMessage } from '../utils/incidents';
import { describeRemediationStatus, fixDetails } from '../utils/remediationStatus';
import AiChecks from './AiChecks';
import IncidentFix, { plannedFor } from './IncidentFix';
import { FIX_STEP } from './IncidentFixBar';

export interface IncidentStoryProps {
  incident: IncidentDetail;
  canAct: boolean;
  onChanged: () => void;
  triggerToast?: TriggerToast;
}

interface StepProps {
  number: number;
  title: string;
  /** Whether the incident got this far. */
  reached: boolean;
  children: ReactNode;
  /** Another part of the page leads here: it moves the focus to the title. */
  linked?: boolean;
}

function Step({ number, title, reached, children, linked }: StepProps) {
  const id = `incident-step-${number}`;
  return (
    <section className={`zq-inc-step ${reached ? 'is-reached' : ''}`} aria-labelledby={id}>
      <h3 id={id} tabIndex={linked ? -1 : undefined}><span className="zq-inc-step-number" aria-hidden="true">{number}</span>{title}</h3>
      <div className="zq-inc-step-body">{children}</div>
    </section>
  );
}

/** How the server names a diagnosis made without an AI model. */
const BUILT_IN = 'Built-in diagnosis';

/** An error as part of a sentence: "ran out of memory (OOMKilled)". One we have no words for keeps its name. */
function inWords(status: string): string {
  const { title, term } = problemWords(status);
  if (title === status) return status;
  return `${title[0].toLowerCase()}${title.slice(1)}${term ? ` (${term})` : ''}`;
}

const listed = (parts: string[]) => (parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`);

const restarts = (count: number) => (count === 0 ? 'no restarts' : `${count} ${count === 1 ? 'restart' : 'restarts'}`);

/** What the cluster shows: the pod as last reported and what changed before, and one press away the error message, the log and the events. */
function Evidence({ incident }: { incident: IncidentDetail }) {
  const now = useNow();
  const report = incident.pod_report;
  const issue = report?.issue;
  const reported = Date.parse(report?.reported_at || '');
  const age = Number.isNaN(reported) ? '' : timeAgo(reported, now);
  const message = splitMessage(incident.message).message || issue?.message || '';
  const changes = incident.changes_before;
  const kind = otherKind(incident.issue_type);
  const details = issue && [
    ['Container', issue.container_name], ['Image', issue.image], ['Revision', issue.deployment_revision], ['Node', issue.node_name],
  ].filter((row): row is [string, string] => Boolean(row[1]));
  const events = issue?.recent_events || [];
  // What the fold holds. Without a pod in the last report, the message is all there is: then it isn't folded away.
  const evidence = [
    issue && message && 'error message', issue?.log_tail && 'last log lines',
    events.length > 0 && `${events.length} Kubernetes ${events.length === 1 ? 'event' : 'events'}`, details && details.length > 0 && 'container',
  ].filter((part): part is string => Boolean(part));

  return (
    <>
      {!issue && <p className="zq-inc-text zq-inc-mono">{message || 'No error message was reported.'}</p>}
      {issue && (
        <p className="zq-inc-text zq-inc-cause">
          {report?.out_of_date ? 'Last seen' : 'Now'}: {inWords(issue.status)}{otherKind(issue.status) ? issue.last_reason && `, ${issue.last_reason}` : `, ${restarts(issue.restart_count ?? 0)}`}.{' '}
          <span className="zq-inc-muted">{report?.is_demo ? 'Demo data.' : age ? `From the cluster’s report ${age}.` : ''}</span>
        </p>
      )}
      {report?.out_of_date && <p className="zq-inc-text">ZELQORA gets no data from this cluster now, so it can’t tell whether {kind ? 'this is still so' : 'the pod still fails'}.</p>}
      {report && !issue && !report.out_of_date && !report.is_demo && incident.pod_name && (
        <p className="zq-inc-text">
          {age
            ? kind ? `The cluster’s last report, ${age}, no longer lists this problem.` : `The cluster’s last report, ${age}, lists no failing pod with this name. It may have recovered or been replaced, or the incident came from an alert about something else.`
            : 'The cluster hasn’t reported yet.'}
        </p>
      )}
      {changes.length > 0 && (
        <div className="zq-inc-changes">
          <strong>Changed before it failed</strong>
          <ul>{changes.slice(-5).map((e) => <li key={e.id}>{describeEvent(e).details} <span className="zq-inc-muted">({formatTime(e.ts)})</span></li>)}</ul>
        </div>
      )}
      {issue && evidence.length > 0 && (
        <details className="zq-inc-more">
          <summary>Show the evidence: {listed(evidence)}</summary>
          <div className="zq-inc-evidence">
            {message && <p className="zq-inc-text zq-inc-mono">{message}</p>}
            {details && details.length > 0 && (
              <dl className="zq-inc-details">{details.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
            )}
            {issue.log_tail && (
              <div>
                <strong>Last log lines{issue.container_name ? ` of ${issue.container_name}` : ''}</strong>
                {/* Reachable with the keyboard, because it scrolls. */}
                <pre className="zq-inc-log" role="region" aria-label="Last log lines" tabIndex={0}>{issue.log_tail}</pre>
              </div>
            )}
            {events.length > 0 && (
              <div>
                <strong>Kubernetes events</strong>
                <ul className="zq-inc-events">{events.map((event, i) => <li key={`${i}-${event}`}>{event}</li>)}</ul>
              </div>
            )}
          </div>
        </details>
      )}
    </>
  );
}

function Diagnosis({ incident }: { incident: IncidentDetail }) {
  const issue = incident.pod_report?.issue;
  const problem = issue?.fix_plan?.problem || '';
  const cause = issue?.root_cause || splitMessage(incident.message).cause;
  if (!cause && !problem) return <p className="zq-inc-text">No diagnosis was recorded.</p>;
  return (
    <>
      <p className="zq-inc-text zq-inc-cause">{cause || problem}</p>
      {cause && problem && cause !== problem && <p className="zq-inc-text">What ZELQORA’s own rules say: {problem}</p>}
      {issue?.ai_provider && (
        <p className="zq-section-note">
          {issue.ai_provider === BUILT_IN ? 'From ZELQORA’s built-in rules.' : `Diagnosed by ${issue.ai_provider}.`} It can be wrong: compare it with the evidence.
        </p>
      )}
      <AiChecks checks={issue?.ai_checks} />
    </>
  );
}

/** What the last fix came to, by its status. */
const LAST_FIX: Record<string, string> = {
  COMPLETED: 'The last fix ran, and ZELQORA checked that it helped.',
  UNVERIFIED: 'The last fix ran, but it isn’t confirmed that it helped.',
  SIMULATED: 'The last fix was only simulated, because this is a demo cluster.',
  REGRESSED: 'The last fix helped at first, but the error came back.',
  FAILED: 'The last fix failed.',
  REJECTED: 'The last fix was rejected.',
  EXPIRED: 'The last fix expired and never ran.',
  PENDING_APPROVAL: 'The fix runs only once somebody approves it.',
  DISPATCHED: 'The agent is running a fix now.',
  PENDING: 'The fix waits for the agent’s next report.',
  PULL_REQUEST: 'The fix waits in Git until somebody merges its pull request.',
};

/** Where the incident stands, and what the last fix did. */
function Result({ incident }: { incident: IncidentDetail }) {
  const latest = incident.fixes[0];
  const lastFix = latest && (latest.status === 'PULL_REQUEST' && latest.pull_request?.arrived_at
    ? 'The fix came through Git, and ZELQORA checks whether the error is gone.'
    : LAST_FIX[latest.status] || `The last fix: ${describeRemediationStatus(latest.status).label.toLowerCase()}.`);
  const resolved = incident.status === 'RESOLVED';
  const duration = incidentDuration(incident);
  return (
    <>
      <p className="zq-inc-text zq-inc-cause">
        {resolved ? `Resolved${duration ? ` after ${duration}` : ''}.`
          : `Still open. ${lastFix || 'No fix has run.'}`}
      </p>
      {resolved && lastFix && <p className="zq-inc-text">{lastFix}</p>}
      {resolved && !latest && <p className="zq-inc-text">It ended without a fix from ZELQORA.</p>}
      {fixDetails(latest?.verification_details) && <p className="zq-inc-text">{fixDetails(latest?.verification_details)}</p>}
      {latest?.rolled_back && <p className="zq-inc-text">The change was undone automatically.</p>}
    </>
  );
}

/** An incident from top to bottom: what happened, why, the fix, and how it ended. */
export default function IncidentStory({ incident, canAct, onChanged, triggerToast }: IncidentStoryProps) {
  const issue = incident.pod_report?.issue;
  const diagnosed = Boolean(issue?.root_cause || issue?.fix_plan || splitMessage(incident.message).cause);
  const ran = incident.fixes.some((f) => !['PENDING_APPROVAL', 'PULL_REQUEST', 'REJECTED', 'EXPIRED'].includes(f.status));
  return (
    <div className="zq-inc-story">
      <Step number={1} title="What happened" reached><Evidence incident={incident} /></Step>
      <Step number={2} title="Why" reached={diagnosed}><Diagnosis incident={incident} /></Step>
      <Step number={FIX_STEP} title="The fix" linked reached={incident.fixes.length > 0 || plannedFor(incident) !== null}>
        <IncidentFix incident={incident} canAct={canAct} onChanged={onChanged} triggerToast={triggerToast} />
      </Step>
      <Step number={4} title="The result" reached={ran || incident.status === 'RESOLVED'}><Result incident={incident} /></Step>
    </div>
  );
}
