import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  Layers,
  PlusCircle,
  RefreshCw,
  Search,
  Zap,
} from 'lucide-react';
import { apiFetch } from '../../api/client';
import { classifyRemediationAction, confirmPlannedFix } from '../../utils/remediationClassifier';
import { inferDeploymentName } from '../../utils/deploymentName';
import RestartImpactNote from '../RestartImpactNote';
import FixPlanNote from '../FixPlanNote';
import AiChecks from '../AiChecks';

const BASE_HEALTHY_WORKLOADS = [
  { namespace: 'kube-system', pod_name: 'coredns-7c65d6cfc9-w82la', ready: '2/2', status: 'Running', memory_pct: 24, restart_count: 0, age: '14d' },
  { namespace: 'kube-system', pod_name: 'kube-proxy-m49k2', ready: '1/1', status: 'Running', memory_pct: 18, restart_count: 0, age: '14d' },
  { namespace: 'ingress-nginx', pod_name: 'ingress-nginx-controller-6d74', ready: '1/1', status: 'Running', memory_pct: 42, restart_count: 0, age: '6d' },
  { namespace: 'monitoring', pod_name: 'prometheus-server-5f8b9', ready: '1/1', status: 'Warning', memory_pct: 89, restart_count: 1, isWarning: true, warningMsg: 'High OOM Risk (Memory at 89% of limit)', age: '3d' },
  { namespace: 'default', pod_name: 'postgres-db-primary-0', ready: '1/1', status: 'Running', memory_pct: 64, restart_count: 0, age: '22d' },
  { namespace: 'default', pod_name: 'redis-cache-master-0', ready: '1/1', status: 'Running', memory_pct: 32, restart_count: 0, age: '22d' },
  { namespace: 'default', pod_name: 'frontend-web-7bc9a', ready: '3/3', status: 'Running', memory_pct: 38, restart_count: 0, age: '1d' },
  { namespace: 'default', pod_name: 'auth-service-v2-8d4e', ready: '2/2', status: 'Running', memory_pct: 45, restart_count: 0, age: '4d' },
];

/** The command for an issue: the backend plan's, or a describe to start from when there is no plan yet. */
function fixCommandFor(issue) {
  return issue.kubectl_fix_cmd || issue.fix_plan?.command || `kubectl describe pod ${issue.pod_name} -n ${issue.namespace || 'default'}`;
}

export function ClusterIssuesTab({
  cluster,
  workloadView,
  setWorkloadView,
  workloadSearch,
  setWorkloadSearch,
  copiedCmd,
  handleCopyCmd,
  handleSelfHeal,
}) {
  const [obsContextByPod, setObsContextByPod] = useState({});
  const clusterId = cluster.cluster_id || cluster.id;

  const handleLoadPodObservabilityContext = async (issue) => {
    if (!clusterId) return;
    const ns = issue.namespace || 'default';
    const pod = issue.pod_name || 'workload';
    const key = `${ns}/${pod}`;
    setObsContextByPod((prev) => ({ ...prev, [key]: { loading: true, data: null, error: null } }));
    try {
      const res = await apiFetch(
        `/api/v1/clusters/${encodeURIComponent(clusterId)}/observability-context?pod_name=${encodeURIComponent(pod)}&namespace=${encodeURIComponent(ns)}`
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setObsContextByPod((prev) => ({ ...prev, [key]: { loading: false, data, error: null } }));
    } catch (err) {
      setObsContextByPod((prev) => ({
        ...prev,
        [key]: { loading: false, data: null, error: err.message || 'Unable to query observability context.' },
      }));
    }
  };
  const failingWorkloads = (cluster.issues || []).map((issue) => ({
    namespace: issue.namespace || 'default',
    pod_name: issue.pod_name || 'workload',
    ready: null, // not reported per pod for failing workloads; shown as "—" rather than guessed
    status: issue.status || 'CrashLoopBackOff',
    memory_pct: null,
    restart_count: issue.restart_count ?? 0,
    isCrash: true,
    age: null,
    issueRef: issue,
  }));

  const healthyWorkloads =
    cluster.workloads && cluster.workloads.length > 0
      ? cluster.workloads
      : cluster.is_mock === true // sample workloads only for demo sandboxes, never for a real cluster
        ? BASE_HEALTHY_WORKLOADS
        : [];

  const allWorkloads = [...failingWorkloads, ...healthyWorkloads];
  const filteredWorkloads = allWorkloads.filter((w) => {
    if (!workloadSearch.trim()) return true;
    const q = workloadSearch.toLowerCase();
    return (
      String(w.pod_name || '').toLowerCase().includes(q) ||
      String(w.namespace || '').toLowerCase().includes(q) ||
      String(w.status || '').toLowerCase().includes(q)
    );
  });

  return (
    <div>
      <div className="zq-toolbar">
        <div className="zq-segmented">
          <button
            type="button"
            onClick={() => setWorkloadView('failing')}
            className={`zq-segmented-btn ${workloadView === 'failing' ? 'zq-segmented-btn--danger-active' : ''}`}
          >
            <AlertTriangle size={13} />
            <span>Failing Pods ({failingWorkloads.length})</span>
          </button>

          <button
            type="button"
            onClick={() => setWorkloadView('all')}
            className={`zq-segmented-btn ${workloadView === 'all' ? 'zq-segmented-btn--healthy-active' : ''}`}
          >
            <Layers size={13} />
            <span>All Fleet Workloads ({allWorkloads.length})</span>
          </button>
        </div>

        {workloadView === 'all' && (
          <div className="zq-search-inline">
            <Search size={14} color="var(--text-muted)" />
            <input
              type="text"
              value={workloadSearch}
              onChange={(e) => setWorkloadSearch(e.target.value)}
              placeholder="Search pod or namespace..."
              aria-label="Search workloads"
            />
          </div>
        )}
      </div>

      {workloadView === 'failing' && (
        <div>
          {cluster.issues && cluster.issues.length > 0 ? (
            <div className="zq-stack">
              {cluster.issues.map((issue, idx) => {
                const issueRemediation = classifyRemediationAction(issue);
                const fixCmd = fixCommandFor(issue);

                return (
                  <div key={idx} className="zq-issue-card">
                    <div className="zq-between-start" style={{ marginBottom: 'var(--space-3)' }}>
                      <div>
                        <span
                          className="zq-row"
                          style={{
                            display: 'inline-flex',
                            color: 'var(--status-critical)',
                            fontWeight: 700,
                            fontSize: '1.05rem',
                          }}
                        >
                          <AlertTriangle size={18} />
                          <span>{issue.status}</span>
                        </span>
                        <span style={{ marginLeft: '10px', color: 'var(--text-muted)', fontSize: 'var(--text-sm)' }}>
                          in namespace <em>{issue.namespace}</em> • Restarts: {issue.restart_count}
                        </span>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)', marginTop: 'var(--space-1)', fontSize: '1rem', display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                          <span>{issue.pod_name}</span>
                          {issue.deployment_revision && (
                            <span className="badge" style={{ fontSize: 'var(--text-2xs)', background: 'rgba(var(--rgb-cyan-500), 0.14)', border: '1px solid rgba(var(--rgb-cyan-500), 0.35)', color: 'var(--color-cyan-300)' }}>
                              rev #{issue.deployment_revision}
                            </span>
                          )}
                          {Array.isArray(issue.configmap_refs) && issue.configmap_refs.length > 0 && (
                            <span className="badge" style={{ fontSize: 'var(--text-2xs)', background: 'rgba(var(--rgb-violet-500), 0.14)', border: '1px solid rgba(var(--rgb-violet-500), 0.35)', color: 'var(--color-violet-200)' }}>
                              cm: {issue.configmap_refs.join(', ')}
                            </span>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => {
                          if (confirmPlannedFix(issueRemediation.plan)) {
                            handleSelfHeal(issue.pod_name, issue.namespace, issueRemediation.action);
                          }
                        }}
                        disabled={!issueRemediation.automatic}
                        style={{
                          background: issueRemediation.badgeColor,
                          boxShadow: issueRemediation.boxShadow,
                          fontSize: '0.8rem',
                        }}
                        title={issueRemediation.description}
                      >
                        <Zap size={14} />
                        <span>{issueRemediation.label}</span>
                      </button>
                    </div>
                    <FixPlanNote plan={issue.fix_plan} proposal={issue.runbook_proposal} />
                    <RestartImpactNote impact={issueRemediation.automatic ? issue.restart_impact : null} />

                    <div className="zq-ai-box">
                      <div className="zq-between" style={{ marginBottom: 'var(--space-2)' }}>
                        <div className="zq-row" style={{ fontSize: 'var(--text-sm)', color: 'var(--color-blue-400)', fontWeight: 600 }}>
                          <Bot size={18} color="var(--accent-cyan)" />
                          <span>AI Root-Cause Diagnosis & SRE Action:</span>
                        </div>
                        {issue.ai_provider && (
                          <span
                            className="badge"
                            style={{
                              fontSize: 'var(--text-2xs)',
                              background: 'rgba(var(--rgb-indigo-500), 0.2)',
                              border: '1px solid rgba(var(--rgb-indigo-500), 0.4)',
                              color: 'var(--color-indigo-300)',
                            }}
                          >
                            <span aria-hidden="true">✨</span> {issue.ai_provider}
                          </span>
                        )}
                      </div>

                      {issue.auto_heal_throttled && (
                        <div
                          className="zq-row"
                          style={{
                            background: 'var(--status-warning-bg)',
                            border: '1px solid var(--status-warning-border)',
                            borderRadius: 'var(--radius-xs)',
                            padding: '6px 10px',
                            marginBottom: 'var(--space-2)',
                            fontSize: '0.76rem',
                            color: 'var(--status-warning-fg)',
                            fontWeight: 600,
                          }}
                        >
                          <AlertTriangle size={13} color="var(--status-warning)" />
                          <span>Auto-Heal Cooldown Active: Pod escalated to SRE after repeated crashes within 10m</span>
                        </div>
                      )}

                      {/* An LLM diagnosis adds detail; the built-in one is the plan's problem, already shown above. */}
                      {issue.root_cause && issue.root_cause !== issue.fix_plan?.problem ? (
                        <div style={{ marginBottom: '10px', fontSize: 'var(--text-sm)', lineHeight: 1.45 }}>
                          <div style={{ color: 'var(--color-slate-200)', marginBottom: 'var(--space-1)' }}>
                            <strong style={{ color: 'var(--color-blue-300)' }}>Root Cause:</strong> {issue.root_cause}
                          </div>
                          {issue.blast_radius && issue.blast_radius.length > 0 && (
                            <div style={{ marginTop: 'var(--space-1)', fontSize: 'var(--text-xs)', color: 'var(--color-red-400)' }}>
                              <span aria-hidden="true">⚠️</span> <strong>Blast Radius:</strong>{' '}
                              {Array.isArray(issue.blast_radius) ? issue.blast_radius.join(', ') : issue.blast_radius}
                            </div>
                          )}
                        </div>
                      ) : (
                        <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-primary)', marginBottom: '10px' }}>
                          {issue.message || 'No error message was reported for this pod.'}
                        </p>
                      )}

                      <AiChecks checks={issue.ai_checks} />

                      {issue.log_tail && (
                        <details className="zq-details-log">
                          <summary style={{ color: 'var(--status-warning)' }}>
                            <span aria-hidden="true">📋</span> Live Container Crash Logs ({issue.container_name || 'container'} stdout/stderr tail)
                          </summary>
                          <div className="zq-details-log-body">
                            <pre className="zq-log-pre">{issue.log_tail}</pre>
                          </div>
                        </details>
                      )}

                      {issue.recent_events && issue.recent_events.length > 0 && (
                        <details className="zq-details-log">
                          <summary style={{ color: 'var(--text-secondary)', fontWeight: 500 }}>
                            ⏱️ Recent Pod Events ({issue.recent_events.length})
                          </summary>
                          <div className="zq-details-log-body">
                            <ul style={{ margin: 0, paddingLeft: 'var(--space-4)', fontSize: '0.74rem', color: 'var(--status-offline-fg)', lineHeight: 1.4 }}>
                              {issue.recent_events.map((evt, eIdx) => (
                                <li key={eIdx}>{evt}</li>
                              ))}
                            </ul>
                          </div>
                        </details>
                      )}

                      {(() => {
                        const podKey = `${issue.namespace || 'default'}/${issue.pod_name || 'workload'}`;
                        const obsState = obsContextByPod[podKey];
                        return (
                          <div style={{ marginBottom: '10px' }}>
                            <div className="zq-between" style={{ marginBottom: obsState ? '8px' : 0 }}>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                onClick={() => handleLoadPodObservabilityContext(issue)}
                                disabled={obsState?.loading}
                                style={{ padding: '4px 10px', fontSize: 'var(--text-2xs)' }}
                              >
                                {obsState?.loading ? <RefreshCw size={12} className="spin" /> : <Activity size={12} color="var(--accent-cyan)" />}
                                <span>{obsState?.loading ? 'Querying Prometheus & Loki...' : 'Live Prometheus & Loki Context'}</span>
                              </button>
                            </div>
                            {obsState?.error && (
                              <div style={{ fontSize: '0.76rem', color: 'var(--color-red-300)', background: 'rgba(var(--rgb-red-500), 0.1)', border: '1px solid rgba(var(--rgb-red-500), 0.3)', borderRadius: '6px', padding: '8px 10px' }}>
                                {obsState.error}
                              </div>
                            )}
                            {obsState?.data && (
                              <div style={{ background: 'rgba(var(--rgb-black), 0.45)', border: '1px solid var(--border-color)', borderRadius: '6px', padding: '8px 10px', fontSize: '0.76rem' }}>
                                {!obsState.data.enabled ? (
                                  <span className="zq-text-muted">
                                    Prometheus / Loki enrichment is disabled for this organization. Configure endpoints in <strong>Settings → Prometheus &amp; Loki AI Diagnosis Context</strong>.
                                  </span>
                                ) : (
                                  <div className="zq-stack-sm">
                                    {obsState.data.prometheus && (
                                      <div style={{ color: 'var(--color-blue-300)', fontFamily: 'var(--font-mono)' }}>
                                        <strong>Prometheus ({obsState.data.prometheus.window_minutes || 15}m):</strong>{' '}
                                        {obsState.data.prometheus.ok
                                          ? `CPU rate=${obsState.data.prometheus.cpu_cores_rate ?? 'n/a'} cores • WorkingSet=${obsState.data.prometheus.memory_working_set_mb ?? 'n/a'} MB • Restarts Δ=${obsState.data.prometheus.restarts_delta ?? 0}`
                                          : (obsState.data.prometheus.error || 'No metric series returned')}
                                      </div>
                                    )}
                                    {obsState.data.loki && (
                                      <div>
                                        <div style={{ color: 'var(--color-violet-300)', fontWeight: 600, marginBottom: '4px' }}>
                                          Loki Historical Logs ({obsState.data.loki.line_count || 0} lines):
                                        </div>
                                        {Array.isArray(obsState.data.loki.lines) && obsState.data.loki.lines.length > 0 ? (
                                          <pre className="zq-log-pre" style={{ color: 'var(--color-slate-200)' }}>
                                            {obsState.data.loki.lines.join('\n')}
                                          </pre>
                                        ) : (
                                          <span className="zq-text-muted">{obsState.data.loki.error || 'No matching LogQL streams.'}</span>
                                        )}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })()}

                      <div className="zq-code-row">
                        <code>{fixCmd}</code>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => handleCopyCmd(fixCmd, idx)}
                          style={{ padding: '4px 10px', fontSize: 'var(--text-2xs)', flexShrink: 0 }}
                        >
                          {copiedCmd === idx ? <Check size={14} color="var(--status-healthy)" /> : <Copy size={14} />}
                          <span>{copiedCmd === idx ? 'Copied!' : 'Copy command'}</span>
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="zq-healthy-empty">
              <CheckCircle2 size={36} color="var(--status-healthy)" style={{ margin: '0 auto 10px' }} />
              <p style={{ fontSize: 'var(--text-lg)', color: 'var(--status-healthy)', fontWeight: 600 }}>
                <span aria-hidden="true">🎉</span> Zero pod crashes or errors detected!
              </p>
              <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginTop: 'var(--space-1)' }}>
                All running pods in this cluster are healthy with green SLO availability.
              </p>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setWorkloadView('all')}
                style={{
                  marginTop: 'var(--space-4)',
                  fontSize: '0.82rem',
                  borderColor: 'var(--status-healthy)',
                  color: 'var(--text-code)',
                }}
              >
                <Layers size={14} />
                <span>Inspect All Running Workloads ({allWorkloads.length})</span>
              </button>
            </div>
          )}
        </div>
      )}

      {workloadView === 'all' && (
        <div className="zq-table-shell">
          <table className="data-table" style={{ margin: 0 }}>
            <thead>
              <tr>
                <th>Namespace</th>
                <th>Workload / Deployment</th>
                <th>Ready</th>
                <th>Status</th>
                <th>Memory Usage</th>
                <th>Restarts</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredWorkloads.map((w, idx) => (
                <tr
                  key={idx}
                  style={{
                    background: w.isCrash
                      ? 'rgba(var(--rgb-red-500), 0.08)'
                      : w.isWarning
                        ? 'rgba(var(--rgb-amber-500), 0.08)'
                        : 'transparent',
                  }}
                >
                  <td style={{ fontSize: '0.82rem', color: 'var(--accent-cyan)', fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                    {w.namespace}
                  </td>
                  <td style={{ fontWeight: 600, color: 'var(--text-primary)', fontSize: '0.84rem' }}>
                    {w.pod_name}
                    {w.isWarning && (
                      <div className="zq-row" style={{ fontSize: 'var(--text-2xs)', color: 'var(--status-warning-fg)', marginTop: '2px', gap: '4px' }}>
                        <AlertTriangle size={11} />
                        <span>{w.warningMsg}</span>
                      </div>
                    )}
                  </td>
                  <td style={{ fontSize: '0.82rem', fontFamily: 'var(--font-mono)' }}>
                    <span style={{ color: w.ready == null ? 'var(--text-muted)' : String(w.ready).startsWith('0') ? 'var(--status-critical)' : 'var(--status-healthy-fg)', fontWeight: 600 }}>
                      {w.ready ?? '—'}
                    </span>
                  </td>
                  <td>
                    {w.isCrash ? (
                      <span className="badge badge-critical" style={{ fontSize: 'var(--text-2xs)' }}>
                        <span aria-hidden="true">🔴</span> {w.status}
                      </span>
                    ) : w.isWarning ? (
                      <span className="badge badge-warning" style={{ fontSize: 'var(--text-2xs)' }}>
                        <span aria-hidden="true">🟡</span> Pre-Crash Warning
                      </span>
                    ) : (
                      <span className="badge badge-healthy" style={{ fontSize: 'var(--text-2xs)' }}>
                        <span aria-hidden="true">🟢</span> Running
                      </span>
                    )}
                  </td>
                  <td>
                    {w.memory_pct == null ? <span className="zq-text-muted">—</span> : (
                    <div className="zq-row">
                      <div style={{ width: '60px', height: '6px', background: 'rgba(var(--rgb-white), 0.1)', borderRadius: '3px', overflow: 'hidden' }}>
                        <div
                          style={{
                            width: `${w.memory_pct}%`,
                            height: '100%',
                            background:
                              w.memory_pct > 85
                                ? 'var(--status-critical)'
                                : w.memory_pct > 70
                                  ? 'var(--status-warning)'
                                  : 'var(--status-healthy)',
                          }}
                        />
                      </div>
                      <span
                        style={{
                          fontSize: '0.75rem',
                          fontFamily: 'var(--font-mono)',
                          color: w.memory_pct > 85 ? 'var(--color-red-400)' : 'var(--text-muted)',
                        }}
                      >
                        {w.memory_pct}%
                      </span>
                    </div>
                    )}
                  </td>
                  <td
                    style={{
                      fontSize: '0.8rem',
                      fontFamily: 'var(--font-mono)',
                      color: w.restart_count > 0 ? 'var(--status-warning-fg)' : 'var(--text-muted)',
                    }}
                  >
                    {w.restart_count}
                  </td>
                  <td>
                    {w.isCrash ? (
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => handleSelfHeal(w.pod_name, w.namespace, 'restart')}
                        style={{
                          padding: '3px 8px',
                          fontSize: 'var(--text-2xs)',
                          background: 'linear-gradient(135deg, var(--color-red-500), var(--color-emerald-500))',
                        }}
                      >
                        <Zap size={11} />
                        <span>Heal</span>
                      </button>
                    ) : w.isWarning ? (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          handleCopyCmd(
                            `kubectl set resources deployment/${inferDeploymentName(w.pod_name || 'workload')} -n ${w.namespace || 'default'} --limits=memory=2Gi`,
                            idx
                          )
                        }
                        style={{
                          padding: '3px 8px',
                          fontSize: 'var(--text-2xs)',
                          borderColor: 'var(--status-warning)',
                          color: 'var(--status-warning-fg)',
                        }}
                        title="Scale memory limit"
                      >
                        <PlusCircle size={11} />
                        <span>Scale Limit</span>
                      </button>
                    ) : (
                      <span className="zq-row" style={{ fontSize: '0.75rem', color: 'var(--status-healthy-fg)', gap: '3px' }}>
                        <Check size={12} />
                        <span>Optimal</span>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
