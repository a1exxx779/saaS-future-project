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
import { problemWords } from '../utils/problemWords';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import IncidentCopilot from './IncidentCopilot';
import IncidentFixBar from './IncidentFixBar';
import IncidentOwner from './IncidentOwner';
import IncidentState from './IncidentState';
import IncidentStory from './IncidentStory';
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

/** Where the incident is, as part of a sentence. */
function Where({ incident }: { incident: Detail }) {
  const { pod_name: name, namespace, cluster_name: cluster } = incident;
  if (!name && !namespace) return <>The whole cluster <b>{cluster}</b></>;
  const kind = otherKind(incident.issue_type);
  return <>{name && <>{kind && `${kind} `}<b>{name}</b> in </>}<b>{namespace || 'default'}</b> on <b>{cluster}</b></>;
}

/** Since when, or how long it lasted. */
function when(incident: Detail): string {
  const duration = incidentDuration(incident);
  if (incident.status === 'ACTIVE') return duration ? `Open for ${duration}, since ${formatTime(incident.created_at)}` : 'Open. When it started isn’t known';
  if (!incident.resolved_at) return 'Resolved. When isn’t known';
  return duration ? `Lasted ${duration}, until ${formatTime(incident.resolved_at)}` : `Resolved ${formatTime(incident.resolved_at)}`;
}

/** One incident: how serious, where and since when, its story in four steps, and one press away the copilot and its timeline. */
export default function IncidentDetail({
  incidentId, user, refreshMs, clusters, clusterOpener, triggerToast,
}: IncidentDetailProps) {
  const [params] = useSearchParams();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState('');
  const [missing, setMissing] = useState(false);
  const [asking, setAsking] = useState(false); // the copilot, from its first opening on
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

  usePageTitle(detail && `${problemWords(detail.issue_type).title}: ${detail.pod_name || detail.cluster_name}`, TITLE_LEVEL.incident);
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
  const { title, term } = problemWords(detail.issue_type);
  const canAct = Boolean(user && user.role !== 'viewer');

  return (
    <article className="zq-page-card" aria-labelledby="incident-title">
      {back}
      {problem}
      <header className="zq-inc-head">
        <p className="zq-inc-badges"><IncidentState incident={detail} /></p>
        <div className="zq-inc-heading">
          <h2 id="incident-title" className="zq-inc-title">{title}</h2>
          {term && <span className="zq-attn-term">{term}</span>}
        </div>
        <p className="zq-inc-place"><Where incident={detail} />. {when(detail)}.</p>
        <div className="zq-inc-who"><span>Owner:</span><IncidentOwner incident={detail} user={user} onChanged={load} triggerToast={triggerToast} says="incident-owner-says" /></div>
        {user && user.role !== 'viewer' && <p id="incident-owner-says" className="zq-section-note">The owner is who looks into it, so that others know. Claiming it changes nothing in the cluster.</p>}
      </header>

      <div className="zq-inc-columns">
        <IncidentStory incident={detail} canAct={canAct} onChanged={load} triggerToast={triggerToast} />
        <div className="zq-inc-side">
          <details className="zq-inc-more" onToggle={(event) => { if (event.currentTarget.open) setAsking(true); }}>
            <summary>Ask the copilot about this incident</summary>
            {asking && <IncidentCopilot incident={detail} clusters={clusters} canAct={canAct} onChanged={load} triggerToast={triggerToast} />}
          </details>
          <details className="zq-inc-more">
            <summary>Timeline ({timeline.length})</summary>
            <ol className="zq-inc-timeline" aria-label="Timeline">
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
          </details>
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
        </div>
      </div>
      <IncidentFixBar incident={detail} />
    </article>
  );
}
