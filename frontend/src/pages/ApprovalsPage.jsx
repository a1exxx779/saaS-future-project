import React, { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import { describeRemediationStatus, REMEDIATION_TONE_BADGE } from '../utils/remediationStatus';
import { CheckCircle, XCircle, ShieldAlert, Sliders, RefreshCw, RotateCcw } from 'lucide-react';

const ALL_ACTIONS = ['restart', 'scale_memory', 'rollback', 'delete', 'clear_finalizers', 'coredns_reload'];
// Mirrors the backend default for clusters without a saved policy (coredns_reload is opt-in).
const DEFAULT_ACTIONS = ALL_ACTIONS.filter((a) => a !== 'coredns_reload');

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

  const loadApprovals = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch('/api/v1/remediations/approvals');
      if (res.ok) {
        const data = await res.json();
        setApprovals(data.approvals || []);
      }
    } catch {
      // handled gracefully
    } finally {
      setLoading(false);
    }
  }, []);

  const loadPolicy = useCallback(async (cid) => {
    if (!cid) return;
    try {
      const res = await apiFetch(`/api/v1/clusters/${cid}/policy`);
      if (res.ok) {
        const data = await res.json();
        setPolicy(data);
        setNsInput((data.allowed_namespaces || ['*']).join(', '));
      }
    } catch {
      // handled gracefully
    }
  }, []);

  useEffect(() => {
    loadApprovals();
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
    try {
      const res = await apiFetch(`/api/v1/remediations/${actionId}/${decision}`, { method: 'POST' });
      const data = await res.json();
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
      } else if (triggerToast) {
        triggerToast(data.detail || `Failed to ${decision} action.`, 'error');
      }
    } catch {
      if (triggerToast) triggerToast(`Failed to ${decision} action.`, 'error');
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
    if (!selectedClusterId) return;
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
      const data = await res.json();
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
          <div style={{ width: '42px', height: '42px', borderRadius: '10px', background: 'linear-gradient(135deg, #F59E0B, #8B5CF6)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <ShieldAlert size={22} color="#FFFFFF" />
          </div>
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>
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
          style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', padding: '8px 14px', borderRadius: '8px', background: 'rgba(139, 92, 246, 0.15)', border: '1px solid rgba(139, 92, 246, 0.4)', color: '#C4B5FD', cursor: 'pointer', fontWeight: 600, fontSize: '0.82rem' }}
        >
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      {/* Pending Approvals Inbox */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '22px' }}>
        <h4 style={{ fontSize: '1rem', fontWeight: 700, color: '#FFFFFF', margin: '0 0 14px 0' }}>
          Pending Approvals ({pendingItems.length})
        </h4>
        {loading ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>Loading approvals...</div>
        ) : pendingItems.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem', padding: '12px 0' }}>
            No pending remediation approvals. Clusters in <code>approve</code> mode will queue actions here before execution.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {pendingItems.map((item) => (
              <div key={item.action_id} style={{ border: '1px solid rgba(245, 158, 11, 0.35)', background: 'rgba(245, 158, 11, 0.06)', borderRadius: '12px', padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
                <div style={{ flex: 1, minWidth: '240px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                    <span style={{ fontWeight: 700, color: '#FBBF24', fontSize: '0.85rem' }}>{item.action_type.toUpperCase()}</span>
                    <span style={{ color: '#FFFFFF', fontWeight: 600, fontSize: '0.88rem' }}>{item.namespace}/{item.pod_name}</span>
                    <span style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>on {item.cluster_name}</span>
                  </div>
                  {item.reason && <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '6px' }}>{item.reason}</div>}
                  {item.proposed_command && (
                    <code style={{ display: 'block', fontSize: '0.75rem', background: 'rgba(0,0,0,0.35)', padding: '6px 8px', borderRadius: '6px', color: '#93C5FD', wordBreak: 'break-all' }}>
                      {item.proposed_command}
                    </code>
                  )}
                </div>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <button
                    type="button"
                    onClick={() => handleDecision(item.action_id, 'approve')}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', padding: '8px 14px', borderRadius: '8px', background: '#10B981', border: 'none', color: '#FFFFFF', fontWeight: 700, fontSize: '0.82rem', cursor: 'pointer' }}
                  >
                    <CheckCircle size={15} /> Approve
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDecision(item.action_id, 'reject')}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', padding: '8px 14px', borderRadius: '8px', background: 'rgba(239, 68, 68, 0.2)', border: '1px solid rgba(239, 68, 68, 0.45)', color: '#FCA5A5', fontWeight: 700, fontSize: '0.82rem', cursor: 'pointer' }}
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
          <Sliders size={18} color="#A78BFA" />
          <h4 style={{ fontSize: '1rem', fontWeight: 700, color: '#FFFFFF', margin: 0 }}>
            Per-Cluster Remediation Policy
          </h4>
        </div>

        {clusters.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>No clusters registered yet.</div>
        ) : (
          <form onSubmit={handleSavePolicy} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '16px' }}>
            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Cluster</label>
              <select
                value={selectedClusterId}
                onChange={(e) => setSelectedClusterId(e.target.value)}
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(15,23,42,0.7)', border: '1px solid var(--border-color)', color: '#FFFFFF' }}
              >
                {clusters.map((c) => (
                  <option key={c.cluster_id} value={c.cluster_id}>{c.name}</option>
                ))}
              </select>
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Autonomy Mode</label>
              <select
                value={policy.mode}
                onChange={(e) => setPolicy({ ...policy, mode: e.target.value })}
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(15,23,42,0.7)', border: '1px solid var(--border-color)', color: '#FFFFFF' }}
              >
                <option value="auto">auto (Execute automatically)</option>
                <option value="approve">approve (Queue for approval)</option>
                <option value="off">off (Disabled)</option>
              </select>
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Max Actions / Hour</label>
              <input
                type="number"
                min={1}
                max={100}
                value={policy.max_actions_per_hour}
                onChange={(e) => setPolicy({ ...policy, max_actions_per_hour: e.target.value })}
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(15,23,42,0.7)', border: '1px solid var(--border-color)', color: '#FFFFFF' }}
              />
            </div>

            <div>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '6px', fontWeight: 600 }}>Allowed Namespaces (comma-separated; * excludes kube-system, kube-public and kube-node-lease unless listed)</label>
              <input
                type="text"
                value={nsInput}
                onChange={(e) => setNsInput(e.target.value)}
                placeholder="* or default, prod"
                style={{ width: '100%', padding: '9px 10px', borderRadius: '8px', background: 'rgba(15,23,42,0.7)', border: '1px solid var(--border-color)', color: '#FFFFFF' }}
              />
            </div>

            <div style={{ gridColumn: '1 / -1' }}>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '8px', fontWeight: 600 }}>Allowed Actions</label>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
                {ALL_ACTIONS.map((act) => (
                  <label key={act} style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '0.82rem', color: '#E2E8F0', cursor: 'pointer', background: 'rgba(255,255,255,0.04)', padding: '6px 10px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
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
                disabled={savingPolicy || isNonAdminUser}
                style={{
                  padding: '10px 18px',
                  borderRadius: '8px',
                  background: isNonAdminUser ? 'rgba(148, 163, 184, 0.25)' : 'linear-gradient(135deg, #8B5CF6, #3B82F6)',
                  border: 'none',
                  color: '#FFFFFF',
                  fontWeight: 700,
                  fontSize: '0.85rem',
                  cursor: savingPolicy || isNonAdminUser ? 'not-allowed' : 'pointer',
                  opacity: isNonAdminUser ? 0.65 : 1,
                }}
              >
                {savingPolicy ? 'Saving...' : 'Save Policy'}
              </button>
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
          <h4 style={{ fontSize: '1rem', fontWeight: 700, color: '#FFFFFF', margin: '0 0 12px 0' }}>
            Recent Remediation History ({historyItems.length})
          </h4>
          <div className="zq-stack-sm">
            {historyItems.slice(0, 15).map((item) => (
              <div key={item.action_id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', padding: '10px 12px', borderRadius: '8px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', fontSize: '0.82rem' }}>
                <div>
                  <div>
                    <span style={{ fontWeight: 700, color: '#FFFFFF' }}>{item.namespace}/{item.pod_name}</span>
                    <span style={{ color: 'var(--text-muted)', marginLeft: '8px' }}>{item.action_type}</span>
                    {item.rolled_back && (
                      <span style={{ marginLeft: '8px', color: '#FBBF24', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        <RotateCcw size={12} /> Auto-Rolled Back
                      </span>
                    )}
                  </div>
                  {item.verification_details && (
                    <div style={{ fontSize: '0.74rem', color: '#93C5FD', marginTop: '4px', fontFamily: 'monospace' }}>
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
