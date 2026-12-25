import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { Bell, Volume2, ShieldCheck, Radio, Key, Plus, Trash2, Copy, Check } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import AlertDestinationsCard from '../components/AlertDestinationsCard';

const INBOUND_WEBHOOK_PATHS = {
  pagerduty: '/api/v1/integrations/pagerduty/webhook',
  alertmanager: '/api/v1/integrations/alertmanager/webhook',
  opsgenie: '/api/v1/integrations/opsgenie/webhook',
  slack: '/api/v1/integrations/slack/actions',
};

/**
 * @param {{
 *   alertPersona: string,
 *   setAlertPersona: (...args: any[]) => any,
 *   clusters?: Array<object>,
 *   handleSoundTest: (...args: any[]) => any,
 *   triggerToast?: (...args: any[]) => any,
 *   user?: object | null,
 * }} props
 */
export default function AlertsPage({
  alertPersona,
  setAlertPersona,
  clusters = [],
  handleSoundTest,
  triggerToast,
  user = null,
}) {
  const [integrationConfigs, setIntegrationConfigs] = useState([]);
  const [intgProvider, setIntgProvider] = useState('pagerduty');
  const [intgName, setIntgName] = useState('');
  const [intgSigningSecret, setIntgSigningSecret] = useState('');
  const [creatingIntg, setCreatingIntg] = useState(false);
  const [issuedIntg, setIssuedIntg] = useState(null);
  const [copiedIntgField, setCopiedIntgField] = useState(null);
  const [intgAdminUnavailable, setIntgAdminUnavailable] = useState(false);

  const loadIntegrationConfigs = useCallback(async () => {
    try {
      const res = await apiFetch('/api/v1/integrations/configs');
      if (res.ok) {
        const data = await res.json();
        setIntegrationConfigs(data.configs || []);
        setIntgAdminUnavailable(false);
      } else if (res.status === 401 || res.status === 403) {
        setIntgAdminUnavailable(true);
      }
    } catch {
      // Offline or unauthenticated
    }
  }, []);

  useEffect(() => {
    loadIntegrationConfigs();
  }, [loadIntegrationConfigs]);

  const handleCreateIntegration = async (e) => {
    e.preventDefault();
    if (!intgName.trim()) return;
    setCreatingIntg(true);
    soundFx.playClick();
    try {
      const res = await apiFetch('/api/v1/integrations/configs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          provider: intgProvider,
          name: intgName.trim(),
          signing_secret: intgSigningSecret.trim() || undefined,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.webhook_token) {
        setIssuedIntg(data);
        setIntgName('');
        setIntgSigningSecret('');
        loadIntegrationConfigs();
        if (triggerToast) triggerToast(`Created ${data.provider} inbound webhook token!`, 'success');
      } else if (triggerToast) {
        triggerToast(data.detail || 'Failed to create integration token (Admin role required).', 'error');
      }
    } catch (err) {
      if (triggerToast) triggerToast(err.message || 'Failed to create integration token.', 'error');
    } finally {
      setCreatingIntg(false);
    }
  };

  const handleRevokeIntegration = async (cfgId) => {
    soundFx.playClick();
    try {
      const res = await apiFetch(`/api/v1/integrations/configs/${encodeURIComponent(cfgId)}`, {
        method: 'DELETE',
      });
      if (res.ok) {
        loadIntegrationConfigs();
        if (triggerToast) triggerToast('Inbound integration token revoked.', 'info');
      } else if (triggerToast) {
        const data = await res.json().catch(() => ({}));
        triggerToast(data.detail || 'Failed to revoke integration token.', 'error');
      }
    } catch {
      if (triggerToast) triggerToast('Failed to revoke integration token.', 'error');
    }
  };

  const copyIntegrationText = (text, key) => {
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopiedIntgField(key);
    soundFx.playClick();
    setTimeout(() => setCopiedIntgField((prev) => (prev === key ? null : prev)), 2000);
  };
  const getPersonaLabel = (key) => {
    switch (key) {
      case 'devops_witty': return 'Subtle Chime';
      case 'executive': return 'Executive Bell';
      case 'standard': return 'High-Priority Ping';
      default: return 'Subtle Chime';
    }
  };

  const handlePersonaChange = (newPersona) => {
    setAlertPersona(newPersona);
    localStorage.setItem('zelqora_alert_persona', newPersona);
    if (newPersona === 'devops_witty') soundFx.playHealSweep();
    else if (newPersona === 'executive') soundFx.playSuccess();
    else soundFx.playOrbitPing();
    if (triggerToast) triggerToast(`Alert sound set to: ${getPersonaLabel(newPersona)}`, "info");
  };

  const handleTestAlert = () => {
    if (alertPersona === 'devops_witty') handleSoundTest('heal');
    else if (alertPersona === 'executive') handleSoundTest('success');
    else handleSoundTest('orbit');
  };

  return (
    <div className="zq-stack-lg">
      {/* Header */}
      <div className="zq-page-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '42px',
            height: '42px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--accent-soft)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}>
            <Bell size={22} color="var(--color-white)" />
          </div>
          <div>
            <h3 style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>
              Alerting & Notifications
            </h3>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
              Configure browser sound cues and where this organization's alerts are sent
            </p>
          </div>
        </div>
      </div>

      {/* Browser sound card */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: '20px' }}>
        {/* CARD 1: Audio Notifications */}
        <div style={{
          background: 'var(--frame), var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: 'var(--radius-lg)',
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between'
        }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '14px' }}>
              <Volume2 size={18} color="var(--color-violet-400)" />
              <h4 style={{ fontSize: 'var(--text-base)', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>
                1. Browser Sound Notifications
              </h4>
            </div>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', marginBottom: '18px', lineHeight: 1.5 }}>
              Plays a clean, synthesized audio cue directly in your browser whenever an incident is auto-detected or healed.
            </p>

            <label htmlFor="alerts-audio-sound-theme" style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', display: 'block', marginBottom: '6px', fontWeight: 600 }}>
              Audio Sound Theme
            </label>
            <select id="alerts-audio-sound-theme" 
              value={alertPersona}
              onChange={(e) => handlePersonaChange(e.target.value)}
              style={{
                width: '100%',
                padding: '11px 14px',
                background: 'var(--color-slate-900)',
                border: '1px solid var(--border-color)',
                color: 'var(--color-white)',
                borderRadius: 'var(--radius-sm)',
                marginBottom: '18px',
                fontSize: 'var(--text-sm)'
              }}
            >
              <option value="devops_witty">Subtle Chime (Gentle Harmonic for Open Offices)</option>
              <option value="executive">Executive Bell (Warm Resonant Tone for Status Updates)</option>
              <option value="standard">High-Priority Ping (Clean Sonar for Urgent Incidents)</option>
            </select>
          </div>

          <div style={{ display: 'flex', gap: '10px' }}>
            <button 
              className="btn btn-primary" 
              onClick={handleTestAlert}
              style={{
                fontSize: 'var(--text-xs)',
                flex: 1,
                justifyContent: 'center'
              }}
            >
              <Volume2 size={15} />
              <span>Preview Sound ({getPersonaLabel(alertPersona)})</span>
            </button>
          </div>
        </div>

      </div>

      {/* CARD 2: Outbound alert destinations (per organization, stored on the server) */}
      <AlertDestinationsCard clusters={clusters} user={user} triggerToast={triggerToast} />

      {/* CARD 3: Inbound Incident & ChatOps Webhook Tokens (PagerDuty, Alertmanager, Opsgenie, Slack) */}
      <div style={{
        background: 'var(--frame), var(--bg-card)',
        border: '1px solid var(--border-color)',
        borderRadius: 'var(--radius-lg)',
        padding: '24px',
        display: 'flex',
        flexDirection: 'column',
        gap: '16px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <Key size={18} color="var(--color-emerald-400)" />
              <h4 style={{ fontSize: 'var(--text-base)', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>
                3. Inbound Webhook Integrations (PagerDuty • Alertmanager • Opsgenie • Slack)
              </h4>
            </div>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', margin: '6px 0 0 0', lineHeight: 1.5 }}>
              Issue scoped <code>X-Zelqora-Integration-Token</code> credentials (<code>zq_int_...</code>) and optional HMAC signing secrets for external alert ingestion and Slack approval callbacks.
            </p>
          </div>
        </div>

        {intgAdminUnavailable ? (
          <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', padding: '8px 0' }}>
            Sign in with an organization <strong>Admin</strong> account to create or revoke inbound integration tokens.
          </div>
        ) : (
          <>
            <form
              onSubmit={handleCreateIntegration}
              style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '12px', alignItems: 'end' }}
            >
              <div>
                <label htmlFor="alerts-provider" className="form-label">Provider</label>
                <select id="alerts-provider"
                  className="form-input"
                  value={intgProvider}
                  onChange={(e) => setIntgProvider(e.target.value)}
                >
                  <option value="pagerduty">PagerDuty Events Webhook</option>
                  <option value="alertmanager">Prometheus Alertmanager</option>
                  <option value="opsgenie">Atlassian Opsgenie</option>
                  <option value="slack">Slack Actions & Slash Commands</option>
                </select>
              </div>

              <div>
                <label htmlFor="alerts-integration-name" className="form-label">Integration Name</label>
                <input id="alerts-integration-name"
                  type="text"
                  className="form-input"
                  placeholder="e.g. Prod PagerDuty Sync"
                  value={intgName}
                  onChange={(e) => setIntgName(e.target.value)}
                  required
                />
              </div>

              <div>
                <label htmlFor="alerts-hmac-signing-secret-optional" className="form-label">HMAC Signing Secret (Optional)</label>
                <input id="alerts-hmac-signing-secret-optional"
                  type="password"
                  className="form-input"
                  placeholder="Provider signing secret"
                  value={intgSigningSecret}
                  onChange={(e) => setIntgSigningSecret(e.target.value)}
                />
              </div>

              <div>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={creatingIntg || !intgName.trim()}
                  style={{ width: '100%', justifyContent: 'center', padding: '10px 14px' }}
                >
                  <Plus size={15} />
                  <span>{creatingIntg ? 'Creating...' : 'Issue Webhook Token'}</span>
                </button>
              </div>
            </form>

            {issuedIntg && (
              <div style={{
                background: 'rgba(var(--rgb-emerald-500), 0.1)',
                border: '1px solid rgba(var(--rgb-emerald-500), 0.35)',
                borderRadius: 'var(--radius-sm)',
                padding: '12px 14px',
                fontSize: 'var(--text-xs)'
              }}>
                <div style={{ fontWeight: 700, color: 'var(--color-emerald-300)', marginBottom: '6px' }}>
                  One-Time Token Issued for {issuedIntg.name} ({issuedIntg.provider}) — copy now:
                </div>
                <div className="zq-code-row" style={{ marginBottom: '8px' }}>
                  <code data-testid="issued-integration-token">{issuedIntg.webhook_token}</code>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: '4px 10px', fontSize: 'var(--text-2xs)' }}
                    onClick={() => copyIntegrationText(issuedIntg.webhook_token, 'tok')}
                  >
                    {copiedIntgField === 'tok' ? <Check size={12} color="var(--color-emerald-400)" /> : <Copy size={12} />}
                    <span>{copiedIntgField === 'tok' ? 'Copied' : 'Copy Token'}</span>
                  </button>
                </div>
                <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>
                  Endpoint:{' '}
                  <code>{`${typeof window !== 'undefined' ? window.location.origin : ''}${INBOUND_WEBHOOK_PATHS[issuedIntg.provider] || '/api/v1/integrations/pagerduty/webhook'}`}</code>{' '}
                  • Header: <code>X-Zelqora-Integration-Token</code>
                </div>
              </div>
            )}

            {integrationConfigs.length > 0 && (
              <div className="zq-table-shell">
                <table className="data-table" style={{ margin: 0 }}>
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Provider</th>
                      <th>Endpoint</th>
                      <th>HMAC</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {integrationConfigs.map((cfg) => (
                      <tr key={cfg.id}>
                        <td style={{ fontWeight: 600 }}>{cfg.name}</td>
                        <td style={{ textTransform: 'uppercase', fontSize: 'var(--text-xs)', fontFamily: 'var(--font-mono)' }}>{cfg.provider}</td>
                        <td>
                          <code style={{ fontSize: 'var(--text-2xs)', color: 'var(--color-cyan-300)' }}>
                            {INBOUND_WEBHOOK_PATHS[cfg.provider] || '/api/v1/integrations/webhook'}
                          </code>
                        </td>
                        <td>{cfg.has_signing_secret ? 'Enabled' : 'Token-only'}</td>
                        <td>
                          <span className={`badge ${cfg.is_active ? 'badge-healthy' : 'badge-offline'}`} style={{ fontSize: 'var(--text-2xs)' }}>
                            {cfg.is_active ? 'Active' : 'Revoked'}
                          </span>
                        </td>
                        <td>
                          {cfg.is_active && (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() => handleRevokeIntegration(cfg.id)}
                              style={{ padding: '4px 10px', fontSize: 'var(--text-2xs)', color: 'var(--color-red-300)' }}
                            >
                              <Trash2 size={12} /> Revoke
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>

      {/* Integration Status Bar */}
      <div style={{
        background: 'rgba(var(--rgb-slate-900), 0.6)',
        border: '1px solid var(--border-color)',
        borderRadius: 'var(--radius-lg)',
        padding: '16px 20px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: '14px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-sm)', color: 'var(--color-slate-200)', fontWeight: 600 }}>
          <ShieldCheck size={16} color="var(--color-emerald-500)" />
          <span>Live Notification Channels:</span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap', fontSize: 'var(--text-xs)' }}>
          <span style={{
            padding: '4px 10px',
            borderRadius: 'var(--radius-sm)',
            background: 'rgba(var(--rgb-emerald-500), 0.15)',
            border: '1px solid rgba(var(--rgb-emerald-500), 0.3)',
            color: 'var(--color-emerald-400)',
            display: 'inline-flex',
            alignItems: 'center',
            gap: '5px'
          }}>
            <Radio size={12} />
            Browser Audio: Ready ({getPersonaLabel(alertPersona)})
          </span>

          <span style={{
            padding: '4px 10px',
            borderRadius: 'var(--radius-sm)',
            background: clusters && clusters.length > 0 ? 'rgba(var(--rgb-cyan-500), 0.15)' : 'rgba(var(--rgb-slate-400), 0.1)',
            border: `1px solid ${clusters && clusters.length > 0 ? 'rgba(var(--rgb-cyan-500), 0.3)' : 'rgba(var(--rgb-slate-400), 0.2)'}`,
            color: clusters && clusters.length > 0 ? 'var(--color-cyan-400)' : 'var(--color-slate-400)'
          }}>
            {clusters && clusters.length > 0 ? `Fleet Scope: ${clusters.length} Cluster(s)` : 'Fleet Scope: 0 Clusters'}
          </span>
        </div>
      </div>
    </div>
  );
}

