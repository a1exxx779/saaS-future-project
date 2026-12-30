import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowLeft, FileText, Layers } from 'lucide-react';
import type { FleetCluster } from '../hooks/useClusters';
import { TITLE_LEVEL, usePageTitle } from '../hooks/usePageTitle';
import type { TriggerToast } from '../hooks/useToast';
import type { IncidentDetail as Detail, UserResponse } from '../types/api';
import {
  callIncidentsApi, completeTimeline, describeEvent, formatTime, incidentDuration, messageOf,
  IncidentsApiError,
} from '../utils/incidents';
import { otherKind } from '../utils/problemKind';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import IncidentCopilot from './IncidentCopilot';
import IncidentFixBar from './IncidentFixBar';
import IncidentOwner from './IncidentOwner';
import IncidentStory from './IncidentStory';
import { SeverityBadge, StatusBadge } from './IncidentBadges';
import Placeholder, { IncidentShape } from './Placeholder';

export interface IncidentDetailProps {
  incidentId: string;
  user: UserResponse | null;
  refreshMs: number;
  clusters: FleetCluster[];
  /** Opens the incident's cluster; absent when that cluster isn't in the list. */
  clusterOpener: (clusterId: string) => (() => void) | undefined;
  triggerToast?: TriggerToast;
}

function savePostmortem(detail: Detail): void {
  const url = URL.createObjectURL(new Blob([detail.postmortem_markdown], { type: 'text/markdown;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `postmortem-${detail.id}.md`;
  a.click();
  URL.revokeObjectURL(url);
}

/** One incident: who has it, its story from the error to the result, the copilot to ask about it, and its timeline. */
export default function IncidentDetail({
  incidentId, user, refreshMs, clusters, clusterOpener, triggerToast,
}: IncidentDetailProps) {
  const [params] = useSearchParams();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState('');
  const [missing, setMissing] = useState(false);
  const request = useRef(0);

  const load = useCallback(async () => {
    const id = ++request.current;
    try {
      const data = await callIncidentsApi<Detail>(`/${encodeURIComponent(incidentId)}`);
      if (request.current !== id) return; // a later request answers instead
      setDetail(data);
      setMissing(false);
      setError('');
    } catch (err) {
      if (request.current !== id) return;
      setMissing(err instanceof IncidentsApiError && err.status === 404);
      setError(`Couldn't load this incident: ${messageOf(err)}`);
    }
  }, [incidentId]);

  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, refreshMs);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, load);
    return () => {
      request.current += 1;
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, load);
    };
  }, [load, refreshMs]);

  usePageTitle(detail && `${detail.issue_type}: ${detail.pod_name || detail.cluster_name}`, TITLE_LEVEL.incident);
  const list = new URLSearchParams(params); // the list this was opened from, with its filters
  list.delete('incident');
  const back = (
    <Link to={{ pathname: '/incidents', search: String(list) }} className="zq-inc-back">
      <ArrowLeft size={14} aria-hidden="true" /> All incidents
    </Link>
  );
  const problem = error && (
    <div className="zq-approvals-error" role="alert">
      <span>{error}</span>
      <button type="button" className="btn btn-secondary" onClick={load}>Try again</button>
    </div>
  );
  if (missing) {
    return (
      <div className="zq-page-card">
        {back}
        <p className="zq-approvals-error" role="alert">{error}</p>
        <p className="zq-inc-gone">
          This incident isn’t in your organization. It may have been deleted with its cluster, or belong to an organization you
          have another account for. You are signed in as {user?.email}.
        </p>
      </div>
    );
  }
  if (!detail) {
    return <div className="zq-page-card">{back}{problem || <Placeholder text="Loading the incident…"><IncidentShape /></Placeholder>}</div>;
  }

  const openCluster = clusterOpener(detail.cluster_id);
  const timeline = completeTimeline(detail, detail.timeline);
  const duration = incidentDuration(detail);
  const open = detail.status === 'ACTIVE';
  const canAct = Boolean(user && user.role !== 'viewer');

  return (
    <article className="zq-page-card" aria-labelledby="incident-title">
      {back}
      {problem}
      <header className="zq-inc-head">
        <div>
          <h2 id="incident-title" className="zq-inc-title">{detail.issue_type}</h2>
          <p className="zq-inc-pod">{otherKind(detail.issue_type) && `${otherKind(detail.issue_type)} `}{detail.pod_name || detail.cluster_name}</p>
        </div>
        <div className="zq-inc-badges">
          <StatusBadge status={detail.status} />
          <SeverityBadge severity={detail.severity} />
        </div>
      </header>

      <dl className="zq-inc-facts">
        <div><dt>Cluster</dt><dd>{detail.cluster_name}</dd></div>
        <div><dt>Namespace</dt><dd>{detail.namespace || 'default'}</dd></div>
        <div><dt>Detected</dt><dd>{formatTime(detail.created_at)}</dd></div>
        <div>
          <dt>{open ? 'Open for' : 'Resolved'}</dt>
          <dd>{open ? duration : `${formatTime(detail.resolved_at)}${duration ? ` (after ${duration})` : ''}`}</dd>
        </div>
        <div>
          <dt>Owner</dt>
          <dd><IncidentOwner incident={detail} user={user} onChanged={load} triggerToast={triggerToast} /></dd>
        </div>
      </dl>

      <div className="zq-inc-columns">
        <IncidentStory incident={detail} canAct={canAct} onChanged={load} triggerToast={triggerToast} />
        <div className="zq-inc-side">
          <IncidentCopilot incident={detail} clusters={clusters} canAct={canAct} onChanged={load} triggerToast={triggerToast} />
          <section aria-labelledby="incident-timeline-title">
            <h3 id="incident-timeline-title" className="zq-inc-section">Timeline</h3>
            <ol className="zq-inc-timeline">
              {timeline.map((event) => {
                const { label, tone, details } = describeEvent(event);
                return (
                  <li key={event.id} className={`is-${tone}`}>
                    <div className="zq-inc-event">
                      <strong>{label}</strong>
                      <time dateTime={event.ts}>{formatTime(event.ts)}</time>
                    </div>
                    {details && <p>{details}</p>}
                  </li>
                );
              })}
            </ol>
          </section>
        </div>
      </div>

      <div className="zq-inc-actions">
        {openCluster && (
          <button type="button" className="btn btn-secondary" onClick={openCluster}>
            <Layers size={14} aria-hidden="true" /> Open the cluster
          </button>
        )}
        <button type="button" className="btn btn-secondary" onClick={() => savePostmortem(detail)}>
          <FileText size={14} aria-hidden="true" /> Download postmortem
        </button>
      </div>
      <IncidentFixBar incident={detail} />
    </article>
  );
}
