import { useState } from 'react';
import type { FormEvent } from 'react';
import { KeyRound } from 'lucide-react';
import { apiClient, ApiError } from '../api/client';
import { formatApiError } from './MfaEnrollment';

export interface PasswordCardProps {
  onSessionRenewed?: (token: string) => void;
  triggerToast?: (msg: string, type?: 'info' | 'success' | 'warning' | 'error') => void;
}

const EMPTY = { current: '', next: '', again: '' };

/** Changes the signed-in user's password. This device stays signed in, with the new session the server answers with. */
export default function PasswordCard({ onSessionRenewed, triggerToast }: PasswordCardProps) {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState(EMPTY);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const close = () => {
    setOpen(false);
    setValues(EMPTY);
    setError('');
  };

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (values.next !== values.again) {
      setError("The two new passwords aren't the same.");
      return;
    }
    setBusy(true);
    setError('');
    try {
      const session = await apiClient.auth.changePassword(values.current, values.next);
      onSessionRenewed?.(session.access_token);
      close();
      triggerToast?.('Your password was changed. Every other device was signed out.', 'success');
    } catch (err) {
      const detail = err instanceof ApiError ? (err.data as { detail?: Parameters<typeof formatApiError>[0] } | null)?.detail : null;
      setError(formatApiError(detail) || (err instanceof Error ? err.message : String(err)));
    } finally {
      setBusy(false);
    }
  };

  const field = (name: keyof typeof EMPTY, label: string, autoComplete: string, minLength?: number) => (
    <div className="form-group">
      <label className="form-label" htmlFor={`password-${name}`}>{label}</label>
      <input
        id={`password-${name}`}
        type="password"
        className="form-input"
        autoComplete={autoComplete}
        minLength={minLength}
        maxLength={200}
        value={values[name]}
        onChange={(e) => setValues({ ...values, [name]: e.target.value })}
        required
      />
    </div>
  );

  return (
    <section className="zq-saml" aria-labelledby="password-title">
      <div className="zq-row">
        <KeyRound size={18} color="var(--color-cyan-500)" aria-hidden="true" />
        <h3 id="password-title">Password</h3>
      </div>
      <p className="zq-saml-intro">At least 12 characters. Changing it signs you out on every other device.</p>
      {open ? (
        <form onSubmit={submit}>
          <div className="zq-saml-form">
            {field('current', 'Current password', 'current-password')}
            {field('next', 'New password', 'new-password', 12)}
            {field('again', 'New password again', 'new-password', 12)}
          </div>
          {error && <div className="zq-auth-error" role="alert">{error}</div>}
          <div className="zq-row">
            <button type="button" className="btn btn-secondary" onClick={close} disabled={busy}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Changing…' : 'Change password'}</button>
          </div>
        </form>
      ) : (
        <button type="button" className="btn btn-secondary" onClick={() => setOpen(true)}>Change password</button>
      )}
    </section>
  );
}
