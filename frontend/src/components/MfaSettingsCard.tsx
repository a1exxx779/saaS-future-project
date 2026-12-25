import { useCallback, useEffect, useState } from 'react';
import type { CSSProperties, FormEvent } from 'react';
import { ShieldCheck, ShieldOff, RefreshCw } from 'lucide-react';
import { apiFetch } from '../api/client';
import MfaEnrollment, { formatApiError } from './MfaEnrollment';
import type { MfaStatus } from '../types/api';

type ToastType = 'info' | 'success' | 'warning' | 'error';
type Mode = 'idle' | 'enroll' | 'disable' | 'regenerate';

export interface MfaSettingsCardProps {
  triggerToast?: (msg: string, type?: ToastType) => void;
}

const cardStyle: CSSProperties = {
  background: 'var(--frame), var(--bg-card)',
  border: '1px solid var(--border-color)',
  borderRadius: 'var(--radius-lg)',
  padding: '24px',
};

/** Two-factor authentication settings for the signed-in user: enroll, regenerate recovery codes, turn off. */
export default function MfaSettingsCard({ triggerToast }: MfaSettingsCardProps) {
  const [status, setStatus] = useState<MfaStatus | null>(null);
  const [mode, setMode] = useState<Mode>('idle');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [newCodes, setNewCodes] = useState<string[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const notify = useCallback((msg: string, type: ToastType) => triggerToast?.(msg, type), [triggerToast]);

  const loadStatus = useCallback(async () => {
    try {
      const res = await apiFetch('/api/v1/auth/mfa/status');
      if (res.ok) setStatus((await res.json()) as MfaStatus);
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const reset = () => {
    setMode('idle');
    setPassword('');
    setCode('');
    setError('');
  };

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const isDisable = mode === 'disable';
      const res = await apiFetch(isDisable ? '/api/v1/auth/mfa/disable' : '/api/v1/auth/mfa/recovery-codes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(isDisable ? { password, code: code.trim() } : { code: code.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(formatApiError(data.detail) || 'Request failed.');
      if (isDisable) {
        notify('Two-factor authentication is off.', 'warning');
      } else {
        setNewCodes(data.recovery_codes || []);
      }
      reset();
      loadStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  if (!status) return null;

  return (
    <div style={cardStyle} data-testid="mfa-settings-card">
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '10px' }}>
        {status.enabled ? <ShieldCheck size={20} color="var(--status-healthy)" /> : <ShieldOff size={20} color="var(--text-muted)" />}
        <h4 style={{ fontSize: 'var(--text-lg)', fontWeight: 700, margin: 0 }}>Two-factor authentication</h4>
        <span style={{ marginLeft: 'auto', fontSize: 'var(--text-2xs)', color: status.enabled ? 'var(--status-healthy)' : 'var(--text-muted)' }}>
          {status.enabled ? 'On' : 'Off'}
        </span>
      </div>

      {status.sso_account && !status.enabled ? (
        <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)' }}>
          You sign in with SSO. Two-factor authentication is handled by your identity provider.
        </p>
      ) : (
        <>
          <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginBottom: '12px' }}>
            {status.enabled
              ? `Sign-in asks for a code from your authenticator app. Recovery codes left: ${status.recovery_codes_remaining}.`
              : 'Add a second step to sign-in with an authenticator app (TOTP).'}
            {status.org_requires_mfa && ' Your organization requires it.'}
          </p>

          {newCodes && (
            <div style={{ marginBottom: '12px' }}>
              <p style={{ fontSize: 'var(--text-sm)' }}>New recovery codes (your old ones no longer work):</p>
              <pre style={{ padding: '12px', background: 'rgba(var(--rgb-black), 0.3)', borderRadius: 'var(--radius-sm)', userSelect: 'all' }}>
                {newCodes.join('\n')}
              </pre>
              <button type="button" className="btn btn-secondary" onClick={() => setNewCodes(null)}>
                I saved them
              </button>
            </div>
          )}

          {mode === 'enroll' && (
            <MfaEnrollment
              onCancel={reset}
              onDone={() => {
                reset();
                notify('Two-factor authentication is on.', 'success');
                loadStatus();
              }}
            />
          )}

          {(mode === 'disable' || mode === 'regenerate') && (
            <form onSubmit={submit}>
              {mode === 'disable' && (
                <div className="form-group">
                  <label className="form-label" htmlFor="mfa-disable-password">Password</label>
                  <input
                    id="mfa-disable-password"
                    type="password"
                    className="form-input"
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                </div>
              )}
              <div className="form-group">
                <label className="form-label" htmlFor="mfa-settings-code">Current authenticator code</label>
                <input
                  id="mfa-settings-code"
                  className="form-input"
                  autoComplete="one-time-code"
                  maxLength={16}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  required
                />
              </div>
              {error && <p role="alert" style={{ color: 'var(--status-critical)', fontSize: 'var(--text-sm)' }}>{error}</p>}
              <div style={{ display: 'flex', gap: '8px' }}>
                <button type="button" className="btn btn-secondary" onClick={reset}>Cancel</button>
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  {mode === 'disable' ? 'Turn off MFA' : 'Generate new codes'}
                </button>
              </div>
            </form>
          )}

          {mode === 'idle' && (
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              {!status.enabled && (
                <button type="button" className="btn btn-primary" onClick={() => setMode('enroll')}>
                  <ShieldCheck size={16} />
                  <span>Set up two-factor authentication</span>
                </button>
              )}
              {status.enabled && (
                <button type="button" className="btn btn-secondary" onClick={() => setMode('regenerate')}>
                  <RefreshCw size={14} />
                  <span>New recovery codes</span>
                </button>
              )}
              {status.enabled && !status.org_requires_mfa && (
                <button type="button" className="btn btn-secondary" onClick={() => setMode('disable')}>
                  Turn off
                </button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
