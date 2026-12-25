import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ShieldCheck, Copy, Check } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { ApiErrorDetail, MfaEnableResponse, MfaSetupResponse } from '../types/api';

const errorMessage = (err: unknown): string => (err instanceof Error ? err.message : String(err));

export const formatApiError = (detail: ApiErrorDetail): string => {
  if (!detail) return '';
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => String(d?.msg || '').replace(/^Value error, /, '')).filter(Boolean).join(' ');
  }
  return String(detail);
};

/**
 * TOTP enrollment: shows the secret / otpauth URI, confirms a code, then shows the one-time recovery codes.
 * `authToken` is only passed during sign-in enrollment (the short-lived mfa_token); otherwise the session is used.
 * `onDone(result)` receives the /auth/mfa/enable response (with `session` when enrolling at sign-in).
 */
export interface MfaEnrollmentProps {
  authToken?: string;
  onDone?: (result: MfaEnableResponse) => void;
  onCancel?: () => void;
}

export default function MfaEnrollment({ authToken, onDone, onCancel }: MfaEnrollmentProps) {
  const [setup, setSetup] = useState<MfaSetupResponse | null>(null);
  const [code, setCode] = useState('');
  const [result, setResult] = useState<MfaEnableResponse | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState('');

  const authHeaders: Record<string, string> = authToken ? { Authorization: `Bearer ${authToken}` } : {};

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch('/api/v1/auth/mfa/setup', { method: 'POST', headers: authHeaders });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(formatApiError(data.detail) || 'Could not start MFA setup.');
        if (!cancelled) setSetup(data as MfaSetupResponse);
      } catch (err) {
        if (!cancelled) setError(errorMessage(err));
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authToken]);

  const copy = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      setTimeout(() => setCopied(''), 1500);
    } catch {
      setCopied('');
    }
  };

  const confirm = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const res = await apiFetch('/api/v1/auth/mfa/enable', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders },
        body: JSON.stringify({ code: code.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(formatApiError(data.detail) || 'Invalid verification code.');
      setResult(data as MfaEnableResponse);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    const codesText = (result.recovery_codes || []).join('\n');
    return (
      <div data-testid="mfa-recovery-codes">
        <p style={{ fontSize: 'var(--text-sm)', marginBottom: '10px' }}>
          <strong>MFA is on.</strong> Save these recovery codes somewhere safe. Each works once if you lose your
          authenticator. They will not be shown again.
        </p>
        <pre
          style={{
            padding: '12px',
            userSelect: 'all',
            lineHeight: 1.6,
            background: 'rgba(var(--rgb-black), 0.3)',
            borderRadius: 'var(--radius-sm)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          {codesText}
        </pre>
        <div style={{ display: 'flex', gap: '8px', marginTop: '12px' }}>
          <button type="button" className="btn btn-secondary" onClick={() => copy(codesText, 'codes')}>
            {copied === 'codes' ? <Check size={14} /> : <Copy size={14} />}
            <span>{copied === 'codes' ? 'Copied' : 'Copy codes'}</span>
          </button>
          <button type="button" className="btn btn-primary" onClick={() => onDone && onDone(result)}>
            I saved my recovery codes
          </button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={confirm} data-testid="mfa-enrollment">
      <p style={{ fontSize: 'var(--text-sm)', marginBottom: '10px' }}>
        Add ZELQORA to an authenticator app (Google Authenticator, 1Password, Authy…) with this setup key, or
        paste the setup link into an app that accepts it. Then enter the 6-digit code it shows.
      </p>
      {setup ? (
        <>
          <label className="form-label">Setup key</label>
          <div className="zq-code-row" style={{ marginBottom: '8px' }}>
            <code style={{ wordBreak: 'break-all' }}>{setup.secret}</code>
            <button type="button" className="btn btn-secondary" onClick={() => copy(setup.secret, 'secret')}>
              {copied === 'secret' ? <Check size={14} /> : <Copy size={14} />}
            </button>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ fontSize: 'var(--text-2xs)', marginBottom: '12px' }}
            onClick={() => copy(setup.otpauth_uri, 'uri')}
          >
            {copied === 'uri' ? 'Setup link copied' : 'Copy otpauth:// setup link'}
          </button>
        </>
      ) : (
        !error && <p className="zq-text-muted">Preparing setup…</p>
      )}
      <div className="form-group">
        <label className="form-label" htmlFor="mfa-enroll-code">Verification code</label>
        <input
          id="mfa-enroll-code"
          className="form-input"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9 ]{6,7}"
          maxLength={7}
          placeholder="123456"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          required
        />
      </div>
      {error && (
        <p role="alert" style={{ color: 'var(--status-critical)', fontSize: 'var(--text-sm)' }}>
          {error}
        </p>
      )}
      <div style={{ display: 'flex', gap: '8px' }}>
        {onCancel && (
          <button type="button" className="btn btn-secondary" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button type="submit" className="btn btn-primary" disabled={busy || !setup}>
          <ShieldCheck size={16} />
          <span>{busy ? 'Verifying…' : 'Turn on MFA'}</span>
        </button>
      </div>
    </form>
  );
}
