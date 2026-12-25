import { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api/client';
import { SAML_CALLBACK_PATH, takeSamlVerifier } from '../api/samlSignIn';
import { soundFx } from '../utils/audioFx';
import type { TokenResponse, UserResponse } from '../types/api';
import type { TriggerToast } from './useToast';

const TOKEN_KEY = 'zelqora_token';
const REFRESH_TOKEN_KEY = 'zelqora_refresh_token';
const USER_KEY = 'zelqora_user';
export const OIDC_CALLBACK_PATH = '/auth/oidc/callback';
export { SAML_CALLBACK_PATH };

// The SSO callback's state already handled. Module-level so that StrictMode's second run of the effect (and a
// remount) can't send the same one-time code twice.
let lastHandledOidcState: string | null = null;
// The same for a SAML sign-in's one-time code.
let lastHandledSamlResult: string | null = null;

function readStoredUser(): UserResponse | null {
  try {
    const saved = localStorage.getItem(USER_KEY);
    return saved ? (JSON.parse(saved) as UserResponse) : null;
  } catch {
    return null;
  }
}

/** The address an identity provider sends back to with a code (without one, there is nothing to complete). */
function returnsFromSso(pathname: string, search: string, hash: string): boolean {
  if (pathname === OIDC_CALLBACK_PATH) return new URLSearchParams(search).has('code');
  return pathname === SAML_CALLBACK_PATH && new URLSearchParams(hash.replace(/^#/, '')).has('code');
}

function clearStoredSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export interface Session {
  user: UserResponse | null;
  token: string | null;
  /** This visit began with the answer of an identity provider: false once it was refused, or the session it gave ended. */
  arrivedFromSso: boolean;
  /** After the sign-in dialog succeeded (it stores the tokens itself). */
  signedIn: (user: UserResponse, token: string) => void;
  /** After the API client stored a new session for the same user (a changed password). */
  renewed: (token: string) => void;
  /** Ends the session on the server, then in this browser. */
  logout: () => Promise<void>;
  /** Ends the session in this browser: the server deleted the account with its organization. */
  organizationDeleted: () => void;
}

/**
 * The signed-in user. On start it asks the server who the user is, so a changed role or a suspension takes effect
 * at once, and signs out if the server no longer accepts the session. It also completes an SSO sign-in that
 * returns to /auth/oidc/callback or /auth/saml/callback, and signs out when the API client reports that the session
 * expired.
 */
export function useSession(triggerToast: TriggerToast): Session {
  const location = useLocation();
  const navigate = useNavigate();
  const [user, setUser] = useState<UserResponse | null>(readStoredUser);
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));
  const [arrivedFromSso, setArrivedFromSso] = useState(() => returnsFromSso(location.pathname, location.search, location.hash));

  // Stores the session an SSO sign-in (OIDC or SAML) returned and tells the user.
  const startSsoSession = (accessToken: string, refreshToken: string | null | undefined, ssoUser: UserResponse) => {
    localStorage.setItem(TOKEN_KEY, accessToken);
    if (refreshToken) localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
    localStorage.setItem(USER_KEY, JSON.stringify(ssoUser));
    setUser(ssoUser);
    setToken(accessToken);
    triggerToast(`Signed in via SSO as ${ssoUser.email}`, 'success');
  };

  const endLocalSession = useCallback(() => {
    clearStoredSession();
    setUser(null);
    setToken(null);
    setArrivedFromSso(false);
  }, []);

  // Refresh the user (/auth/me) so role or suspension changes take effect immediately.
  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    apiFetch('/api/v1/auth/me')
      .then(async (res) => {
        if (cancelled) return;
        if (res.ok) {
          const freshUser = (await res.json().catch(() => null)) as UserResponse | null;
          if (freshUser && !cancelled) {
            localStorage.setItem(USER_KEY, JSON.stringify(freshUser));
            setUser(freshUser);
          }
        } else if (res.status === 401 || res.status === 403) {
          endLocalSession();
        }
      })
      .catch(() => {
        // Offline: keep the session; the next request will tell.
      });
    return () => {
      cancelled = true;
    };
  }, [token, endLocalSession]);

  // Complete an SSO sign-in: /auth/oidc/callback?code=...&state=... (or ?error=... from the identity provider).
  useEffect(() => {
    const isCallbackPath = location.pathname === OIDC_CALLBACK_PATH || window.location.pathname === OIDC_CALLBACK_PATH;
    if (!isCallbackPath) return;

    const params = new URLSearchParams(location.search || window.location.search);
    const code = params.get('code');
    const state = params.get('state');
    const errParam = params.get('error_description') || params.get('error');
    const stateKey = state || errParam || '__empty__';
    if (lastHandledOidcState === stateKey) return;
    lastHandledOidcState = stateKey;

    navigate('/', { replace: true });

    if (errParam) {
      setArrivedFromSso(false);
      triggerToast(`OIDC Sign-In failed: ${errParam}`, 'error');
      return;
    }
    if (!code || !state) {
      setArrivedFromSso(false);
      return;
    }

    (async () => {
      try {
        const res = await apiFetch('/api/v1/auth/oidc/callback', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code, state }),
        });
        const data = (await res.json().catch(() => ({}))) as Partial<TokenResponse> & { detail?: string };
        if (!res.ok || !data.access_token || !data.user) {
          throw new Error(data.detail || 'OIDC callback verification failed.');
        }
        startSsoSession(data.access_token, data.refresh_token, data.user);
      } catch (err) {
        setArrivedFromSso(false);
        triggerToast(`OIDC SSO Error: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    })();
    // triggerToast is stable (useToast); the callback is handled once per state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.search, navigate]);

  // Complete a SAML sign-in: /auth/saml/callback#code=... (or #error=...). The server puts the result in the fragment,
  // which never reaches a server; the code is exchanged with the secret this tab kept when the sign-in started.
  useEffect(() => {
    const isCallbackPath = location.pathname === SAML_CALLBACK_PATH || window.location.pathname === SAML_CALLBACK_PATH;
    if (!isCallbackPath) return;

    const params = new URLSearchParams((location.hash || window.location.hash).replace(/^#/, ''));
    const code = params.get('code');
    const errParam = params.get('error');
    const resultKey = code || errParam || '__empty__';
    if (lastHandledSamlResult === resultKey) return;
    lastHandledSamlResult = resultKey;

    navigate('/', { replace: true });

    const verifier = takeSamlVerifier();
    if (errParam) {
      setArrivedFromSso(false);
      triggerToast(`SAML sign-in failed: ${errParam}`, 'error');
      return;
    }
    if (!code) return;
    if (!verifier) {
      setArrivedFromSso(false);
      triggerToast('SAML sign-in failed: it was started in another tab or browser. Sign in again.', 'error');
      return;
    }

    (async () => {
      try {
        const res = await apiFetch('/api/v1/auth/saml/exchange', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code, verifier }),
        });
        const data = (await res.json().catch(() => ({}))) as Partial<TokenResponse> & { detail?: string };
        if (!res.ok || !data.access_token || !data.user) {
          throw new Error(data.detail || 'The sign-in could not be completed.');
        }
        startSsoSession(data.access_token, data.refresh_token, data.user);
      } catch (err) {
        setArrivedFromSso(false);
        triggerToast(`SAML sign-in failed: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    })();
    // triggerToast is stable (useToast); the callback is handled once per code.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.hash, navigate]);

  // The API client could not refresh the session.
  useEffect(() => {
    const handleSessionExpired = () => {
      localStorage.removeItem(USER_KEY);
      setUser(null);
      setToken(null);
      setArrivedFromSso(false);
      triggerToast('Session expired — please sign in again.', 'warning');
    };
    window.addEventListener('zelqora:session-expired', handleSessionExpired);
    return () => window.removeEventListener('zelqora:session-expired', handleSessionExpired);
  }, [triggerToast]);

  const logout = useCallback(async () => {
    soundFx.playClick();
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
    if (localStorage.getItem(TOKEN_KEY) || refreshToken) {
      try {
        await apiFetch('/api/v1/auth/logout', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken || null }),
        });
      } catch {
        // The server may be unreachable: the browser still forgets the session below.
      }
    }
    endLocalSession();
    triggerToast('Logged out successfully.', 'info');
  }, [endLocalSession, triggerToast]);

  const organizationDeleted = useCallback(() => {
    endLocalSession();
    navigate('/');
    triggerToast('The organization and all its data were deleted.', 'success');
  }, [endLocalSession, navigate, triggerToast]);

  const signedIn = useCallback(
    (userData: UserResponse, jwtToken: string) => {
      setUser(userData);
      setToken(jwtToken);
      triggerToast(`Welcome back to ZELQORA, ${userData.full_name || userData.email}!`, 'success');
    },
    [triggerToast]
  );

  return { user, token, arrivedFromSso, signedIn, renewed: setToken, logout, organizationDeleted };
}
