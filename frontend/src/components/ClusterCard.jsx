import React, { useState } from 'react';
import { apiFetch } from '../api/client';
import { Server, AlertTriangle, ShieldCheck, Zap, Check, RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { clusterHealth } from '../utils/clusterHealth';
import { classifyRemediationAction, confirmPlannedFix } from '../utils/remediationClassifier';

export default function ClusterCard({ cluster, onSelect, triggerToast }) {
  const [healing, setHealing] = useState(false);
  // A fix was sent. It doesn't make the cluster healthy: the next telemetry report shows whether it worked.
  const [healed, setHealed] = useState(false);
  const [pendingApproval, setPendingApproval] = useState(false);

  const health = clusterHealth(cluster);
  const isOffline = health === 'offline';
  // The failing pod the server picked for the card: the first with an automatic fix, or the first.
  const shownIssue = cluster.top_issue || null;
  const hasIssues = Boolean(shownIssue) && !isOffline;
  const isHealthy = health === 'healthy';
  const isWarning = health === 'warning';

  const badgeClass = isOffline ? 'badge-offline' : (isHealthy ? 'badge-healthy' : (isWarning ? 'badge-warning' : 'badge-critical'));
  const dotClass = isOffline ? 'offline' : (isHealthy ? 'healthy' : (isWarning ? 'warning' : 'critical'));

  const remediation = classifyRemediationAction(shownIssue);
  const targetIssue = remediation.automatic ? shownIssue : null;

  const handleQuickHeal = async (e) => {
    e.stopPropagation();
    soundFx.playClick();
    // No automatic fix for any failing pod: open the cluster, where each issue says what to do.
    if (!targetIssue) {
      onSelect(cluster);
      return;
    }
    if (!confirmPlannedFix(remediation.plan)) return;
    setHealing(true);

    const podName = targetIssue.pod_name;
    const namespace = targetIssue.namespace || 'default';
    const action = remediation.action;

    try {
      const res = await apiFetch(
        `/api/v1/clusters/${encodeURIComponent(cluster.cluster_id)}/self-heal?pod_name=${encodeURIComponent(podName)}&namespace=${encodeURIComponent(namespace)}&action=${encodeURIComponent(action)}`,
        { method: 'POST' }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok || ['BLOCKED_BY_POLICY', 'THROTTLED', 'FAILED', 'ERROR', 'SKIPPED'].includes(data?.status)) {
        const reason = data?.detail || data?.policy_reason || data?.message || `Remediation blocked (HTTP ${res.status})`;
        if (triggerToast) triggerToast(reason, 'error');
      } else if (data?.status === 'MANUAL_REQUIRED') {
        if (triggerToast) triggerToast(`${data.message} Command: ${data.suggested_fix}`, 'warning');
      } else if (data?.status === 'PENDING_APPROVAL') {
        setPendingApproval(true);
        if (triggerToast) {
          triggerToast(`🛡️ Remediation for ${cluster.name} queued for human approval (/approvals).`, 'warning');
        }
      } else {
        soundFx.playHealSweep();
        setHealed(true);
        if (triggerToast) {
          const sent = data?.verification_state === 'SIMULATED'
            ? `Demo cluster: ${remediation.tag} simulated for ${podName}.`
            : `${remediation.tag} sent to the agent for ${podName}. Open the cluster to see the result.`;
          triggerToast(sent, 'success');
        }
      }
    } catch (err) {
      if (triggerToast) {
        triggerToast(err?.message || `Unable to reach backend to heal ${cluster.name}.`, 'error');
      }
    } finally {
      setHealing(false);
    }
  };

  return (
    <div className="cluster-card" onClick={() => onSelect(cluster)}>
      <div>
        <div className="cluster-card-header">
          <div>
            <h3 className="cluster-name">{cluster.name}</h3>
            <span className="cluster-provider">{cluster.provider} • ID: {cluster.cluster_id}</span>
          </div>
          <div className={`badge ${badgeClass}`}>
            <span className={`pulse-dot ${dotClass}`}></span>
            {cluster.overall_status}
          </div>
        </div>

        <div className="cluster-metrics-row">
          <div className="metric-box">
            <div className="metric-box-val" style={{ color: isOffline ? 'var(--text-muted)' : (cluster.ready_nodes === cluster.total_nodes ? 'var(--color-emerald-500)' : 'var(--color-amber-500)') }}>
              {cluster.ready_nodes} / {cluster.total_nodes}
            </div>
            <div className="metric-box-lbl">Nodes Ready</div>
          </div>

          <div className="metric-box">
            <div className="metric-box-val" style={{ color: isOffline ? 'var(--text-muted)' : 'inherit' }}>{cluster.total_pods}</div>
            <div className="metric-box-lbl">Total Pods</div>
          </div>

          <div className="metric-box">
            <div className="metric-box-val" style={{ color: isOffline ? 'var(--text-muted)' : (cluster.problematic_pods_count > 0 ? 'var(--color-red-500)' : 'var(--color-emerald-500)') }}>
              {cluster.problematic_pods_count}
            </div>
            <div className="metric-box-lbl">Pod Issues</div>
          </div>
        </div>

        {isOffline ? (
          <div className="pod-crash-alert" style={{ background: 'rgba(var(--rgb-slate-500), 0.1)', border: '1px solid rgba(var(--rgb-slate-400), 0.25)', color: 'var(--color-slate-400)' }}>
            <Server size={18} color="var(--color-slate-500)" />
            <div>Cluster is currently offline • Outbound agent disconnected</div>
          </div>
        ) : hasIssues ? (
          <div className="pod-crash-alert">
            <AlertTriangle size={18} color="var(--color-red-500)" />
            <div>
              <strong>{shownIssue.status}</strong> in <em>{shownIssue.namespace}</em>: {shownIssue.pod_name}
            </div>
          </div>
        ) : (
          <div className="pod-crash-alert" style={{ background: 'rgba(var(--rgb-emerald-500), 0.08)', border: '1px solid rgba(var(--rgb-emerald-500), 0.2)', color: 'var(--color-emerald-200)' }}>
            <ShieldCheck size={18} color="var(--color-emerald-500)" />
            <div>All pods running normally across all namespaces</div>
          </div>
        )}
      </div>

      <div className="cluster-card-footer">
        <span>Last checked: {cluster.last_checked_at}</span>

        <div className="cluster-card-actions">
          {isOffline ? (
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '4px', padding: '4px 8px' }}>
              <span aria-hidden="true">⚪</span> Dormant
            </span>
          ) : !hasIssues ? null : (
            <button
              className="btn"
              onClick={handleQuickHeal}
              disabled={healing || healed}
              style={{
                padding: '4px 10px',
                fontSize: '0.75rem',
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                background: healed 
                  ? 'rgba(var(--rgb-emerald-500), 0.2)' 
                  : hasIssues 
                    ? 'linear-gradient(135deg, var(--color-red-500), var(--color-amber-500))' 
                    : 'linear-gradient(135deg, var(--color-emerald-500), var(--color-emerald-600))',
                color: 'var(--color-white)',
                border: healed ? '1px solid var(--color-emerald-500)' : 'none',
                boxShadow: hasIssues ? '0 0 12px rgba(var(--rgb-red-500), 0.4)' : 'none',
                cursor: healing ? 'not-allowed' : 'pointer'
              }}
              title={targetIssue ? `${targetIssue.pod_name}: ${remediation.description}` : 'No failing pod has a safe automatic fix. Open the cluster to see what to do.'}
            >
              {healing ? (
                <RefreshCw size={12} className="spin" />
              ) : healed ? (
                <Check size={12} color="var(--color-emerald-400)" />
              ) : (
                <Zap size={12} />
              )}
              <span>
                {healing
                  ? 'Healing...'
                  : healed
                    ? 'Fix sent'
                    : pendingApproval
                      ? 'Awaiting Approval'
                      : targetIssue ? remediation.label : 'See what to do'}
              </span>
            </button>
          )}

          <button className="btn btn-secondary" style={{ padding: '4px 10px', fontSize: '0.75rem' }}>
            Inspect →
          </button>
        </div>
      </div>
    </div>
  );
}
