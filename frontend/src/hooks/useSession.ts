import { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api/client';
import { soundFx } from '../utils/audioFx';
import type { TokenResponse, UserResponse } from '../types/api';
import type { TriggerToast } from './useToast';

const TOKEN_KEY = 'zelqora_token';
const REFRESH_TOKEN_KEY = 'zelqora_refresh_token';
const USER_KEY = 'zelqora_user';
export const OIDC_CALLBACK_PATH = '/auth/oidc/callback';

// The SSO callback's state already handled. Module-level so that StrictMode's second run of the effect (and a
// remount) can't send the same one-time code twice.
let lastHandledOidcState: string | null = null;

function readStoredUser(): UserResponse | null {
  try {
    const saved = localStorage.getItem(USER_KEY);
    return saved ? (JSON.parse(saved) as UserResponse) : null;
  } catch {
    return null;
  }
}

function clearStoredSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export interface Session {
  user: UserResponse | null;
  token: string | null;
  /** After the sign-in dialog succeeded (it stores the tokens itself). */
  signedIn: (user: UserResponse, token: string) => void;
  /** Ends the session on the server, then in this browser. */
  logout: () => Promise<void>;
}

/**
 * The signed-in user. On start it asks the server who the user is, so a changed role or a suspension takes effect
 * at once, and signs out if the server no longer accepts the session. It also completes an SSO sign-in that
 * returns to /auth/oidc/callback, and signs out when the API client reports that the session expired.
 */
export function useSession(triggerToast: TriggerToast): Session {
  const location = useLocation();
  const navigate = useNavigate();
  const [user, setUser] = useState<UserResponse | null>(readStoredUser);
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));

  const endLocalSession = useCallback(() => {
    clearStoredSession();
    setUser(null);
    setToken(null);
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
      triggerToast(`OIDC Sign-In failed: ${errParam}`, 'error');
      return;
    }
    if (!code || !state) return;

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
        localStorage.setItem(TOKEN_KEY, data.access_token);
        if (data.refresh_token) localStorage.setItem(REFRESH_TOKEN_KEY, data.refresh_token);
        localStorage.setItem(USER_KEY, JSON.stringify(data.user));
        setUser(data.user);
        setToken(data.access_token);
        triggerToast(`Signed in via SSO as ${data.user.email}`, 'success');
      } catch (err) {
        triggerToast(`OIDC SSO Error: ${err instanceof Error ? err.message : String(err)}`, 'error');
      }
    })();
    // triggerToast is stable (useToast); the callback is handled once per state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.search, navigate]);

  // The API client could not refresh the session.
  useEffect(() => {
    const handleSessionExpired = () => {
      localStorage.removeItem(USER_KEY);
      setUser(null);
      setToken(null);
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

  const signedIn = useCallback(
    (userData: UserResponse, jwtToken: string) => {
      soundFx.playHealSweep();
      setUser(userData);
      setToken(jwtToken);
      triggerToast(`Welcome back to ZELQORA, ${userData.full_name || userData.email}!`, 'success');
    },
    [triggerToast]
  );

  return { user, token, signedIn, logout };
}
