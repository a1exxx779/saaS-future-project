import React, { useState, useEffect } from 'react';
import type { ComponentType, FormEvent, SyntheticEvent } from 'react';
import { ShieldCheck, Mail } from 'lucide-react';
import Modal from './Modal';
import type { ModalProps } from './Modal';
import { apiFetch } from '../api/client';
import { rememberPage } from '../api/returnTo';
import { newSamlChallenge } from '../api/samlSignIn';
import { storeSession } from '../api/storedSession';
import { messageOf } from '../utils/incidents';
import MfaEnrollment, { formatApiError } from './MfaEnrollment';
import type { EmailLink } from '../hooks/useEmailLink';
import type { ApiErrorDetail, SignInAnswer, SsoProviderInfo, TokenResponse, UserResponse } from '../types/api';

type ResetStep = 'ask' | 'sent' | 'choose' | null;

/** What the server answers: `T`, or a `detail` that says why not. */
type Answer<T> = Partial<T> & { detail?: ApiErrorDetail };

export interface AuthModalProps {
  onClose?: () => void;
  onAuthSuccess: (user: UserResponse, token: string) => void;
  onRefused?: () => void;
  /** The link from an email the app was opened with: it starts at its step. */
  emailLink?: EmailLink | null;
  /** What a step is shown in: a dialog, or the panel on the doors of the sign-in screen (Entrance). */
  frame?: ComponentType<Pick<ModalProps, 'title' | 'children' | 'onClose' | 'maxWidth'>>;
}

/** Sign-in and sign-up, step by step. */
export default function AuthModal({ onClose = () => {}, onAuthSuccess, onRefused, emailLink = null, frame: Frame = Modal }: AuthModalProps) {
  const invite = emailLink?.kind === 'invite' ? emailLink : null;
  const [isLogin, setIsLogin] = useState(!invite);
  const [email, setEmail] = useState(invite?.email || '');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [inviteToken, setInviteToken] = useState(invite?.token || '');
  // Signing up with a password: 'check-email' after the form, 'confirm' after the link in the email.
  const [signUpStep, setSignUpStep] = useState<'check-email' | 'confirm' | null>(emailLink?.kind === 'confirm' ? 'confirm' : null);
  const [resent, setResent] = useState(false);
  // A forgotten password: 'ask' for the link, 'sent', then 'choose' a new one after the link in the email.
  const [resetStep, setResetStep] = useState<ResetStep>(emailLink?.kind === 'reset' ? 'choose' : null);
  const [passwordChanged, setPasswordChanged] = useState(false);
  const [ssoOrgId, setSsoOrgId] = useState(() => localStorage.getItem('zelqora_oidc_org') || 'org-default');
  const [showSsoForm, setShowSsoForm] = useState(false);
  const [ssoProviderInfo, setSsoProviderInfo] = useState<SsoProviderInfo | null>(null);
  const [samlProviderInfo, setSamlProviderInfo] = useState<SsoProviderInfo | null>(null);
  const [errorMsg, setErrorMsg] = useState('');
  const [submitting, setSubmitting] = useState(false);
  // MFA step after a correct password.
  const [mfaStep, setMfaStep] = useState<{ kind: 'challenge' | 'enroll'; token: string } | null>(null);
  const [mfaCode, setMfaCode] = useState('');
  // The demo admin uses fixed, public credentials: only offer it when the backend runs in development.
  const [demoLoginEnabled, setDemoLoginEnabled] = useState(false);
  // Signing up needs an invite (SIGNUP_INVITE_ONLY). The server enforces it; the form only says so.
  const [inviteOnly, setInviteOnly] = useState(false);

  useEffect(() => {
    let cancelled = false;
    apiFetch('/api/v1/auth/options')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancelled) return;
        setDemoLoginEnabled(data?.demo_login === true);
        setInviteOnly(data?.invite_only === true);
      })
      .catch(() => {
        if (!cancelled) setDemoLoginEnabled(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Every attempt clears the message first, so the same refusal twice counts twice.
  useEffect(() => {
    if (errorMsg) onRefused?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [errorMsg]);

  const completeSession = (data: TokenResponse) => {
    storeSession(data.access_token, data.user);
    onAuthSuccess(data.user, data.access_token);
    onClose();
  };

  // Login/register either return a session or ask for an MFA step or a confirmed address first.
  const handleAuthResponse = (data: SignInAnswer) => {
    if (data.email_confirmation_required) {
      setSignUpStep('check-email');
      return;
    }
    if (data.mfa_required && data.mfa_token) {
      setMfaCode('');
      setMfaStep({ kind: 'challenge', token: data.mfa_token });
      return;
    }
    if (data.mfa_enrollment_required && data.mfa_token) {
      setMfaStep({ kind: 'enroll', token: data.mfa_token });
      return;
    }
    completeSession(data as TokenResponse); // no step is left, so it is a session
  };

  const handleMfaVerify = async (e: FormEvent) => {
    e.preventDefault();
    if (!mfaStep) return;
    setErrorMsg('');
    setSubmitting(true);
    try {
      const res = await apiFetch('/api/v1/auth/mfa/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mfa_token: mfaStep.token, code: mfaCode.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 401) setMfaStep(null);
        throw new Error(formatApiError(data.detail) || 'Invalid verification code.');
      }
      completeSession(data);
    } catch (err) {
      setErrorMsg(messageOf(err));
    } finally {
      setSubmitting(false);
    }
  };

  useEffect(() => {
    if (!showSsoForm) return undefined;
    const targetOrg = (ssoOrgId || 'org-default').trim() || 'org-default';
    let cancelled = false;
    const timer = setTimeout(() => {
      apiFetch(`/api/v1/auth/oidc/providers?org_id=${encodeURIComponent(targetOrg)}`)
        .then((res) => (res.ok ? res.json() : null))
        .then((info) => {
          if (!cancelled && info) setSsoProviderInfo(info);
        })
        .catch(() => {
          if (!cancelled) setSsoProviderInfo(null);
        });
      apiFetch(`/api/v1/auth/saml/providers?org_id=${encodeURIComponent(targetOrg)}`)
        .then((res) => (res.ok ? res.json() : null))
        .then((info) => {
          if (!cancelled) setSamlProviderInfo(info);
        })
        .catch(() => {
          if (!cancelled) setSamlProviderInfo(null);
        });
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [showSsoForm, ssoOrgId]);

  const handleOidcLogin = async () => {
    const targetOrg = (ssoOrgId || 'org-default').trim() || 'org-default';
    setErrorMsg('');
    setSubmitting(true);
    try {
      localStorage.setItem('zelqora_oidc_org', targetOrg);
      const redirectUri = `${window.location.origin}/auth/oidc/callback`;
      const res = await apiFetch('/api/v1/auth/oidc/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ org_id: targetOrg, redirect_uri: redirectUri }),
      });
      const data: Answer<{ authorization_url: string }> = await res.json().catch(() => ({}));
      if (!res.ok || !data.authorization_url) {
        throw new Error(formatApiError(data.detail) || `OIDC SSO is not enabled for organization '${targetOrg}'.`);
      }
      rememberPage();
      window.location.assign(data.authorization_url);
    } catch (err) {
      setErrorMsg(messageOf(err));
      setSubmitting(false);
    }
  };

  const handleSamlLogin = async () => {
    const targetOrg = (ssoOrgId || 'org-default').trim() || 'org-default';
    setErrorMsg('');
    setSubmitting(true);
    try {
      localStorage.setItem('zelqora_oidc_org', targetOrg);
      const challenge = await newSamlChallenge();
      const res = await apiFetch('/api/v1/auth/saml/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ org_id: targetOrg, return_origin: window.location.origin, challenge }),
      });
      const data: Answer<{ redirect_url: string }> = await res.json().catch(() => ({}));
      if (!res.ok || !data.redirect_url) {
        throw new Error(formatApiError(data.detail) || `SAML sign-in is not enabled for organization '${targetOrg}'.`);
      }
      rememberPage();
      window.location.assign(data.redirect_url);
    } catch (err) {
      setErrorMsg(messageOf(err));
      setSubmitting(false);
    }
  };

  // With SAML on and OIDC known to be off, a Continue button for OIDC could only fail.
  const showOidcButton = !(samlProviderInfo?.enabled && ssoProviderInfo && !ssoProviderInfo.enabled);
  const ssoReady = [
    ssoProviderInfo?.enabled ? `${ssoProviderInfo.provider_name || 'OIDC SSO'} (OIDC)` : null,
    samlProviderInfo?.enabled ? `${samlProviderInfo.provider_name || 'SAML SSO'} (SAML)` : null,
  ].filter(Boolean);

  const leaveSignUpStep = (toLogin: boolean) => {
    setSignUpStep(null);
    setIsLogin(toLogin);
    setErrorMsg('');
    setResent(false);
  };

  const goToResetStep = (step: ResetStep) => {
    setResetStep(step);
    setPassword('');
    setErrorMsg('');
    setPasswordChanged(false);
  };

  // Both steps of a forgotten password: the answer, or null when the server refused.
  const postReset = async (path: string, body: Record<string, unknown>): Promise<Answer<{ email: string }> | null> => {
    setErrorMsg('');
    setSubmitting(true);
    try {
      const res = await apiFetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(formatApiError(data.detail) || 'That did not work. Try again.');
      return data;
    } catch (err) {
      setErrorMsg(messageOf(err));
      return null;
    } finally {
      setSubmitting(false);
    }
  };

  const handleAskForReset = async (e: FormEvent) => {
    e.preventDefault();
    if (await postReset('/api/v1/auth/password/forgot', { email })) goToResetStep('sent');
  };

  const handleChoosePassword = async (e: FormEvent) => {
    e.preventDefault();
    const data = await postReset('/api/v1/auth/password/reset', { token: emailLink?.token, password });
    if (!data) return;
    goToResetStep(null);
    setIsLogin(true);
    setEmail(data.email || '');
    setPasswordChanged(true);
  };

  const handleConfirmEmail = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    setSubmitting(true);
    try {
      const res = await apiFetch('/api/v1/auth/register/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: emailLink?.token, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(formatApiError(data.detail) || 'The address could not be confirmed.');
      }
      leaveSignUpStep(true); // the link is used up: an MFA step that ends goes back to signing in
      handleAuthResponse(data);
    } catch (err) {
      setErrorMsg(messageOf(err));
    } finally {
      setSubmitting(false);
    }
  };

  // Signing up again with the same details sends another email.
  const handleResend = async (e: SyntheticEvent) => {
    setResent(false);
    setResent(await handleSubmit(e));
  };

  const handleSubmit = async (e: SyntheticEvent): Promise<boolean> => {
    e.preventDefault();
    setErrorMsg('');
    setSubmitting(true);

    const endpoint = isLogin ? '/api/v1/auth/login' : '/api/v1/auth/register';
    const payload = isLogin 
      ? { email, password } 
      : { email, password, full_name: fullName, invite_token: inviteToken.trim() || undefined };

    try {
      const res = await apiFetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(formatApiError(data.detail) || "Authentication failed.");
      }
      handleAuthResponse(data);
      return true;
    } catch (err) {
      setErrorMsg(messageOf(err));
      return false;
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoLogin = async () => {
    setEmail('admin@zelqora.io');
    setPassword('zelqora2026!');
    setErrorMsg('');
    setSubmitting(true);
    try {
      let res = await apiFetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: 'admin@zelqora.io', password: 'zelqora2026!' })
      });
      if (res.status === 401) {
        res = await apiFetch('/api/v1/auth/register', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: 'admin@zelqora.io', password: 'zelqora2026!', full_name: 'Fleet Administrator' })
        });
      }
      const data = await res.json();
      if (!res.ok) throw new Error(formatApiError(data.detail) || "Demo login failed");
      handleAuthResponse(data);
    } catch (err) {
      setErrorMsg(messageOf(err));
    } finally {
      setSubmitting(false);
    }
  };

  if (mfaStep) {
    return (
      <Frame
        onClose={onClose}
        title={mfaStep.kind === 'challenge' ? 'Two-factor verification' : 'Set up two-factor authentication'}
        maxWidth="440px"
      >
        {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}
        {mfaStep.kind === 'challenge' ? (
          <form onSubmit={handleMfaVerify} data-testid="mfa-challenge">
            <p className="zq-auth-text">
              Enter the 6-digit code from your authenticator app, or one of your recovery codes.
            </p>
            <div className="form-group">
              <label className="form-label" htmlFor="mfa-login-code">Verification code</label>
              <input
                id="mfa-login-code"
                className="form-input"
                autoComplete="one-time-code"
                autoFocus
                maxLength={16}
                placeholder="123456 or xxxxx-xxxxx"
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                required
              />
            </div>
            <div className="zq-sso-actions">
              <button type="button" className="btn btn-secondary" onClick={() => { setMfaStep(null); setErrorMsg(''); }}>
                Back
              </button>
              <button type="submit" className="btn btn-primary" disabled={submitting}>
                <ShieldCheck size={16} aria-hidden="true" /> {submitting ? 'Verifying...' : 'Verify'}
              </button>
            </div>
          </form>
        ) : (
          <>
            <p className="zq-auth-text">
              Your organization requires two-factor authentication. Set it up to finish signing in.
            </p>
            <MfaEnrollment
              authToken={mfaStep.token}
              onCancel={() => { setMfaStep(null); setErrorMsg(''); }}
              onDone={(result) => {
                if (result?.session) completeSession(result.session);
                else setMfaStep(null);
              }}
            />
          </>
        )}
      </Frame>
    );
  }

  if (signUpStep === 'check-email') {
    return (
      <Frame onClose={onClose} title="Check your email" maxWidth="440px">
        {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}
        <p className="zq-auth-text">
          We sent an email to <strong>{email}</strong>. Open the link in it to finish creating your account. It works
          once, for 24 hours.
        </p>
        <p className="zq-auth-text">Nothing there? Check your spam folder, or send it again.</p>
        <p className="zq-auth-text" role="status">{resent ? 'Sent again.' : ''}</p>
        <div className="zq-sso-actions">
          <button type="button" className="btn btn-secondary" onClick={() => leaveSignUpStep(false)} disabled={submitting}>
            Change address
          </button>
          <button type="button" className="btn btn-primary" onClick={handleResend} disabled={submitting}>
            <Mail size={16} aria-hidden="true" /> {submitting ? 'Sending...' : 'Send again'}
          </button>
        </div>
      </Frame>
    );
  }

  if (signUpStep === 'confirm') {
    return (
      <Frame onClose={onClose} title="Confirm your email" maxWidth="440px">
        {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}
        <form onSubmit={handleConfirmEmail}>
          <p className="zq-auth-text">
            Enter the password you chose when you signed up. This creates your account and signs you in. If you
            don&apos;t remember it, sign up again with the same address.
          </p>
          <div className="form-group">
            <label className="form-label" htmlFor="confirm-email-password">Password</label>
            <input
              id="confirm-email-password"
              type="password"
              className="form-input"
              autoComplete="current-password"
              autoFocus
              maxLength={200}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>
          <div className="zq-sso-actions">
            <button type="button" className="btn btn-secondary" onClick={() => leaveSignUpStep(true)} disabled={submitting}>
              Back to sign in
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              <ShieldCheck size={16} aria-hidden="true" /> {submitting ? 'Confirming...' : 'Confirm and sign in'}
            </button>
          </div>
        </form>
      </Frame>
    );
  }

  if (resetStep === 'ask') {
    return (
      <Frame onClose={onClose} title="Reset your password" maxWidth="440px">
        {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}
        <form onSubmit={handleAskForReset}>
          <p className="zq-auth-text">Enter your account&apos;s email address. We&apos;ll send you a link to choose a new password.</p>
          <div className="form-group">
            <label className="form-label" htmlFor="reset-email">Email address</label>
            <input
              id="reset-email"
              type="email"
              className="form-input"
              autoComplete="username"
              autoFocus
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          <div className="zq-sso-actions">
            <button type="button" className="btn btn-secondary" onClick={() => goToResetStep(null)} disabled={submitting}>
              Back to sign in
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              <Mail size={16} aria-hidden="true" /> {submitting ? 'Sending...' : 'Send link'}
            </button>
          </div>
        </form>
      </Frame>
    );
  }

  if (resetStep === 'sent') {
    return (
      <Frame onClose={onClose} title="Check your email" maxWidth="440px">
        <p className="zq-auth-text">
          If <strong>{email}</strong> has an account, an email is on its way. Its link works once, for an hour.
        </p>
        <p className="zq-auth-text">Nothing there after a few minutes? Check your spam folder and the address.</p>
        <div className="zq-sso-actions">
          <button type="button" className="btn btn-secondary" onClick={() => goToResetStep('ask')}>
            Try again
          </button>
          <button type="button" className="btn btn-primary" onClick={() => goToResetStep(null)}>
            Back to sign in
          </button>
        </div>
      </Frame>
    );
  }

  if (resetStep === 'choose') {
    return (
      <Frame onClose={onClose} title="Choose a new password" maxWidth="440px">
        {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}
        <form onSubmit={handleChoosePassword}>
          <div className="form-group">
            <label className="form-label" htmlFor="reset-password">New password</label>
            <input
              id="reset-password"
              type="password"
              className="form-input"
              autoComplete="new-password"
              autoFocus
              minLength={12}
              maxLength={72}
              aria-describedby="reset-password-rules"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            <p id="reset-password-rules" className="zq-auth-text">
              At least 12 characters. Changing it signs you out on every device.
            </p>
          </div>
          <div className="zq-sso-actions">
            <button type="button" className="btn btn-secondary" onClick={() => goToResetStep(null)} disabled={submitting}>
              Back to sign in
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              <ShieldCheck size={16} aria-hidden="true" /> {submitting ? 'Saving...' : 'Change password'}
            </button>
          </div>
        </form>
      </Frame>
    );
  }

  return (
    <Frame
      onClose={onClose}
      title={isLogin ? 'Sign in to ZELQORA' : 'Create your ZELQORA account'}
      maxWidth="440px"
    >
      {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}

      {passwordChanged && isLogin && (
        <p className="zq-auth-text" role="status">Your password was changed. Sign in with the new one.</p>
      )}

      {invite && !isLogin && (
        <p className="zq-auth-text">
          {invite.newOrg
            ? 'You were invited to start your own organization on ZELQORA. Choose your name and password: you will be its admin.'
            : 'You were invited to an organization. Choose your name and password to join it.'}
        </p>
      )}

      {inviteOnly && !invite && !isLogin && (
        <p className="zq-auth-text">
          Accounts here are by invitation only. Open the link in your invite email, or enter the token an admin gave you.
        </p>
      )}

      <form onSubmit={handleSubmit}>
        {!isLogin && (
          <>
            <div className="form-group">
              <label className="form-label" htmlFor="auth-name">Full name</label>
              <input
                id="auth-name"
                type="text"
                className="form-input"
                placeholder="e.g. Alex Morgan"
                autoComplete="name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                required
              />
            </div>
            {!invite && (
              <div className="form-group">
                <label className="form-label" htmlFor="invite-token">
                  Organization invite token{' '}
                  {!inviteOnly && <span className="zq-auth-optional">(optional)</span>}
                </label>
                <input
                  id="invite-token"
                  type="text"
                  className="form-input"
                  placeholder={inviteOnly ? 'zq_inv_...' : 'zq_inv_... (leave blank for new org)'}
                  value={inviteToken}
                  onChange={(e) => setInviteToken(e.target.value)}
                  required={inviteOnly}
                />
              </div>
            )}
          </>
        )}

        <div className="form-group">
          <label className="form-label" htmlFor="auth-email">Email address</label>
          <input
            id="auth-email"
            type="email"
            className="form-input"
            placeholder="devops@company.com"
            autoComplete={isLogin ? 'username' : 'email'}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="auth-password">Password</label>
          <input
            id="auth-password"
            type="password"
            className="form-input"
            placeholder="••••••••••••"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            minLength={isLogin ? undefined : 12}
            maxLength={isLogin ? undefined : 72}
            autoComplete={isLogin ? 'current-password' : 'new-password'}
            aria-describedby={isLogin ? undefined : 'auth-password-rules'}
            required
          />
          {!isLogin && (
            <p id="auth-password-rules" className="form-hint">
              At least 12 characters. Common or repetitive passwords are rejected.
            </p>
          )}
          {isLogin && (
            <button type="button" className="zq-auth-link" onClick={() => goToResetStep('ask')} disabled={submitting}>
              Forgot password?
            </button>
          )}
        </div>

        <button type="submit" className="btn btn-primary zq-auth-wide" disabled={submitting}>
          <ShieldCheck size={18} aria-hidden="true" />
          <span>{submitting ? 'One moment...' : (isLogin ? 'Sign in' : 'Create account')}</span>
        </button>
      </form>

      <div className="zq-auth-more">
        <button
          type="button"
          className="zq-auth-link"
          aria-expanded={showSsoForm}
          onClick={() => { setShowSsoForm((prev) => !prev); setErrorMsg(''); }}
          disabled={submitting}
        >
          Sign in with SSO
        </button>
        <button
          type="button"
          className="zq-auth-link"
          onClick={() => { setIsLogin(!isLogin); setErrorMsg(''); }}
          disabled={submitting}
        >
          {isLogin ? 'Register' : 'I have an account'}
        </button>
        {demoLoginEnabled && (
          <button
            type="button"
            className="zq-auth-link"
            onClick={handleDemoLogin}
            disabled={submitting}
            data-testid="demo-login-button"
          >
            Sign in as the demo admin
          </button>
        )}
      </div>

      {showSsoForm && (
        <div className="zq-auth-sso">
          <label className="form-label" htmlFor="sso-org">Organization ID</label>
          <div className="zq-auth-sso-row">
            <input
              id="sso-org"
              type="text"
              className="form-input"
              placeholder="org-default"
              value={ssoOrgId}
              onChange={(e) => setSsoOrgId(e.target.value)}
            />
            {showOidcButton && (
              <button type="button" className="btn btn-primary" onClick={handleOidcLogin} disabled={submitting}>
                {samlProviderInfo?.enabled ? 'Continue with OIDC' : 'Continue'}
              </button>
            )}
          </div>
          {samlProviderInfo?.enabled && (
            <div className="zq-sso-actions">
              <button type="button" className="btn btn-primary" onClick={handleSamlLogin} disabled={submitting}>
                Continue with {samlProviderInfo.provider_name || 'SAML SSO'} (SAML)
              </button>
            </div>
          )}
          {(ssoProviderInfo || samlProviderInfo) && (
            <p className="form-hint" role="status">
              {ssoReady.length
                ? `SSO Ready: ${ssoReady.join(', ')}`
                : `SSO is not enabled yet for '${(ssoProviderInfo || samlProviderInfo)?.org_id}'`}
            </p>
          )}
        </div>
      )}
    </Frame>
  );
}
