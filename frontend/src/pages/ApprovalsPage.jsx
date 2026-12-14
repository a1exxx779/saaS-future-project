import React, { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import { describeRemediationStatus, REMEDIATION_TONE_BADGE, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { CheckCircle, XCircle, ShieldAlert, Sliders, RefreshCw, RotateCcw } from 'lucide-react';
import ApprovalReview from '../components/ApprovalReview';

// scale_replicas is only made by a runbook step (v4 item 20).
const ALL_ACTIONS = ['restart', 'scale_memory', 'rollback', 'delete', 'clear_finalizers', 'coredns_reload', 'scale_replicas'];
// Mirrors the backend default for clusters without a saved policy (coredns_reload and scale_replicas are opt-in).
const DEFAULT_ACTIONS = ALL_ACTIONS.filter((a) => a !== 'coredns_reload' && a !== 'scale_replicas');

/**
 * @param {{
 *   clusters?: Array<object>,
 *   user?: object | null,
 *   triggerToast?: (...args: any[]) => any,
 * }} props
 */
export default function ApprovalsPage({ clusters = [], user = null, triggerToast }) {
  const isNonAdminUser = Boolean(user && String(user.role || '').toLowerCase() !== 'admin');
  const [approvals, setApprovals] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedClusterId, setSelectedClusterId] = useState(clusters[0]?.cluster_id || '');
  const [policy, setPolicy] = useState({
    mode: 'approve',
    allowed_actions: DEFAULT_ACTIONS,
    allowed_namespaces: ['*'],
    max_actions_per_hour: 6,
  });
  const [nsInput, setNsInput] = useState('*');
  const [savingPolicy, setSavingPolicy] = useState(false);
  const [dryRunning, setDryRunning] = useState(() => new Set());
  // Fixes whose approve or reject is on its way: their buttons are off, so a double click sends one decision.
  const [deciding, setDeciding] = useState(() => new Set());
  const decidingNow = useRef(new Set()); // the same, read without waiting for a render
  // Why the list couldn't be loaded. The last list shown stays: an empty one would read as "nothing to approve".
  const [loadError, setLoadError] = useState('');
  // The cluster whose policy the form shows, once loaded: until then (or when loading failed) it can't be saved,
  // or the defaults, or another cluster's policy, would be written over this cluster's.
  const [policyFor, setPolicyFor] = useState(null);
  const [policyError, setPolicyError] = useState('');
  const policyRequest = useRef(null);

  const loadApprovals = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch('/api/v1/remediations/approvals');
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setLoadError(`Couldn't load the approvals: ${data?.detail || `the server answered ${res.status}`}.`);
        return;
      }
      setApprovals(data?.approvals || []);
      setLoadError('');
    } catch {
      setLoadError("Couldn't load the approvals: the server can't be reached.");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadPolicy = useCallback(async (cid) => {
    if (!cid) return;
    policyRequest.current = cid;
    setPolicyFor(null);
    setPolicyError('');
    try {
      const res = await apiFetch(`/api/v1/clusters/${cid}/policy`);
      const data = await res.json().catch(() => null);
      if (policyRequest.current !== cid) return; // another cluster was chosen meanwhile
      if (!res.ok || !data) {
        setPolicyError(`Couldn't load this cluster's policy: ${data?.detail || `the server answered ${res.status}`}.`);
        return;
      }
      setPolicy(data);
      setNsInput((data.allowed_namespaces || ['*']).join(', '));
      setPolicyFor(cid);
    } catch {
      if (policyRequest.current === cid) setPolicyError("Couldn't load this cluster's policy: the server can't be reached.");
    }
  }, []);

  useEffect(() => {
    loadApprovals();
  }, [loadApprovals]);

  // A fix's status changed on the server (a result, a regression, or a waiting fix that expired): show it.
  useEffect(() => {
    window.addEventListener(REMEDIATION_UPDATE_EVENT, loadApprovals);
    return () => window.removeEventListener(REMEDIATION_UPDATE_EVENT, loadApprovals);
  }, [loadApprovals]);

  useEffect(() => {
    if (!selectedClusterId && clusters.length > 0) {
      setSelectedClusterId(clusters[0].cluster_id);
    }
  }, [clusters, selectedClusterId]);

  useEffect(() => {
    if (selectedClusterId) {
      loadPolicy(selectedClusterId);
    }
  }, [selectedClusterId, loadPolicy]);

  const handleDecision = async (actionId, decision) => {
    if (decidingNow.current.has(actionId)) return;
    decidingNow.current.add(actionId);
    setDeciding((prev) => new Set(prev).add(actionId));
    try {
      const res = await apiFetch(`/api/v1/remediations/${actionId}/${decision}`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        if (triggerToast) {
          triggerToast(
            decision === 'approve'
              ? `Approved remediation ${actionId} — queued for agent execution.`
              : `Rejected remediation ${actionId}.`,
            decision === 'approve' ? 'success' : 'info'
          );
        }
        loadApprovals();
      } else {
        if (triggerToast) triggerToast(data.detail || `Failed to ${decision} action.`, 'error');
        // 409: the fix expired instead (its error went away, the workload changed, or it waited too long).
        if (res.status === 409) loadApprovals();
      }
    } catch {
      if (triggerToast) triggerToast(`Failed to ${decision} action.`, 'error');
    } finally {
      decidingNow.current.delete(actionId);
      setDeciding((prev) => {
        const next = new Set(prev);
        next.delete(actionId);
        return next;
      });
    }
  };

  // Asks the cluster's agent to check the fix again with a server-side dry run; its answer arrives as a live event.
  const requestDryRun = async (actionId) => {
    setDryRunning((prev) => new Set(prev).add(actionId));
    try {
      const res = await apiFetch(`/api/v1/remediations/${actionId}/dry-run`, { method: 'POST' });
      if (res.ok) {
        if (triggerToast) triggerToast('Dry run requested: the agent checks the fix with its next report.', 'info');
      } else {
        const data = await res.json().catch(() => ({}));
        if (triggerToast) triggerToast(data.detail || 'Could not request a dry run.', 'error');
      }
      loadApprovals();
    } catch {
      if (triggerToast) triggerToast('Could not request a dry run.', 'error');
    } finally {
      setDryRunning((prev) => {
        const next = new Set(prev);
        next.delete(actionId);
        return next;
      });
    }
  };

  const toggleAction = (act) => {
    setPolicy((prev) => {
      const exists = prev.allowed_actions.includes(act);
      const next = exists
        ? prev.allowed_actions.filter((a) => a !== act)
        : [...prev.allowed_actions, act];
      return { ...prev, allowed_actions: next };
    });
  };

  const handleSavePolicy = async (e) => {
    e.preventDefault();
    if (!selectedClusterId || policyFor !== selectedClusterId) return;
    setSavingPolicy(true);
    try {
      const namespaces = nsInput
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await apiFetch(`/api/v1/clusters/${selectedClusterId}/policy`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: policy.mode,
          allowed_actions: policy.allowed_actions.length ? policy.allowed_actions : ['restart'],
          allowed_namespaces: namespaces.length ? namespaces : ['*'],
          max_actions_per_hour: Number(policy.max_actions_per_hour) || 6,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setPolicy(data);
        if (triggerToast) triggerToast('Remediation policy saved.', 'success');
      } else if (triggerToast) {
        triggerToast(data.detail || 'Failed to save policy.', 'error');
      }
    } catch (err) {
      if (triggerToast) triggerToast(err?.message || 'Failed to save policy.', 'error');
    } finally {
      setSavingPolicy(false);
    }
  };

  const pendingItems = approvals.filter((a) => a.status === 'PENDING_APPROVAL');
  const historyItems = approvals.filter((a) => a.status !== 'PENDING_APPROVAL');

  return (
    <div className="zq-stack-lg">
      {/* Header */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px 28px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{ width: '42px', height: '42px', borderRadius: '10px', background: 'linear-gradient(135deg, var(--color-amber-500), var(--color-violet-500))', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <ShieldAlert size={22} color="var(--color-white)" />
          </div>
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--color-white)', margin: 0 }}>
              Remediation Approvals &amp; Policy Engine
            </h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
              Review human-in-the-loop remediation requests and configure per-cluster autonomy guardrails
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={loadApprovals}
          style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', padding: '8px 14px', borderRadius: '8px', background: 'rgba(var(--rgb-violet-500), 0.15)', border: '1px solid rgba(var(--rgb-violet-500), 0.4)', color: 'var(--color-violet-300)', cursor: 'pointer', fontWeight: 600, fontSize: '0.82rem' }}
        >
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      {/* Pending Approvals Inbox */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '22px' }}>
        <h4 style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--color-white)', margin: '0 0 14px 0' }}>
          Pending Approvals ({pendingItems.length})
        </h4>
        {loadError && (
          <div className="zq-approvals-error" role="alert">
            <span>{loadError}</span>
            <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={loadApprovals}>
              Try again
            </button>
          </div>
        )}
        {loading && approvals.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>Loading approvals...</div>
        ) : loadError && approvals.length === 0 ? null : pendingItems.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem', padding: '12px 0' }}>
            No pending remediation approvals. Clusters in <code>approve</code> mode will queue actions here before execution.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {pendingItems.map((item) => (
              <div key={item.action_id} className="approval-item">
                <div className="approval-item-body">
                  <div className="approval-item-title">
                    <span style={{ fontWeight: 700, color: 'var(--color-amber-400)', fontSize: '0.85rem' }}>{item.action_type.toUpperCase()}</span>
                    <span style={{ color: 'var(--color-white)', fontWeight: 600, fontSize: '0.88rem' }}>{item.namespace}/{item.pod_name}</span>
                    <span style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>on {item.cluster_name}</span>
                  </div>
                  {item.reason && <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '6px' }}>{item.reason}</div>}
                  {item.proposed_command && (
                    <code style={{ display: 'block', fontSize: '0.75rem', background: 'rgba(var(--rgb-black), 0.35)', padding: '6px 8px', borderRadius: '6px', color: 'var(--color-blue-300)', wordBreak: 'break-all' }}>
                      {item.proposed_command}
                    </code>
                  )}
                  <ApprovalReview
                    preview={item.preview}
                    dryRun={item.dry_run}
                    rollbackPlan={item.rollback_plan}
                    running={dryRunning.has(item.action_id)}
                    onRunDryRun={() => requestDryRun(item.action_id)}
                  />
                </div>
                <div className="approval-item-actions">
                  <button
                    type="button"
                    className="approval-btn approval-btn-approve"
                    onClick={() => handleDecision(item.action_id, 'approve')}
                    disabled={deciding.has(item.action_id)}
                  >
                    <CheckCircle size={15} /> Approve
                  </button>
                  <button
                    type="button"
                    className="approval-btn approval-btn-reject"
                    onClick={() => handleDecision(item.action_id, 'reject')}
                    disabled={deciding.has(item.action_id)}
                  >
                    <XCircle size={15} /> Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Per-Cluster Policy Configuration */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '22px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '14px' }}>
          <Sliders size={18} color="var(--color-violet-400)" />
          <h4 style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>
            Per-Cluster Remediation Policy
          </h4>
        </div>

        {clusters.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>No clusters registered yet.</div>
        ) : (
          <form onSubmit={handleSavePolicy} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '16px' }}>
            <div>
              <label htmlFor="approvals-cluster" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Cluster</label>
              <select id="approvals-cluster"
                value={selectedClusterId}
                onChange={(e) => setSelectedClusterId(e.target.value)}
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(var(--rgb-slate-900), 0.7)', border: '1px solid var(--border-color)', color: 'var(--color-white)' }}
              >
                {clusters.map((c) => (
                  <option key={c.cluster_id} value={c.cluster_id}>{c.name}</option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="approvals-autonomy-mode" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Autonomy Mode</label>
              <select id="approvals-autonomy-mode"
                value={policy.mode}
                onChange={(e) => setPolicy({ ...policy, mode: e.target.value })}
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(var(--rgb-slate-900), 0.7)', border: '1px solid var(--border-color)', color: 'var(--color-white)' }}
              >
                <option value="auto">auto (Execute automatically)</option>
                <option value="approve">approve (Queue for approval)</option>
                <option value="off">off (Disabled)</option>
              </select>
            </div>

            <div>
              <label htmlFor="approvals-max-actions-hour" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Max Actions / Hour</label>
              <input id="approvals-max-actions-hour"
                type="number"
                min={1}
                max={100}
                value={policy.max_actions_per_hour}
                onChange={(e) => setPolicy({ ...policy, max_actions_per_hour: e.target.value })}
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(var(--rgb-slate-900), 0.7)', border: '1px solid var(--border-color)', color: 'var(--color-white)' }}
              />
            </div>

            <div>
              <label htmlFor="approvals-allowed-namespaces-comma-separated-exclu" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Allowed Namespaces (comma-separated; * excludes kube-system, kube-public and kube-node-lease unless listed)</label>
              <input id="approvals-allowed-namespaces-comma-separated-exclu"
                type="text"
                value={nsInput}
                onChange={(e) => setNsInput(e.target.value)}
                placeholder="* or default, prod"
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(var(--rgb-slate-900), 0.7)', border: '1px solid var(--border-color)', color: 'var(--color-white)' }}
              />
            </div>

            <div style={{ gridColumn: '1 / -1' }}>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '8px', fontWeight: 600 }}>Allowed Actions</label>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
                {ALL_ACTIONS.map((act) => (
                  <label key={act} style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '0.82rem', color: 'var(--color-slate-200)', cursor: 'pointer', background: 'rgba(var(--rgb-white), 0.04)', padding: '6px 10px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                    <input
                      type="checkbox"
                      checked={(policy.allowed_actions || []).includes(act)}
                      onChange={() => toggleAction(act)}
                    />
                    {act}
                  </label>
                ))}
              </div>
            </div>

            <div style={{ gridColumn: '1 / -1', display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
              <button
                type="submit"
                disabled={savingPolicy || isNonAdminUser || policyFor !== selectedClusterId}
                style={{
                  padding: '10px 18px',
                  borderRadius: '8px',
                  background: isNonAdminUser ? 'rgba(var(--rgb-slate-400), 0.25)' : 'linear-gradient(135deg, var(--color-violet-500), var(--color-blue-500))',
                  border: 'none',
                  color: 'var(--color-white)',
                  fontWeight: 700,
                  fontSize: '0.85rem',
                  cursor: savingPolicy || isNonAdminUser || policyFor !== selectedClusterId ? 'not-allowed' : 'pointer',
                  opacity: isNonAdminUser ? 0.65 : 1,
                }}
              >
                {savingPolicy ? 'Saving...' : 'Save Policy'}
              </button>
              {policyError && (
                <span className="zq-alertdest-bad" role="alert">
                  {policyError}{' '}
                  <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => loadPolicy(selectedClusterId)}>
                    Try again
                  </button>
                </span>
              )}
              {isNonAdminUser && (
                <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  Admin role required to modify cluster policy.
                </span>
              )}
            </div>
          </form>
        )}
      </div>

      {/* Recent Reviewed / Executed Actions */}
      {historyItems.length > 0 && (
        <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '22px' }}>
          <h4 style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--color-white)', margin: '0 0 12px 0' }}>
            Recent Remediation History ({historyItems.length})
          </h4>
          <div className="zq-stack-sm">
            {historyItems.slice(0, 15).map((item) => (
              <div key={item.action_id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', padding: '10px 12px', borderRadius: '8px', background: 'rgba(var(--rgb-white), 0.02)', border: '1px solid var(--border-color)', fontSize: '0.82rem' }}>
                <div>
                  <div>
                    <span style={{ fontWeight: 700, color: 'var(--color-white)' }}>{item.namespace}/{item.pod_name}</span>
                    <span style={{ color: 'var(--text-muted)', marginLeft: '8px' }}>{item.action_type}</span>
                    {item.rolled_back && (
                      <span style={{ marginLeft: '8px', color: 'var(--color-amber-400)', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        <RotateCcw size={12} /> Auto-Rolled Back
                      </span>
                    )}
                  </div>
                  {item.verification_details && (
                    <div style={{ fontSize: '0.74rem', color: 'var(--color-blue-300)', marginTop: '4px', fontFamily: 'monospace' }}>
                      {item.verification_details}
                    </div>
                  )}
                </div>
                <span className={`badge ${REMEDIATION_TONE_BADGE[describeRemediationStatus(item.status).tone]}`}>
                  {describeRemediationStatus(item.status).label}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
