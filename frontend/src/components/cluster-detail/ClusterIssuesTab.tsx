import React, { useId, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Layers,
  RefreshCw,
  Zap,
} from 'lucide-react';
import { apiFetch } from '../../api/client';
import { CRITICAL_PODS, isSilentAgent } from '../../utils/attention';
import { describeCommand, otherKind } from '../../utils/problemKind';
import { messageOf } from '../../utils/incidents';
import { classifyRemediationAction, confirmPlannedFix } from '../../utils/remediationClassifier';
import type { RemediationActionType } from '../../utils/remediationClassifier';
import { isMeasured } from '../../utils/usage';
import { count } from '../../utils/words';
import RestartImpactNote from '../RestartImpactNote';
import FixPlanNote from '../FixPlanNote';
import AiChecks from '../AiChecks';
import CommandBlock from '../CommandBlock';
import { CopyButton } from '../CopyValue';
import StateBadge from '../StateBadge';
import type { ClusterHealth } from '../../utils/clusterHealth';
import type { OpenedCluster, PodIssue, PodObservabilityContext, WorkloadSummary } from '../../types/api';

export type WorkloadView = 'failing' | 'all';
export type SendFix = (podName: string, namespace: string, action: RemediationActionType) => void;

/** A pod in the list of all pods. Null: the agent doesn't report it for a failing one. */
type ListedPod = Pick<WorkloadSummary, 'pod_name' | 'namespace' | 'status' | 'memory_pct' | 'restart_count' | 'isWarning'> & {
  ready: string | null;
};

const BUILT_IN = 'Built-in diagnosis';
const isByAi = (provider?: string | null): boolean => Boolean(provider && !provider.startsWith(BUILT_IN));

/** The command for an issue: the backend plan's, or a describe to start from when there is no plan yet. */
const fixCommandFor = (issue: PodIssue): string => issue.kubectl_fix_cmd || issue.fix_plan?.command || describeCommand(issue);

const healthOf = (issue: PodIssue): ClusterHealth => (CRITICAL_PODS.includes(issue.status) ? 'critical' : 'warning');

/** The server's own entry for a cluster it hears nothing from, or can't reach. It isn't a pod. */
const notAPod = (issue: PodIssue): boolean => isSilentAgent(issue) || issue.status === 'Unreachable';

/** Says where a pod's fix goes, above every list with fix buttons. */
const SENDS = 'pod-fix-sends';

/** Runs the fix planned for a pod. Disabled when no automatic fix would help. `does`: the id of the text that says what it does. */
function FixButton({ issue, onFix, does, disabled = false, small = false }: { issue: PodIssue; onFix: SendFix; does: string; disabled?: boolean; small?: boolean }) {
  const fix = classifyRemediationAction(issue);
  return (
    <button
      type="button"
      className={`btn ${small ? 'btn-secondary zq-btn-sm' : fix.plan?.already_tried ? 'btn-secondary' : 'btn-primary'}`}
      onClick={() => {
        if (fix.action && confirmPlannedFix(fix.plan)) onFix(issue.pod_name, issue.namespace, fix.action);
      }}
      disabled={disabled || !fix.automatic}
      aria-describedby={fix.automatic ? `${does} ${SENDS}` : does}
    >
      <Zap size={14} aria-hidden="true" />
      <span>{fix.label}</span>
    </button>
  );
}

const measured = (value: number | null | undefined, unit: string): string => (isMeasured(value) ? `${value}${unit}` : 'not measured');

function PodMetrics({ data }: { data: PodObservabilityContext }) {
  if (!data.enabled) {
    return <p>Prometheus and Loki are off for this organization. An admin can turn them on under <strong>Settings</strong>, <strong>AI and data sources</strong>.</p>;
  }
  const { prometheus, loki } = data;
  return (
    <>
      {prometheus && (
        <p>
          <strong>Prometheus, last {prometheus.window_minutes || 15} minutes:</strong>{' '}
          {prometheus.ok
            ? `CPU ${measured(prometheus.cpu_cores_rate, ' cores')}, memory ${measured(prometheus.memory_working_set_mb, ' MB')}, restarts ${measured(prometheus.restarts_delta, '')}`
            : (prometheus.error || 'It has no data for this pod.')}
        </p>
      )}
      {loki && (
        <div>
          <strong>Loki, {count(loki.line_count || 0, 'line', 'lines')}</strong>
          {Array.isArray(loki.lines) && loki.lines.length > 0
            ? <pre className="zq-log-pre" role="region" aria-label="Log lines from Loki" tabIndex={0}>{loki.lines.join('\n')}</pre>
            : <p>{loki.error || 'It has no log lines for this pod.'}</p>}
        </div>
      )}
    </>
  );
}

/** What Prometheus and Loki know about a pod, asked for with a button. */
function PodObservability({ clusterId, issue }: { clusterId?: string; issue: PodIssue }) {
  const [state, setState] = useState<{ loading?: boolean; data?: PodObservabilityContext; error?: string } | null>(null);
  const load = async () => {
    if (!clusterId) return;
    setState({ loading: true });
    try {
      const query = `pod_name=${encodeURIComponent(issue.pod_name || 'workload')}&namespace=${encodeURIComponent(issue.namespace || 'default')}`;
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/observability-context?${query}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setState({ data });
    } catch (err) {
      setState({ error: messageOf(err) || 'The metrics and logs could not be loaded.' });
    }
  };
  return (
    <div className="zq-pod-metrics">
      <button type="button" className="btn btn-secondary zq-btn-sm" onClick={load} disabled={state?.loading}>
        {state?.loading ? <RefreshCw size={12} className="spin" aria-hidden="true" /> : <Activity size={12} aria-hidden="true" />}
        <span>{state?.loading ? 'Loading…' : 'Metrics and logs from Prometheus and Loki'}</span>
      </button>
      {state?.error && <p className="zq-form-error" role="alert">{state.error}</p>}
      {state?.data && <PodMetrics data={state.data} />}
    </div>
  );
}

function Diagnosis({ issue }: { issue: PodIssue }) {
  const provider = issue.ai_provider || '';
  // An LLM diagnosis adds detail; the built-in one is the plan's problem, already shown above.
  const cause = issue.root_cause && issue.root_cause !== issue.fix_plan?.problem ? issue.root_cause : '';
  const affects = Array.isArray(issue.blast_radius) ? issue.blast_radius.join(', ') : issue.blast_radius;
  return (
    <>
      <div className="zq-between">
        <h4 className="zq-diagnosis-title"><Bot size={16} aria-hidden="true" /> Diagnosis</h4>
        {provider && <span className={`badge ${isByAi(provider) ? 'zq-badge-ai' : 'badge-offline'}`}>{provider}</span>}
      </div>
      {issue.auto_heal_throttled && (
        <p className="zq-form-warning">
          <AlertTriangle size={14} aria-hidden="true" /> Automatic fixes are paused for this pod: it kept crashing within 10 minutes. Somebody should look at it.
        </p>
      )}
      {cause
        ? <p><strong>Cause:</strong> {cause}</p>
        : <p>{issue.message || 'No error message was reported.'}</p>}
      {cause && affects && <p><strong>It affects:</strong> {affects}</p>}
      <AiChecks checks={issue.ai_checks} />
    </>
  );
}

function IssueCard({ clusterId, issue, onFix, healing }: { clusterId?: string; issue: PodIssue; onFix: SendFix | null; healing: boolean }) {
  const does = useId();
  const silent = notAPod(issue);
  const fix = classifyRemediationAction(issue);
  const kind = otherKind(issue.status);
  const facts = silent ? [] : [
    kind,
    issue.namespace && `in ${issue.namespace}`,
    !kind && count(issue.restart_count ?? 0, 'restart', 'restarts'),
    issue.deployment_revision && `revision ${issue.deployment_revision}`,
    issue.configmap_refs && issue.configmap_refs.length > 0 && `uses ${issue.configmap_refs.join(', ')}`,
  ].filter(Boolean);
  return (
    <li className="zq-issue-card">
      <div className="zq-issue-head">
        <div>
          <StateBadge health={silent ? 'offline' : healthOf(issue)}>{issue.status}</StateBadge>
          <h3>{silent ? 'ZELQORA gets no data from this cluster' : issue.pod_name}</h3>
          {facts.length > 0 && <p className="zq-section-note">{facts.join(', ')}</p>}
          {issue.running_again && (
            <p className="zq-section-note">It is running again for now. ZELQORA calls it healthy once it has run for 5 minutes without a crash.</p>
          )}
        </div>
        {!silent && onFix && <FixButton issue={issue} onFix={onFix} does={does} disabled={healing} />}
      </div>
      <FixPlanNote plan={issue.fix_plan} proposal={issue.runbook_proposal} fixId={does} />
      <RestartImpactNote impact={fix.automatic ? issue.restart_impact : null} />
      {!silent && !onFix && fix.automatic && <p className="zq-section-note">An operator or an admin can send it.</p>}

      {silent ? <CommandBlock label="the command" command={fixCommandFor(issue)} /> : (
      <div className={`zq-diagnosis ${isByAi(issue.ai_provider) ? 'zq-diagnosis--ai' : ''}`}>
        <Diagnosis issue={issue} />
        {issue.log_tail && (
          <details className="zq-details-log">
            <summary>Last log lines{issue.container_name ? ` of ${issue.container_name}` : ''}</summary>
            <div className="zq-details-log-body">
              {/* Reachable with the keyboard, because it scrolls. */}
              <pre className="zq-log-pre" role="region" aria-label="Last log lines" tabIndex={0}>{issue.log_tail}</pre>
            </div>
          </details>
        )}
        {issue.recent_events && issue.recent_events.length > 0 && (
          <details className="zq-details-log">
            <summary>Kubernetes events ({issue.recent_events.length})</summary>
            <div className="zq-details-log-body">
              <ul className="zq-ai-checks">{issue.recent_events.map((event, i) => <li key={i}>{event}</li>)}</ul>
            </div>
          </details>
        )}
        {!kind && <PodObservability clusterId={clusterId} issue={issue} />}
        <CommandBlock label="the command" command={fixCommandFor(issue)} />
      </div>
      )}
    </li>
  );
}

const stateTitle = (stale: boolean) => (stale ? 'State in the last report' : 'State');

/** The state of a pod the agent reports without a problem. */
function podState(pod: ListedPod): [ClusterHealth, string] {
  if (pod.isWarning) return ['warning', 'Memory nearly full'];
  const status = pod.status || 'Not known';
  if (status !== 'Running') return ['offline', status === 'Succeeded' ? 'Finished' : status];
  return String(pod.ready ?? '').startsWith('0/') ? ['warning', 'Running, not ready'] : ['healthy', 'Running'];
}

function PodRow({ pod, issue, onFix, healing, stale }: { pod: ListedPod; issue: PodIssue | null; onFix: SendFix | null; healing: boolean; stale: boolean }) {
  const does = useId();
  const [health, label]: [ClusterHealth, string] = issue ? [healthOf(issue), issue.status] : podState(pod);
  const fix = issue && onFix ? classifyRemediationAction(issue) : null;
  return (
    <tr>
      <td><strong>{pod.pod_name}</strong></td>
      <td data-label="Namespace">{pod.namespace}</td>
      <td data-label={stateTitle(stale)}><StateBadge health={stale && health === 'healthy' ? 'offline' : health}>{label}</StateBadge></td>
      <td data-label="Ready">{pod.ready ?? <span className="zq-inc-muted">Not reported</span>}</td>
      <td data-label="Memory">{pod.memory_pct == null ? <span className="zq-inc-muted">Not measured</span> : `${pod.memory_pct}% of what it asks for`}</td>
      <td data-label="Restarts">{pod.restart_count ?? 0}</td>
      <td data-label="Look into it">
        {issue && onFix && fix?.automatic
          ? <div className="zq-pod-fix"><p id={does} className="zq-inc-muted">{fix.description}</p><FixButton issue={issue} onFix={onFix} does={does} disabled={healing} small /></div>
          : <CopyButton label={`the command for ${pod.pod_name}`} value={describeCommand(pod)} text="kubectl describe" className="zq-btn-sm" />}
      </td>
    </tr>
  );
}

export interface ClusterIssuesTabProps {
  cluster: Pick<OpenedCluster, 'cluster_id' | 'id' | 'is_mock' | 'total_pods' | 'issues' | 'workloads' | 'not_checked' | 'connection_mode'>;
  workloadView: WorkloadView;
  setWorkloadView: (view: WorkloadView) => void;
  workloadSearch: string;
  setWorkloadSearch: (search: string) => void;
  /** Null for somebody who may not send fixes. */
  handleSelfHeal: SendFix | null;
  healing?: boolean;
  /** The cluster stopped reporting: what was fine in its last report may not be now. */
  stale?: boolean;
}

export function ClusterIssuesTab({
  cluster,
  workloadView,
  setWorkloadView,
  workloadSearch,
  setWorkloadSearch,
  handleSelfHeal,
  healing = false,
  stale = false,
}: ClusterIssuesTabProps) {
  const clusterId = cluster.cluster_id || cluster.id;
  const issues = cluster.issues || [];
  const failing = issues.filter((issue) => !notAPod(issue));
  const all: { issue: PodIssue | null; pod: ListedPod }[] = [
    ...failing.filter((issue) => !otherKind(issue.status)).map((issue) => ({ issue, pod: { ...issue, namespace: issue.namespace || 'default', ready: null, memory_pct: null } })),
    ...(cluster.workloads || []).map((pod) => ({ issue: null, pod })),
  ];
  const search = workloadSearch.trim();
  const words = search.toLowerCase();
  const shown = words
    ? all.filter(({ pod }) => [pod.pod_name, pod.namespace, pod.status].some((text) => String(text || '').toLowerCase().includes(words)))
    : all;
  // A cluster that is silent or can't be reached says so itself: nothing in it is checked now.
  const notChecked = failing.length === issues.length ? cluster.not_checked || [] : [];
  const missing = cluster.is_mock ? 0 : (cluster.total_pods || 0) - all.length;

  return (
    <div>
      <div className="zq-dialog-bar">
        <div className="zq-segmented" role="group" aria-label="Pods to show">
          <button type="button" aria-pressed={workloadView === 'failing'} onClick={() => setWorkloadView('failing')}>
            <AlertTriangle size={14} aria-hidden="true" />
            <span>Failing ({failing.length})</span>
          </button>
          <button type="button" aria-pressed={workloadView === 'all'} onClick={() => setWorkloadView('all')}>
            <Layers size={14} aria-hidden="true" />
            <span>All pods ({all.length})</span>
          </button>
        </div>
        {workloadView === 'all' && all.length > 0 && (
          <input
            type="search"
            className="form-input"
            value={workloadSearch}
            onChange={(e) => setWorkloadSearch(e.target.value)}
            placeholder="Pod or namespace"
            aria-label="Search the pods"
          />
        )}
      </div>

      {handleSelfHeal && failing.some((issue) => classifyRemediationAction(issue).automatic) && (
        <p id={SENDS} className="zq-inc-text zq-dialog-explains">
          {cluster.is_mock ? 'A pod’s own button only simulates the fix, because this is a demo cluster.'
            : 'A pod’s own button sends only that fix. It waits for an approval too, if the rules ask for one.'}
        </p>
      )}

      {workloadView === 'failing' && issues.length > 0 && (
        <ul className="zq-issue-list">
          {issues.map((issue, idx) => (
            <IssueCard key={idx} clusterId={clusterId} issue={issue} onFix={handleSelfHeal} healing={healing} />
          ))}
        </ul>
      )}

      {workloadView === 'failing' && issues.length === 0 && (
        <div className={`zq-healthy-empty ${stale ? 'is-unknown' : ''}`}>
          {stale ? <Clock size={32} aria-hidden="true" /> : <CheckCircle2 size={32} aria-hidden="true" />}
          <strong>{stale ? 'What is failing now isn’t known' : 'Nothing is failing'}</strong>
          <p>
            The last report shows no failing pod, no failed job, no volume that is almost full, no Service without pods, no route to a missing Service and no certificate that expires soon.
            {stale && ' The cluster stopped reporting after it.'}
          </p>
          {all.length > 0 && (
            <button type="button" className="btn btn-secondary" onClick={() => setWorkloadView('all')}>
              <Layers size={14} aria-hidden="true" />
              <span>Show all pods ({all.length})</span>
            </button>
          )}
        </div>
      )}

      {/* The agent's own waits (push_agent.py), so that a normal start isn't an alarm. */}
      {workloadView === 'failing' && !stale && !cluster.is_mock && cluster.connection_mode !== 'direct' && (
        <p className="zq-section-note zq-waits">
          Some problems normally count only after a wait: a pod that can’t start after 2 minutes, a new one that isn’t ready after 5. A crash counts with the next report.
        </p>
      )}

      {workloadView === 'failing' && notChecked.length > 0 && (
        <div className="zq-not-checked">
          <strong>Not checked in this cluster</strong>
          <ul>{notChecked.map((reason) => <li key={reason}>{reason}</li>)}</ul>
        </div>
      )}

      {workloadView === 'all' && shown.length === 0 && (
        <p className="zq-empty-cell">
          {all.length > 0
            ? `No pods match “${search}”.`
            : cluster.is_mock ? 'The demo data has no list of pods.' : 'The last report has no list of pods.'}
        </p>
      )}

      {workloadView === 'all' && shown.length > 0 && (
        <>
          {missing > 0 && (
            <p className="zq-section-note">
              The cluster has {count(cluster.total_pods, 'pod', 'pods')}. The agent lists every failing one and the first 50 of the others.
            </p>
          )}
          <table className="data-table zq-stack-table zq-dialog-table zq-pods-table" aria-label="Pods">
            <thead>
              <tr>{['Pod', 'Namespace', stateTitle(stale), 'Ready', 'Memory', 'Restarts', 'Look into it'].map((title) => <th key={title}>{title}</th>)}</tr>
            </thead>
            <tbody>
              {shown.map(({ pod, issue }, idx) => <PodRow key={idx} pod={pod} issue={issue} onFix={handleSelfHeal} healing={healing} stale={stale} />)}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
