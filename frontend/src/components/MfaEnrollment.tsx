import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ShieldCheck } from 'lucide-react';
import { apiFetch } from '../api/client';
import { CopyButton } from './CopyValue';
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
        <p className="zq-auth-text">
          <strong>Two-factor authentication is on.</strong> Save these recovery codes somewhere safe. Each works once if you lose your
          authenticator. They will not be shown again.
        </p>
        <pre className="zq-codes">{codesText}</pre>
        <div className="zq-row-wrap">
          <CopyButton label="the recovery codes" value={codesText} text="Copy codes" className="" />
          <button type="button" className="btn btn-primary" onClick={() => onDone && onDone(result)}>
            I saved my recovery codes
          </button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={confirm} data-testid="mfa-enrollment">
      <p className="zq-auth-text">
        Add ZELQORA to an authenticator app (Google Authenticator, 1Password, Authy…) with this setup key, or
        paste the setup link into an app that accepts it. Then enter the 6-digit code it shows.
      </p>
      {setup ? (
        <>
          <div className="form-group">
            <p className="form-label">Setup key</p>
            <div className="zq-code-row">
              <code>{setup.secret}</code>
              <CopyButton label="the setup key" value={setup.secret} className="zq-btn-sm" />
            </div>
          </div>
          <div className="form-group">
            <CopyButton label="it into your authenticator app" value={setup.otpauth_uri} text="Copy the setup link" className="zq-btn-sm" />
          </div>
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
        <p role="alert" className="form-group zq-form-error">
          {error}
        </p>
      )}
      <div className="zq-row-wrap">
        {onCancel && (
          <button type="button" className="btn btn-secondary" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button type="submit" className="btn btn-primary" disabled={busy || !setup}>
          <ShieldCheck size={16} />
          <span>{busy ? 'Verifying…' : 'Turn it on'}</span>
        </button>
      </div>
    </form>
  );
}
