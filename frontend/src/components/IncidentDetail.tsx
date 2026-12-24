import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, FileText, Layers, ShieldAlert } from 'lucide-react';
import type { TriggerToast } from '../hooks/useToast';
import type { IncidentDetail as Detail, UserResponse } from '../types/api';
import {
  callIncidentsApi, completeTimeline, describeEvent, formatTime, incidentDuration, isWaitingForApproval, messageOf, splitMessage,
} from '../utils/incidents';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import IncidentOwner from './IncidentOwner';
import { SeverityBadge, StatusBadge } from './IncidentBadges';

export interface IncidentDetailProps {
  incidentId: string;
  user: UserResponse | null;
  refreshMs: number;
  /** Opens the incident's cluster; absent when that cluster isn't in the list. */
  clusterOpener: (clusterId: string) => (() => void) | undefined;
  onOpenApprovals: () => void;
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

/** One incident: what failed, who has it, and everything that happened to it, in order. */
export default function IncidentDetail({
  incidentId, user, refreshMs, clusterOpener, onOpenApprovals, triggerToast,
}: IncidentDetailProps) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState('');
  const request = useRef(0);

  const load = useCallback(async () => {
    const id = ++request.current;
    try {
      const data = await callIncidentsApi<Detail>(`/${encodeURIComponent(incidentId)}`);
      if (request.current !== id) return; // a later request answers instead
      setDetail(data);
      setError('');
    } catch (err) {
      if (request.current === id) setError(`Couldn't load this incident: ${messageOf(err)}`);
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

  const back = (
    <Link to="/incidents" className="zq-inc-back">
      <ArrowLeft size={14} aria-hidden="true" /> All incidents
    </Link>
  );
  const problem = error && (
    <div className="zq-approvals-error" role="alert">
      <span>{error}</span>
      <button type="button" className="btn btn-secondary" onClick={load}>Try again</button>
    </div>
  );
  if (!detail) {
    return <div className="zq-page-card">{back}{problem || <p className="zq-empty-cell" role="status">Loading the incident…</p>}</div>;
  }

  const { message, cause } = splitMessage(detail.message);
  const openCluster = clusterOpener(detail.cluster_id);
  const timeline = completeTimeline(detail, detail.timeline);
  const duration = incidentDuration(detail);
  const open = detail.status === 'ACTIVE';

  return (
    <article className="zq-page-card" aria-labelledby="incident-title">
      {back}
      {problem}
      <header className="zq-inc-head">
        <div>
          <h2 id="incident-title" className="zq-inc-title">{detail.issue_type}</h2>
          <p className="zq-inc-pod">{detail.pod_name || detail.cluster_name}</p>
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

      {open && isWaitingForApproval(detail.timeline) && (
        <div className="zq-inc-waiting">
          <ShieldAlert size={16} aria-hidden="true" />
          <span>A fix for this pod is waiting for approval.</span>
          <button type="button" className="btn btn-primary zq-inc-btn-sm" onClick={onOpenApprovals}>Review it</button>
        </div>
      )}

      {cause && <section><h3 className="zq-inc-section">Likely cause</h3><p className="zq-inc-text">{cause}</p></section>}
      {message && <section><h3 className="zq-inc-section">Error message</h3><p className="zq-inc-text zq-inc-mono">{message}</p></section>}

      <section>
        <h3 className="zq-inc-section">Timeline</h3>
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
    </article>
  );
}
