import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  Users,
  UserPlus,
  Shield,
  KeyRound,
  Trash2,
  Copy,
  Check,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Lock,
} from 'lucide-react';
import { apiFetch } from '../api/client';
import OrganizationDataCard from '../components/OrganizationDataCard';
import PlanCard from '../components/PlanCard';
import SamlSettingsCard from '../components/SamlSettingsCard';
import ScimSettingsCard from '../components/ScimSettingsCard';

export default function OrgAdminPage({ user, triggerToast, onImported, onDeleted }) {
  const isAdmin = (user?.role || '').toLowerCase() === 'admin';
  const orgId = user?.org_id || 'org-default';
  const callbackUrl = `${window.location.origin}/auth/oidc/callback`;

  const [members, setMembers] = useState([]);
  const [plan, setPlan] = useState(null);
  const [requireMfa, setRequireMfa] = useState(false);
  const [invites, setInvites] = useState([]);
  const [loading, setLoading] = useState(true);
  const [copiedKey, setCopiedKey] = useState('');

  // Invite creation state
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('operator');
  const [inviteHours, setInviteHours] = useState(72);
  const [creatingInvite, setCreatingInvite] = useState(false);
  const [newInviteToken, setNewInviteToken] = useState('');
  const [inviteDelivery, setInviteDelivery] = useState('');

  // OIDC SSO config state
  const [oidcEnabled, setOidcEnabled] = useState(false);
  const [oidcProvider, setOidcProvider] = useState('OIDC SSO');
  const [oidcIssuer, setOidcIssuer] = useState('');
  const [oidcClientId, setOidcClientId] = useState('');
  const [oidcClientSecret, setOidcClientSecret] = useState('');
  const [oidcScopes, setOidcScopes] = useState('openid email profile');
  const [oidcDomains, setOidcDomains] = useState('');
  const [oidcDefaultRole, setOidcDefaultRole] = useState('viewer');
  const [oidcAutoProvision, setOidcAutoProvision] = useState(true);
  const [savingOidc, setSavingOidc] = useState(false);
  const [verifyingOidc, setVerifyingOidc] = useState(false);
  const [oidcDiscovery, setOidcDiscovery] = useState(null);

  const notify = useCallback(
    (msg, type = 'info') => {
      if (triggerToast) triggerToast(msg, type);
    },
    [triggerToast]
  );

  // "Invite a colleague" on the overview leads here: to the form, once what is above it has loaded, and only the first time.
  const inviteEmailRef = useRef(null);
  const inviteShown = useRef(false);
  useEffect(() => {
    if (loading || inviteShown.current || window.location.hash !== '#invite') return;
    inviteShown.current = true;
    document.getElementById('invite')?.scrollIntoView?.({ block: 'start' });
    inviteEmailRef.current?.focus({ preventScroll: true });
  }, [loading]);

  const handleCopy = (key, text) => {
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(''), 2000);
    notify('Copied to clipboard.', 'success');
  };

  // Again after anything that takes or frees a place, so the card never shows an old count.
  const loadPlan = useCallback(async () => {
    const res = await apiFetch('/api/v1/org/plan').catch(() => null);
    if (res?.ok) setPlan(await res.json());
  }, []);

  const loadOrgData = useCallback(async () => {
    if (!isAdmin) {
      setLoading(false);
      return;
    }
    setLoading(true);
    loadPlan();
    try {
      const [memRes, invRes, ssoRes, secRes] = await Promise.all([
        apiFetch('/api/v1/org/members'),
        apiFetch('/api/v1/org/invites'),
        apiFetch('/api/v1/org/sso/oidc'),
        apiFetch('/api/v1/org/security'),
      ]);
      if (secRes && secRes.ok) {
        const d = await secRes.json();
        setRequireMfa(Boolean(d.require_mfa));
      }

      if (memRes.ok) {
        const d = await memRes.json();
        setMembers(d.members || []);
      }
      if (invRes.ok) {
        const d = await invRes.json();
        setInvites(d.invites || []);
      }
      if (ssoRes.ok) {
        const d = await ssoRes.json();
        setOidcEnabled(Boolean(d.enabled));
        setOidcProvider(d.provider_name || 'OIDC SSO');
        setOidcIssuer(d.issuer_url || '');
        setOidcClientId(d.client_id || '');
        setOidcClientSecret(d.masked_client_secret || '');
        setOidcScopes(d.scopes || 'openid email profile');
        setOidcDomains(Array.isArray(d.allowed_domains) ? d.allowed_domains.join(', ') : '');
        setOidcDefaultRole(d.default_role || 'viewer');
        setOidcAutoProvision(d.auto_provision ?? true);
      }
    } catch (err) {
      notify(`Failed to load organization data: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [isAdmin, notify, loadPlan]);

  useEffect(() => {
    loadOrgData();
  }, [loadOrgData]);

  const handleToggleRequireMfa = async (next) => {
    if (next && !window.confirm('Require two-factor authentication for every member? Members without it will have to set it up at their next sign-in.')) return;
    try {
      const res = await apiFetch('/api/v1/org/security', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ require_mfa: next }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to update security policy.', 'error');
        return;
      }
      setRequireMfa(Boolean(data.require_mfa));
      notify(next ? 'Two-factor authentication is now required.' : 'Two-factor authentication is now optional.', 'success');
    } catch (err) {
      notify(`Error updating security policy: ${err.message}`, 'error');
    }
  };

  const handleResetMemberMfa = async (member) => {
    if (!window.confirm(`Reset two-factor authentication for ${member.email}? They will need to set it up again.`)) return;
    try {
      const res = await apiFetch(`/api/v1/org/members/${encodeURIComponent(member.id)}/mfa/reset`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to reset MFA.', 'error');
        return;
      }
      setMembers((prev) => prev.map((m) => (m.id === member.id ? { ...m, mfa_enabled: false } : m)));
      notify(`Reset MFA for ${member.email}.`, 'success');
    } catch (err) {
      notify(`Error resetting MFA: ${err.message}`, 'error');
    }
  };

  const handleUpdateMember = async (memberId, patch) => {
    try {
      const res = await apiFetch(`/api/v1/org/members/${encodeURIComponent(memberId)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to update member.', 'error');
        return;
      }
      setMembers((prev) => prev.map((m) => (m.id === memberId ? data : m)));
      loadPlan();
      notify(`Updated ${data.email}.`, 'success');
    } catch (err) {
      notify(`Error updating member: ${err.message}`, 'error');
    }
  };

  const handleRemoveMember = async (member) => {
    if (!window.confirm(`Remove ${member.email} from organization ${orgId}?`)) return;
    try {
      const res = await apiFetch(`/api/v1/org/members/${encodeURIComponent(member.id)}`, {
        method: 'DELETE',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to remove member.', 'error');
        return;
      }
      setMembers((prev) => prev.filter((m) => m.id !== member.id));
      loadPlan();
      notify(`Removed ${member.email} from organization.`, 'success');
    } catch (err) {
      notify(`Error removing member: ${err.message}`, 'error');
    }
  };

  const handleCreateInvite = async (e) => {
    e.preventDefault();
    setCreatingInvite(true);
    setNewInviteToken('');
    try {
      const res = await apiFetch('/api/v1/org/invites', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: inviteEmail.trim() || null,
          role: inviteRole,
          expires_hours: Number(inviteHours) || 72,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to create invite.', 'error');
        return;
      }
      setNewInviteToken(data.invite_token || '');
      setInviteEmail('');
      if (data.emailed) {
        setInviteDelivery(`Invite emailed to ${data.email}. You don't need to send them this token.`);
        notify(`Invite emailed to ${data.email}.`, 'success');
      } else if (data.email_problem) {
        setInviteDelivery(`${data.email_problem} Send ${data.email} this token yourself.`);
        notify('Invite created, but it was not emailed.', 'warning');
      } else {
        setInviteDelivery('Send this token to the person you are inviting.');
        notify('Single-use invite token created.', 'success');
      }
      loadOrgData();
    } catch (err) {
      notify(`Error creating invite: ${err.message}`, 'error');
    } finally {
      setCreatingInvite(false);
    }
  };

  const handleRevokeInvite = async (inviteId) => {
    try {
      const res = await apiFetch(`/api/v1/org/invites/${encodeURIComponent(inviteId)}`, {
        method: 'DELETE',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to revoke invite.', 'error');
        return;
      }
      setInvites((prev) => prev.filter((inv) => inv.id !== inviteId));
      loadPlan();
      notify('Invite revoked.', 'success');
    } catch (err) {
      notify(`Error revoking invite: ${err.message}`, 'error');
    }
  };

  const handleSaveOidc = async (e) => {
    e.preventDefault();
    setSavingOidc(true);
    try {
      const res = await apiFetch('/api/v1/org/sso/oidc', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: oidcEnabled,
          provider_name: oidcProvider.trim() || 'OIDC SSO',
          issuer_url: oidcIssuer.trim(),
          client_id: oidcClientId.trim(),
          client_secret:
            oidcClientSecret.includes('...') || oidcClientSecret.includes('••')
              ? null
              : oidcClientSecret,
          scopes: oidcScopes.trim() || 'openid email profile',
          allowed_domains: oidcDomains
            .split(',')
            .map((d) => d.trim())
            .filter(Boolean),
          default_role: oidcDefaultRole,
          auto_provision: oidcAutoProvision,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to save OIDC SSO settings.', 'error');
        return;
      }
      if (data.masked_client_secret) setOidcClientSecret(data.masked_client_secret);
      notify('OIDC SSO configuration saved.', 'success');
    } catch (err) {
      notify(`Error saving OIDC SSO: ${err.message}`, 'error');
    } finally {
      setSavingOidc(false);
    }
  };

  const handleVerifyOidc = async () => {
    setVerifyingOidc(true);
    setOidcDiscovery(null);
    try {
      const res = await apiFetch('/api/v1/org/sso/oidc/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ issuer_url: oidcIssuer.trim() || null }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.valid) {
        setOidcDiscovery({ ok: true, ...data });
        notify('OIDC discovery verified successfully.', 'success');
      } else {
        setOidcDiscovery({ ok: false, message: data.detail || 'Discovery failed.' });
        notify(data.detail || 'OIDC discovery verification failed.', 'error');
      }
    } catch (err) {
      setOidcDiscovery({ ok: false, message: err.message });
      notify(`Discovery error: ${err.message}`, 'error');
    } finally {
      setVerifyingOidc(false);
    }
  };

  if (!user) {
    return (
      <div className="zq-page-card">
        <h2 style={{ fontSize: 'var(--text-xl)', marginBottom: '8px' }}>Organization</h2>
        <p style={{ color: 'var(--text-muted)', fontSize: 'var(--text-base)' }}>
          Sign in with an organization administrator account to manage members, invites, and Single Sign-On (OIDC and SAML).
        </p>
      </div>
    );
  }

  if (!isAdmin) {
    return (
      <div className="zq-page-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '10px' }}>
          <Lock size={20} color="var(--color-amber-500)" />
          <h2 style={{ fontSize: 'var(--text-xl)', margin: 0 }}>Organization</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: 'var(--text-base)' }}>
          You are signed in as <strong>{user.email}</strong> ({user.role}) in organization <code>{orgId}</code>.
          Only users with the <code>admin</code> role can manage members, invitations, and Single Sign-On settings.
        </p>
      </div>
    );
  }

  return (
    <div className="zq-stack-lg">
      {/* Header Banner */}
      <div
        style={{
          background: 'var(--frame), var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: 'var(--radius-lg)',
          padding: '22px 24px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '12px',
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Users size={22} color="var(--color-violet-500)" />
            <h2 style={{ fontSize: 'var(--text-xl)', fontWeight: 700, margin: 0 }}>Organization</h2>
          </div>
          <div style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginTop: '6px', display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <span>Organization ID:</span>
            <code style={{ background: 'rgba(var(--rgb-violet-500), 0.15)', color: 'var(--color-violet-300)', padding: '2px 8px', borderRadius: 'var(--radius-sm)' }}>{orgId}</code>
            <button
              type="button"
              className="btn btn-secondary"
              style={{ padding: '3px 8px', fontSize: 'var(--text-2xs)' }}
              onClick={() => handleCopy('org', orgId)}
            >
              {copiedKey === 'org' ? <Check size={12} /> : <Copy size={12} />} Copy ID
            </button>
          </div>
        </div>
        <button type="button" className="btn btn-secondary" onClick={loadOrgData} disabled={loading}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      {plan && <PlanCard plan={plan} />}

      {/* 1. Members Management */}
      <div className="zq-page-card">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '14px' }}>
          <div className="zq-row">
            <Shield size={18} color="var(--color-cyan-500)" />
            <h3 style={{ fontSize: 'var(--text-lg)', margin: 0 }}>Organization Members ({members.length})</h3>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={requireMfa}
              onChange={(e) => handleToggleRequireMfa(e.target.checked)}
              aria-label="Require two-factor authentication for all members"
            />
            <span>Require two-factor authentication</span>
          </label>
        </div>

        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-sm)' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-color)', textAlign: 'left', color: 'var(--text-muted)' }}>
                <th style={{ padding: '10px 8px' }}>Member</th>
                <th style={{ padding: '10px 8px' }}>Role</th>
                <th style={{ padding: '10px 8px' }}>Status</th>
                <th style={{ padding: '10px 8px' }}>2FA</th>
                <th style={{ padding: '10px 8px', textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => {
                const isSelf = m.id === user.id;
                return (
                  <tr key={m.id} style={{ borderBottom: '1px solid rgba(var(--rgb-white), 0.06)' }}>
                    <td style={{ padding: '10px 8px' }}>
                      <div style={{ fontWeight: 600 }}>
                        {m.full_name || m.email}{' '}
                        {isSelf && <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--color-cyan-400)' }}>(You)</span>}
                      </div>
                      <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>{m.email}</div>
                    </td>
                    <td style={{ padding: '10px 8px' }}>
                      <select
                        aria-label={`Role of ${m.full_name || m.email}`}
                        className="form-input"
                        style={{ width: '130px', padding: '5px 8px', fontSize: 'var(--text-xs)' }}
                        value={m.role}
                        onChange={(e) => handleUpdateMember(m.id, { role: e.target.value })}
                      >
                        <option value="viewer">viewer</option>
                        <option value="operator">operator</option>
                        <option value="admin">admin</option>
                      </select>
                    </td>
                    <td style={{ padding: '10px 8px' }}>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        style={{
                          padding: '4px 10px',
                          fontSize: 'var(--text-2xs)',
                          borderColor: m.is_active ? 'rgba(var(--rgb-emerald-500), 0.4)' : 'rgba(var(--rgb-red-500), 0.4)',
                          color: m.is_active ? 'var(--color-emerald-400)' : 'var(--color-red-300)',
                        }}
                        onClick={() => handleUpdateMember(m.id, { is_active: !m.is_active })}
                      >
                        {m.is_active ? 'Active' : 'Suspended'}
                      </button>
                    </td>
                    <td style={{ padding: '10px 8px' }}>
                      <span style={{ fontSize: 'var(--text-xs)', color: m.mfa_enabled ? 'var(--color-emerald-400)' : 'var(--text-muted)' }}>
                        {m.mfa_enabled ? 'On' : 'Off'}
                      </span>
                      {m.mfa_enabled && !isSelf && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: '3px 8px', fontSize: 'var(--text-2xs)', marginLeft: '8px' }}
                          onClick={() => handleResetMemberMfa(m)}
                        >
                          Reset
                        </button>
                      )}
                    </td>
                    <td style={{ padding: '10px 8px', textAlign: 'right' }}>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        style={{ padding: '5px 10px', fontSize: 'var(--text-xs)', color: 'var(--color-red-300)' }}
                        disabled={isSelf}
                        title={isSelf ? 'Cannot remove your own account' : 'Remove member'}
                        onClick={() => handleRemoveMember(m)}
                      >
                        <Trash2 size={14} /> Remove
                      </button>
                    </td>
                  </tr>
                );
              })}
              {members.length === 0 && (
                <tr>
                  <td colSpan={5} style={{ padding: '16px 8px', color: 'var(--text-muted)' }}>
                    {loading ? 'Loading members...' : 'No members found.'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 2. Invitations Manager */}
      <div id="invite" className="zq-page-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '14px' }}>
          <UserPlus size={18} color="var(--color-emerald-500)" />
          <h3 style={{ fontSize: 'var(--text-lg)', margin: 0 }}>Invitations ({invites.length})</h3>
        </div>

        <form
          onSubmit={handleCreateInvite}
          style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr auto', gap: '10px', alignItems: 'end', marginBottom: '16px' }}
        >
          <div>
            <label htmlFor="orgadmin-invite-email" className="form-label">Target Email (optional)</label>
            <input
              id="orgadmin-invite-email"
              ref={inviteEmailRef}
              type="email"
              className="form-input"
              placeholder="teammate@company.com"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-assigned-role" className="form-label">Assigned Role</label>
            <select id="orgadmin-assigned-role" className="form-input" value={inviteRole} onChange={(e) => setInviteRole(e.target.value)}>
              <option value="viewer">viewer</option>
              <option value="operator">operator</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <div>
            <label htmlFor="orgadmin-expires-hours" className="form-label">Expires (hours)</label>
            <input id="orgadmin-expires-hours"
              type="number"
              min={1}
              max={720}
              className="form-input"
              value={inviteHours}
              onChange={(e) => setInviteHours(e.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={creatingInvite}>
            <UserPlus size={15} /> {creatingInvite ? 'Creating...' : 'Create Invite'}
          </button>
        </form>

        {newInviteToken && (
          <div
            style={{
              background: 'rgba(var(--rgb-emerald-500), 0.12)',
              border: '1px solid rgba(var(--rgb-emerald-500), 0.35)',
              borderRadius: 'var(--radius-sm)',
              padding: '12px 14px',
              marginBottom: '16px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '10px',
              flexWrap: 'wrap',
            }}
          >
            <div style={{ fontSize: 'var(--text-sm)' }}>
              <div style={{ fontWeight: 600, color: 'var(--color-emerald-400)', marginBottom: '4px' }}>
                One-Time Invite Token (shown once):
              </div>
              <code style={{ wordBreak: 'break-all' }}>{newInviteToken}</code>
              <p className="zq-invite-delivery">{inviteDelivery}</p>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => handleCopy('invite', newInviteToken)}
            >
              {copiedKey === 'invite' ? <Check size={14} /> : <Copy size={14} />} Copy Token
            </button>
          </div>
        )}

        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-sm)' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-color)', textAlign: 'left', color: 'var(--text-muted)' }}>
                <th style={{ padding: '8px' }}>Target Email</th>
                <th style={{ padding: '8px' }}>Role</th>
                <th style={{ padding: '8px' }}>Status</th>
                <th style={{ padding: '8px' }}>Expires At</th>
                <th style={{ padding: '8px', textAlign: 'right' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {invites.map((inv) => {
                const isUsed = Boolean(inv.used_at);
                return (
                  <tr key={inv.id} style={{ borderBottom: '1px solid rgba(var(--rgb-white), 0.06)' }}>
                    <td style={{ padding: '8px' }}>{inv.email || 'Any email'}</td>
                    <td style={{ padding: '8px' }}><code>{inv.role}</code></td>
                    <td style={{ padding: '8px' }}>
                      <span style={{ color: isUsed ? 'var(--color-gray-400)' : 'var(--color-emerald-400)', fontWeight: 600 }}>
                        {isUsed ? 'Redeemed' : 'Active'}
                      </span>
                    </td>
                    <td style={{ padding: '8px', color: 'var(--text-muted)' }}>{inv.expires_at || '-'}</td>
                    <td style={{ padding: '8px', textAlign: 'right' }}>
                      {!isUsed && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: '4px 9px', fontSize: 'var(--text-2xs)', color: 'var(--color-red-300)' }}
                          onClick={() => handleRevokeInvite(inv.id)}
                        >
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
              {invites.length === 0 && (
                <tr>
                  <td colSpan={5} style={{ padding: '14px 8px', color: 'var(--text-muted)' }}>
                    No invitations created yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 3. OIDC Single Sign-On (SSO) Configuration */}
      <div className="zq-page-card">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px', flexWrap: 'wrap', gap: '8px' }}>
          <div className="zq-row">
            <KeyRound size={18} color="var(--color-violet-500)" />
            <h3 style={{ fontSize: 'var(--text-lg)', margin: 0 }}>OpenID Connect (OIDC) Single Sign-On</h3>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-sm)', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={oidcEnabled}
              onChange={(e) => setOidcEnabled(e.target.checked)}
            />
            <span>Enable OIDC SSO for {orgId}</span>
          </label>
        </div>

        <div
          style={{
            background: 'rgba(var(--rgb-violet-500), 0.08)',
            border: '1px solid rgba(var(--rgb-violet-500), 0.25)',
            borderRadius: 'var(--radius-sm)',
            padding: '10px 14px',
            marginBottom: '16px',
            fontSize: 'var(--text-xs)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '10px',
            flexWrap: 'wrap',
          }}
        >
          <div>
            <span className="zq-text-muted">Redirect / Callback URI: </span>
            <code>{callbackUrl}</code>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ padding: '4px 9px', fontSize: 'var(--text-2xs)' }}
            onClick={() => handleCopy('cb', callbackUrl)}
          >
            {copiedKey === 'cb' ? <Check size={12} /> : <Copy size={12} />} Copy URI
          </button>
        </div>

        <form onSubmit={handleSaveOidc} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '14px' }}>
          <div>
            <label className="form-label">Provider Display Name</label>
            <input
              type="text"
              className="form-input"
              placeholder="Okta / Microsoft Entra ID / Google"
              value={oidcProvider}
              onChange={(e) => setOidcProvider(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-issuer-url-discovery-base" className="form-label">Issuer URL (Discovery Base)</label>
            <input id="orgadmin-issuer-url-discovery-base"
              type="url"
              className="form-input"
              placeholder="https://login.microsoftonline.com/<tenant>/v2.0"
              value={oidcIssuer}
              onChange={(e) => setOidcIssuer(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-client-id" className="form-label">Client ID</label>
            <input id="orgadmin-client-id"
              type="text"
              className="form-input"
              placeholder="oidc-client-id"
              value={oidcClientId}
              onChange={(e) => setOidcClientId(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-client-secret-encrypted-at-rest" className="form-label">Client Secret (encrypted at rest)</label>
            <input id="orgadmin-client-secret-encrypted-at-rest"
              type="password"
              className="form-input"
              placeholder="Optional for public PKCE clients"
              value={oidcClientSecret}
              onChange={(e) => setOidcClientSecret(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-scopes" className="form-label">Scopes</label>
            <input id="orgadmin-scopes"
              type="text"
              className="form-input"
              value={oidcScopes}
              onChange={(e) => setOidcScopes(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-allowed-email-domains-comma-separated" className="form-label">Allowed Email Domains (comma-separated)</label>
            <input id="orgadmin-allowed-email-domains-comma-separated"
              type="text"
              className="form-input"
              placeholder="acme.com, engineering.acme.com"
              value={oidcDomains}
              onChange={(e) => setOidcDomains(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="orgadmin-default-role-for-new-sso-users" className="form-label">Default Role for New SSO Users</label>
            <select id="orgadmin-default-role-for-new-sso-users"
              className="form-input"
              value={oidcDefaultRole}
              onChange={(e) => setOidcDefaultRole(e.target.value)}
            >
              <option value="viewer">viewer</option>
              <option value="operator">operator</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', paddingTop: '20px' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-sm)', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={oidcAutoProvision}
                onChange={(e) => setOidcAutoProvision(e.target.checked)}
              />
              <span>Auto-provision (JIT) new members on first SSO login</span>
            </label>
          </div>

          <div style={{ gridColumn: 'span 2', display: 'flex', gap: '10px', flexWrap: 'wrap', marginTop: '4px' }}>
            <button type="submit" className="btn btn-primary" disabled={savingOidc}>
              <KeyRound size={15} /> {savingOidc ? 'Saving...' : 'Save OIDC Configuration'}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={verifyingOidc || !oidcIssuer.trim()}
              onClick={handleVerifyOidc}
            >
              <RefreshCw size={15} /> {verifyingOidc ? 'Testing...' : 'Test OIDC Discovery'}
            </button>
          </div>
        </form>

        {oidcDiscovery && (
          <div
            style={{
              marginTop: '14px',
              padding: '12px 14px',
              borderRadius: 'var(--radius-sm)',
              fontSize: 'var(--text-xs)',
              background: oidcDiscovery.ok ? 'rgba(var(--rgb-emerald-500), 0.12)' : 'rgba(var(--rgb-red-500), 0.12)',
              border: `1px solid ${oidcDiscovery.ok ? 'rgba(var(--rgb-emerald-500), 0.35)' : 'rgba(var(--rgb-red-500), 0.35)'}`,
              color: oidcDiscovery.ok ? 'var(--color-emerald-400)' : 'var(--color-red-300)',
            }}
          >
            {oidcDiscovery.ok ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600 }}>
                  <CheckCircle2 size={15} /> Discovery Verified ({oidcDiscovery.issuer})
                </div>
                <div className="zq-text-muted">JWKS URI: {oidcDiscovery.jwks_uri}</div>
              </div>
            ) : (
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <AlertCircle size={15} /> {oidcDiscovery.message}
              </div>
            )}
          </div>
        )}
      </div>

      {/* 4. SAML Single Sign-On */}
      <SamlSettingsCard orgId={orgId} notify={notify} />

      {/* 5. SCIM user provisioning */}
      <ScimSettingsCard notify={notify} />

      {/* 6. Export, import and deletion */}
      <OrganizationDataCard orgId={orgId} notify={notify} onImported={onImported} onDeleted={onDeleted} />
    </div>
  );
}
