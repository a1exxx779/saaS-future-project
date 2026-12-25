import React, { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import AuditExportsCard from '../components/AuditExportsCard';
import { ShieldCheck, RefreshCw, Filter, CheckCircle2, AlertTriangle } from 'lucide-react';

/** @param {{ triggerToast?: (msg: string, type?: 'info' | 'success' | 'warning' | 'error') => void }} props */
export default function AuditPage({ triggerToast }) {
  const [logs, setLogs] = useState([]);
  const [orgId, setOrgId] = useState('');
  const [actionFilter, setActionFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [chainStatus, setChainStatus] = useState(null);
  const [verifyingChain, setVerifyingChain] = useState(false);

  const verifyHashChain = useCallback(async () => {
    setVerifyingChain(true);
    try {
      const res = await apiFetch('/api/v1/audit-logs/verify');
      const data = await res.json();
      if (res.ok) {
        setChainStatus(data);
      }
    } catch {
      // Ignore verification banner errors when unauthorized
    } finally {
      setVerifyingChain(false);
    }
  }, []);

  const fetchLogs = useCallback(async (selectedAction = '') => {
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams({ limit: '100' });
      if (selectedAction) params.set('action', selectedAction);
      const token = localStorage.getItem('zelqora_token') || localStorage.getItem('access_token');
      const headers = token ? { Authorization: `Bearer ${token}` } : {};
      const res = await apiFetch(`/api/v1/audit-logs?${params.toString()}`, { headers });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setLogs(data.logs || []);
      setOrgId(data.org_id || '');
      verifyHashChain();
    } catch (err) {
      setError(err.message || 'Unable to load audit logs (Admin role required).');
      setLogs([]);
    } finally {
      setLoading(false);
    }
  }, [verifyHashChain]);

  useEffect(() => {
    fetchLogs(actionFilter);
  }, [actionFilter, fetchLogs]);

  return (
    <div style={{ padding: '4px 0' }}>
      <div className="zq-audit-head">
        <div>
          <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={20} /> Audit log
          </h2>
          <p style={{ margin: '4px 0 0', opacity: 0.7, fontSize: 'var(--text-sm)' }}>
            Who did what, and when. Entries are linked with SHA-256 hashes, so a changed or missing entry shows {orgId ? `(${orgId})` : ''}
          </p>
        </div>

        <div className="zq-audit-tools">
          <div className="zq-audit-filter">
            <Filter size={14} aria-hidden="true" />
            <select
              aria-label="Filter by action"
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              className="btn btn-secondary"
            >
              <option value="">All Actions</option>
              <option value="AUTH_LOGIN">AUTH_LOGIN</option>
              <option value="AUTH_REGISTER">AUTH_REGISTER</option>
              <option value="AUTH_PASSWORD_RESET_REQUEST">AUTH_PASSWORD_RESET_REQUEST</option>
              <option value="AUTH_PASSWORD_RESET">AUTH_PASSWORD_RESET</option>
              <option value="AUTH_PASSWORD_CHANGE">AUTH_PASSWORD_CHANGE</option>
              <option value="AUTH_OIDC_LOGIN">AUTH_OIDC_LOGIN</option>
              <option value="ORG_OIDC_CONFIG_UPDATE">ORG_OIDC_CONFIG_UPDATE</option>
              <option value="AUTH_SAML_LOGIN">AUTH_SAML_LOGIN</option>
              <option value="ORG_SAML_CONFIG_UPDATE">ORG_SAML_CONFIG_UPDATE</option>
              <option value="ORG_SCIM_TOKEN_CREATE">ORG_SCIM_TOKEN_CREATE</option>
              <option value="ORG_SCIM_TOKEN_REVOKE">ORG_SCIM_TOKEN_REVOKE</option>
              <option value="SCIM_USER_CREATE">SCIM_USER_CREATE</option>
              <option value="SCIM_USER_UPDATE">SCIM_USER_UPDATE</option>
              <option value="SCIM_USER_DELETE">SCIM_USER_DELETE</option>
              <option value="ORG_INVITE_CREATE">ORG_INVITE_CREATE</option>
              <option value="ORG_MEMBER_UPDATE">ORG_MEMBER_UPDATE</option>
              <option value="ORG_PLAN_CHANGED">ORG_PLAN_CHANGED</option>
              <option value="CLUSTER_REGISTER">CLUSTER_REGISTER</option>
              <option value="CLUSTER_DELETE">CLUSTER_DELETE</option>
              <option value="CLUSTER_DELETE_ALL">CLUSTER_DELETE_ALL</option>
              <option value="TOKEN_ROTATE">TOKEN_ROTATE</option>
              <option value="POLICY_UPDATE">POLICY_UPDATE</option>
              <option value="REMEDIATION_REQUEST">REMEDIATION_REQUEST</option>
              <option value="REMEDIATION_APPROVE">REMEDIATION_APPROVE</option>
              <option value="REMEDIATION_REJECT">REMEDIATION_REJECT</option>
              <option value="REMEDIATION_ACK">REMEDIATION_ACK</option>
              <option value="INTEGRATION_CONFIG_CREATE">INTEGRATION_CONFIG_CREATE</option>
              <option value="INTEGRATION_CONFIG_REVOKE">INTEGRATION_CONFIG_REVOKE</option>
              <option value="GITOPS_REPOSITORY_CONNECT">GITOPS_REPOSITORY_CONNECT</option>
              <option value="GITOPS_REPOSITORY_REMOVE">GITOPS_REPOSITORY_REMOVE</option>
              <option value="GITOPS_CONFIG_UPDATE">GITOPS_CONFIG_UPDATE</option>
              <option value="GITOPS_CONTROLLERS_CONFIG_UPDATE">GITOPS_CONTROLLERS_CONFIG_UPDATE</option>
              <option value="COST_RADAR_PRICING_CONFIG_UPDATE">COST_RADAR_PRICING_CONFIG_UPDATE</option>
              <option value="SETTINGS_AI_CONFIG_UPDATE">SETTINGS_AI_CONFIG_UPDATE</option>
              <option value="SETTINGS_OBSERVABILITY_CONTEXT_UPDATE">SETTINGS_OBSERVABILITY_CONTEXT_UPDATE</option>
              <option value="SYSTEM_PURGE_METRICS">SYSTEM_PURGE_METRICS</option>
              <option value="SYSTEM_DATA_EXPORT">SYSTEM_DATA_EXPORT</option>
              <option value="SYSTEM_DATA_IMPORT">SYSTEM_DATA_IMPORT</option>
              <option value="ORG_DELETE">ORG_DELETE</option>
              <option value="ORG_DELETED">ORG_DELETED</option>
              <option value="TERMINAL_EXEC">TERMINAL_EXEC</option>
              <option value="AUDIT_EXPORT_CREATED">AUDIT_EXPORT_CREATED</option>
              <option value="AUDIT_EXPORT_UPDATED">AUDIT_EXPORT_UPDATED</option>
              <option value="AUDIT_EXPORT_DELETED">AUDIT_EXPORT_DELETED</option>
              <option value="AUDIT_EXPORT_TESTED">AUDIT_EXPORT_TESTED</option>
            </select>
          </div>
          <button type="button" className="btn btn-secondary" onClick={verifyHashChain} disabled={verifyingChain}>
            <ShieldCheck size={14} />
            {verifyingChain ? 'Verifying...' : 'Verify Chain'}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => fetchLogs(actionFilter)} disabled={loading}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {chainStatus && (
        <div
          className="panel zq-audit-chain"
          style={{
            borderColor: chainStatus.valid ? 'rgba(var(--rgb-emerald-500), 0.4)' : 'rgba(var(--rgb-red-500), 0.5)',
            background: chainStatus.valid ? 'rgba(var(--rgb-emerald-500), 0.08)' : 'rgba(var(--rgb-red-500), 0.1)',
          }}
        >
          <div style={{ color: chainStatus.valid ? 'var(--color-emerald-400)' : 'var(--color-red-300)' }}>
            {chainStatus.valid ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}{' '}
            <strong>{chainStatus.valid ? 'SHA-256 Hash Chain Verified' : 'Hash Chain Tampering Detected'}</strong>{' '}
            <span style={{ opacity: 0.85 }}>— {chainStatus.message}</span>
          </div>
          {chainStatus.chain_head_hash && (
            <code style={{ fontSize: 'var(--text-2xs)', opacity: 0.8 }}>
              head: {String(chainStatus.chain_head_hash).slice(0, 16)}…
            </code>
          )}
        </div>
      )}

      {error && (
        <div className="panel" style={{ padding: 16, borderColor: 'var(--color-red-500)', color: 'var(--color-red-300)', marginBottom: 16 }}>
          {error}
        </div>
      )}

      {/* Only for those who can read the log: the server told us whose it is. */}
      {orgId && <AuditExportsCard triggerToast={triggerToast} />}

      {/* Wider than a small screen: focusable, so the arrow keys can scroll it. */}
      <div className="panel" style={{ padding: 0, overflowX: 'auto' }} role="region" aria-label="Audit events" tabIndex={0}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-xs)' }}>
          <thead>
            <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--border-color, var(--color-zinc-800))' }}>
              <th style={{ padding: '10px 12px' }}>Timestamp</th>
              <th style={{ padding: '10px 12px' }}>Action</th>
              <th style={{ padding: '10px 12px' }}>Actor</th>
              <th style={{ padding: '10px 12px' }}>Target</th>
              <th style={{ padding: '10px 12px' }}>Result</th>
              <th style={{ padding: '10px 12px' }}>IP</th>
              <th style={{ padding: '10px 12px' }}>Details</th>
              <th style={{ padding: '10px 12px' }}>Chain Hash</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={8} style={{ padding: 20, textAlign: 'center', opacity: 0.7 }}>
                  Loading audit trail...
                </td>
              </tr>
            ) : logs.length === 0 ? (
              <tr>
                <td colSpan={8} style={{ padding: 20, textAlign: 'center', opacity: 0.7 }}>
                  No audit events recorded yet.
                </td>
              </tr>
            ) : (
              logs.map((entry) => (
                <tr key={entry.id} style={{ borderBottom: '1px solid var(--border-color, var(--color-zinc-800))' }}>
                  <td style={{ padding: '9px 12px', whiteSpace: 'nowrap', opacity: 0.8 }}>{entry.created_at}</td>
                  <td style={{ padding: '9px 12px', fontFamily: 'var(--font-mono)' }}>{entry.action}</td>
                  <td style={{ padding: '9px 12px' }}>{entry.actor_email || entry.actor_id || 'system'}</td>
                  <td style={{ padding: '9px 12px', fontFamily: 'var(--font-mono)' }}>{entry.target || '-'}</td>
                  <td style={{ padding: '9px 12px' }}>
                    <span
                      style={{
                        padding: '2px 8px',
                        borderRadius: 'var(--radius-sm)',
                        fontSize: 'var(--text-2xs)',
                        background: entry.result === 'SUCCESS' || entry.result === 'COMPLETED' ? 'rgba(var(--rgb-emerald-500), 0.15)' : 'rgba(var(--rgb-red-500), 0.15)',
                        color: entry.result === 'SUCCESS' || entry.result === 'COMPLETED' ? 'var(--color-emerald-400)' : 'var(--color-red-400)',
                      }}
                    >
                      {entry.result}
                    </span>
                  </td>
                  <td style={{ padding: '9px 12px', opacity: 0.8 }}>{entry.ip_address || '-'}</td>
                  <td style={{ padding: '9px 12px', opacity: 0.85 }}>{entry.details || '-'}</td>
                  <td style={{ padding: '9px 12px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-2xs)', opacity: 0.8 }} title={entry.entry_hash || ''}>
                    {entry.entry_hash ? `${String(entry.entry_hash).slice(0, 12)}…` : '-'}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
