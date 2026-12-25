import React, { useState, useEffect } from 'react';
import { ShieldCheck, KeyRound, Mail } from 'lucide-react';
import Modal from './Modal';
import { apiFetch } from '../api/client';
import { newSamlChallenge } from '../api/samlSignIn';
import MfaEnrollment, { formatApiError } from './MfaEnrollment';

/**
 * Sign-in and sign-up. `emailLink` is the link from an email the app was opened with: the dialog starts at its step.
 *
 * @param {{
 *   onClose: () => void,
 *   onAuthSuccess: (user: any, token: string) => void,
 *   emailLink?: import('../hooks/useEmailLink').EmailLink | null,
 * }} props
 */
export default function AuthModal({ onClose, onAuthSuccess, emailLink = null }) {
  const invited = emailLink?.kind === 'invite';
  const [isLogin, setIsLogin] = useState(!invited);
  const [email, setEmail] = useState(invited ? emailLink.email : '');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [inviteToken, setInviteToken] = useState(invited ? emailLink.token : '');
  // Signing up with a password: 'check-email' after the form, 'confirm' after the link in the email.
  const [signUpStep, setSignUpStep] = useState(emailLink?.kind === 'confirm' ? 'confirm' : null);
  const [resent, setResent] = useState(false);
  // A forgotten password: 'ask' for the link, 'sent', then 'choose' a new one after the link in the email.
  const [resetStep, setResetStep] = useState(emailLink?.kind === 'reset' ? 'choose' : null);
  const [passwordChanged, setPasswordChanged] = useState(false);
  const [ssoOrgId, setSsoOrgId] = useState(() => localStorage.getItem('zelqora_oidc_org') || 'org-default');
  const [showSsoForm, setShowSsoForm] = useState(false);
  const [ssoProviderInfo, setSsoProviderInfo] = useState(null);
  const [samlProviderInfo, setSamlProviderInfo] = useState(null);
  const [errorMsg, setErrorMsg] = useState('');
  const [submitting, setSubmitting] = useState(false);
  // MFA step after a correct password: { kind: 'challenge' | 'enroll', token }
  const [mfaStep, setMfaStep] = useState(null);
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

  const completeSession = (data) => {
    localStorage.setItem('zelqora_token', data.access_token);
    if (data.refresh_token) localStorage.setItem('zelqora_refresh_token', data.refresh_token);
    localStorage.setItem('zelqora_user', JSON.stringify(data.user));
    onAuthSuccess(data.user, data.access_token);
    onClose();
  };

  // Login/register either return a session or ask for an MFA step or a confirmed address first.
  const handleAuthResponse = (data) => {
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
    completeSession(data);
  };

  const handleMfaVerify = async (e) => {
    e.preventDefault();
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
      setErrorMsg(err.message);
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
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.authorization_url) {
        throw new Error(data.detail || `OIDC SSO is not enabled for organization '${targetOrg}'.`);
      }
      window.location.assign(data.authorization_url);
    } catch (err) {
      setErrorMsg(err.message);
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
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.redirect_url) {
        throw new Error(formatApiError(data.detail) || `SAML sign-in is not enabled for organization '${targetOrg}'.`);
      }
      window.location.assign(data.redirect_url);
    } catch (err) {
      setErrorMsg(err.message);
      setSubmitting(false);
    }
  };

  // With SAML on and OIDC known to be off, a Continue button for OIDC could only fail.
  const showOidcButton = !(samlProviderInfo?.enabled && ssoProviderInfo && !ssoProviderInfo.enabled);
  const ssoReady = [
    ssoProviderInfo?.enabled ? `${ssoProviderInfo.provider_name || 'OIDC SSO'} (OIDC)` : null,
    samlProviderInfo?.enabled ? `${samlProviderInfo.provider_name || 'SAML SSO'} (SAML)` : null,
  ].filter(Boolean);

  const leaveSignUpStep = (toLogin) => {
    setSignUpStep(null);
    setIsLogin(toLogin);
    setErrorMsg('');
    setResent(false);
  };

  const goToResetStep = (step) => {
    setResetStep(step);
    setPassword('');
    setErrorMsg('');
    setPasswordChanged(false);
  };

  // Both steps of a forgotten password: true when the server accepted the request.
  const postReset = async (path, body) => {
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
      setErrorMsg(err.message);
      return null;
    } finally {
      setSubmitting(false);
    }
  };

  const handleAskForReset = async (e) => {
    e.preventDefault();
    if (await postReset('/api/v1/auth/password/forgot', { email })) goToResetStep('sent');
  };

  const handleChoosePassword = async (e) => {
    e.preventDefault();
    const data = await postReset('/api/v1/auth/password/reset', { token: emailLink.token, password });
    if (!data) return;
    goToResetStep(null);
    setIsLogin(true);
    setEmail(data.email || '');
    setPasswordChanged(true);
  };

  const handleConfirmEmail = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setSubmitting(true);
    try {
      const res = await apiFetch('/api/v1/auth/register/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: emailLink.token, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(formatApiError(data.detail) || 'The address could not be confirmed.');
      }
      leaveSignUpStep(true); // the link is used up: an MFA step that ends goes back to signing in
      handleAuthResponse(data);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  // Signing up again with the same details sends another email.
  const handleResend = async (e) => {
    setResent(false);
    setResent(await handleSubmit(e));
  };

  const handleSubmit = async (e) => {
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
      setErrorMsg(err.message);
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
      setErrorMsg(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  if (mfaStep) {
    return (
      <Modal
        onClose={onClose}
        title={mfaStep.kind === 'challenge' ? 'Two-Factor Verification' : 'Set Up Two-Factor Authentication'}
        maxWidth="440px"
      >
        {errorMsg && (
          <div role="alert" style={{ background: 'rgba(var(--rgb-red-500), 0.15)', border: '1px solid rgba(var(--rgb-red-500), 0.3)', color: 'var(--color-red-300)', padding: '10px 14px', borderRadius: 'var(--radius-sm)', marginBottom: '18px', fontSize: 'var(--text-sm)' }}>
            {errorMsg}
          </div>
        )}
        {mfaStep.kind === 'challenge' ? (
          <form onSubmit={handleMfaVerify} data-testid="mfa-challenge">
            <p style={{ fontSize: 'var(--text-sm)', marginBottom: '12px' }}>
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
            <div style={{ display: 'flex', gap: '8px' }}>
              <button type="button" className="btn btn-secondary" onClick={() => { setMfaStep(null); setErrorMsg(''); }}>
                Back
              </button>
              <button type="submit" className="btn btn-primary" style={{ flex: 1, justifyContent: 'center' }} disabled={submitting}>
                <ShieldCheck size={18} />
                <span>{submitting ? 'Verifying...' : 'Verify'}</span>
              </button>
            </div>
          </form>
        ) : (
          <>
            <p style={{ fontSize: 'var(--text-sm)', marginBottom: '12px', color: 'var(--text-muted)' }}>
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
      </Modal>
    );
  }

  if (signUpStep === 'check-email') {
    return (
      <Modal onClose={onClose} title="Check Your Email" maxWidth="440px">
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
      </Modal>
    );
  }

  if (signUpStep === 'confirm') {
    return (
      <Modal onClose={onClose} title="Confirm Your Email" maxWidth="440px">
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
      </Modal>
    );
  }

  if (resetStep === 'ask') {
    return (
      <Modal onClose={onClose} title="Reset Your Password" maxWidth="440px">
        {errorMsg && <div role="alert" className="zq-auth-error">{errorMsg}</div>}
        <form onSubmit={handleAskForReset}>
          <p className="zq-auth-text">Enter your account&apos;s email address. We&apos;ll send you a link to choose a new password.</p>
          <div className="form-group">
            <label className="form-label" htmlFor="reset-email">Email Address</label>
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
      </Modal>
    );
  }

  if (resetStep === 'sent') {
    return (
      <Modal onClose={onClose} title="Check Your Email" maxWidth="440px">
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
      </Modal>
    );
  }

  if (resetStep === 'choose') {
    return (
      <Modal onClose={onClose} title="Choose a New Password" maxWidth="440px">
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
      </Modal>
    );
  }

  return (
    <Modal
      onClose={onClose}
      title={isLogin ? 'Sign In to ZELQORA' : 'Create ZELQORA Account'}
      maxWidth="440px"
    >

        <div style={{ display: 'flex', gap: '8px', marginBottom: '20px', background: 'rgba(var(--rgb-black), 0.3)', padding: '4px', borderRadius: 'var(--radius-sm)' }}>
          <button 
            type="button"
            className={`btn ${isLogin ? 'btn-primary' : 'btn-secondary'}`} 
            style={{ flex: 1, justifyContent: 'center', padding: '8px' }}
            onClick={() => { setIsLogin(true); setErrorMsg(''); }}
          >
            Sign In
          </button>
          <button 
            type="button"
            className={`btn ${!isLogin ? 'btn-primary' : 'btn-secondary'}`} 
            style={{ flex: 1, justifyContent: 'center', padding: '8px' }}
            onClick={() => { setIsLogin(false); setErrorMsg(''); }}
          >
            Register
          </button>
        </div>

        <div style={{ marginBottom: '16px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {demoLoginEnabled && (
            <button
              type="button"
              className="btn btn-secondary"
              style={{ width: '100%', justifyContent: 'center', fontSize: 'var(--text-sm)', borderColor: 'rgba(var(--rgb-cyan-500), 0.4)', color: 'var(--color-cyan-400)' }}
              onClick={handleDemoLogin}
              disabled={submitting}
              data-testid="demo-login-button"
            >
              Quick Demo Admin Sign In (1-Click)
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            style={{ width: '100%', justifyContent: 'center', fontSize: 'var(--text-sm)', borderColor: 'rgba(var(--rgb-violet-500), 0.45)', color: 'var(--color-violet-300)' }}
            onClick={() => { setShowSsoForm((prev) => !prev); setErrorMsg(''); }}
            disabled={submitting}
          >
            <KeyRound size={15} /> Sign In with Enterprise SSO
          </button>
          {showSsoForm && (
            <div style={{ background: 'rgba(var(--rgb-violet-500), 0.08)', border: '1px solid rgba(var(--rgb-violet-500), 0.28)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
              <label className="form-label" style={{ fontSize: 'var(--text-xs)' }}>Organization ID</label>
              <div style={{ display: 'flex', gap: '8px' }}>
                <input
                  type="text"
                  className="form-input"
                  placeholder="org-default"
                  value={ssoOrgId}
                  onChange={(e) => setSsoOrgId(e.target.value)}
                />
                {showOidcButton && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ whiteSpace: 'nowrap' }}
                    onClick={handleOidcLogin}
                    disabled={submitting}
                  >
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
                <div style={{ marginTop: '8px', fontSize: 'var(--text-2xs)', color: ssoReady.length ? 'var(--color-emerald-400)' : 'var(--text-muted)' }}>
                  {ssoReady.length
                    ? `SSO Ready: ${ssoReady.join(', ')}`
                    : `SSO is not enabled yet for '${(ssoProviderInfo || samlProviderInfo).org_id}'`}
                </div>
              )}
            </div>
          )}
        </div>

        {errorMsg && (
          <div style={{ background: 'rgba(var(--rgb-red-500), 0.15)', border: '1px solid rgba(var(--rgb-red-500), 0.3)', color: 'var(--color-red-300)', padding: '10px 14px', borderRadius: 'var(--radius-sm)', marginBottom: '18px', fontSize: 'var(--text-sm)' }}>
            {errorMsg}
          </div>
        )}

        {passwordChanged && isLogin && (
          <p className="zq-auth-text" role="status">Your password was changed. Sign in with the new one.</p>
        )}

        {invited && !isLogin && (
          <p className="zq-auth-text">You were invited to an organization. Choose your name and password to join it.</p>
        )}

        {inviteOnly && !invited && !isLogin && (
          <p className="zq-auth-text">
            Accounts here are by invitation only. Open the link in your invite email, or enter the token an admin gave you.
          </p>
        )}

        <form onSubmit={handleSubmit}>
          {!isLogin && (
            <>
              <div className="form-group">
                <label className="form-label">Full Name</label>
                <input 
                  type="text" 
                  className="form-input" 
                  placeholder="e.g. Alex Morgan" 
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                />
              </div>
              {!invited && (
                <div className="form-group">
                  <label className="form-label" htmlFor="invite-token">
                    Organization Invite Token{' '}
                    {!inviteOnly && <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>(optional)</span>}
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
            <label className="form-label">Email Address</label>
            <input 
              type="email" 
              className="form-input" 
              placeholder="devops@company.com" 
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="form-group">
            <label className="form-label">Password</label>
            <input 
              type="password" 
              className="form-input" 
              placeholder="••••••••••••" 
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              minLength={isLogin ? undefined : 12}
              maxLength={isLogin ? undefined : 72}
              autoComplete={isLogin ? 'current-password' : 'new-password'}
              required
            />
            {!isLogin && (
              <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', marginTop: '6px' }}>
                At least 12 characters. Common or repetitive passwords are rejected.
              </p>
            )}
            {isLogin && (
              <button type="button" className="zq-auth-link" onClick={() => goToResetStep('ask')} disabled={submitting}>
                Forgot password?
              </button>
            )}
          </div>

          <button type="submit" className="btn btn-primary" style={{ width: '100%', justifyContent: 'center', marginTop: '10px' }} disabled={submitting}>
            <ShieldCheck size={18} />
            <span>{submitting ? 'Authenticating...' : (isLogin ? 'Sign In' : 'Create Account')}</span>
          </button>
        </form>
    </Modal>
  );
}
