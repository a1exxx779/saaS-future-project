import { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

/** The links in ZELQORA's emails. Their token is in the fragment, which browsers never send to a server. */
export const CONFIRM_EMAIL_PATH = '/auth/confirm';
export const INVITE_PATH = '/auth/invite';
export const RESET_PASSWORD_PATH = '/auth/reset';
const EMAIL_LINK_PATHS = [CONFIRM_EMAIL_PATH, INVITE_PATH, RESET_PASSWORD_PATH];

export type EmailLink =
  | { kind: 'confirm'; token: string }
  /** `newOrg`: the invite starts an organization of their own, instead of adding them to the sender's. */
  | { kind: 'invite'; token: string; email: string; newOrg: boolean }
  | { kind: 'reset'; token: string };

export function readEmailLink(pathname: string, hash: string): EmailLink | null {
  const params = new URLSearchParams(hash.replace(/^#/, ''));
  const token = params.get('token');
  if (!token) return null;
  if (pathname === CONFIRM_EMAIL_PATH) return { kind: 'confirm', token };
  if (pathname === RESET_PASSWORD_PATH) return { kind: 'reset', token };
  if (pathname === INVITE_PATH) return { kind: 'invite', token, email: params.get('email') || '', newOrg: params.get('new_org') === '1' };
  return null;
}

/**
 * The email link the app was opened with, if any. It leaves the address bar (and the history) at once; opening the
 * link uses nothing up, so it can be opened again until the sign-in dialog finishes with it.
 */
export function useEmailLink(onOpened: () => void): { emailLink: EmailLink | null; clearEmailLink: () => void } {
  const location = useLocation();
  const navigate = useNavigate();
  const [emailLink, setEmailLink] = useState<EmailLink | null>(null);

  useEffect(() => {
    if (!EMAIL_LINK_PATHS.includes(location.pathname)) return;
    const link = readEmailLink(location.pathname, location.hash);
    navigate('/', { replace: true });
    if (!link) return;
    setEmailLink(link);
    onOpened();
    // onOpened only opens a dialog; the link is handled once per address.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.hash, navigate]);

  const clearEmailLink = useCallback(() => setEmailLink(null), []);
  return { emailLink, clearEmailLink };
}
