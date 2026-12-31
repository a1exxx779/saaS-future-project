import { useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { request } from '../api/request';
import type { Answer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import ConfirmButton from './ConfirmButton';
import PagePanel, { LoadProblem, WHO } from './PagePanel';
import Placeholder, { ButtonShape } from './Placeholder';

export const SECURITY = '/api/v1/org/security';

/** Whether everybody in the organization needs a second step to sign in (admins only). */
export default function RequireMfaCard({ security, triggerToast }: { security: Answer<{ require_mfa?: boolean }>; triggerToast?: TriggerToast }) {
  const [busy, setBusy] = useState(false);
  const required = Boolean(security.data?.require_mfa);
  const change = async (next: boolean) => {
    setBusy(true);
    try {
      security.setData(await request(SECURITY, 'Could not change the rule.', 'PUT', { require_mfa: next }));
      triggerToast?.(next ? 'Two-factor authentication is now required.' : 'Two-factor authentication is now optional.', 'success');
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy(false);
    }
  };
  return (
    <PagePanel title="Two-factor authentication for everybody" note="Decides whether everybody who signs in with a password also needs a code from an authenticator app." who={WHO.admins}>
      <div className="zq-rule">
        {security.data ? (
          <>
            <div>
              <strong>{required ? 'Required for everybody' : 'Up to each member'}</strong>
              <p className="zq-section-note">
                {required ? 'Whoever signs in with a password also needs a code.' : 'When you require it, members without it set it up at their next sign-in.'}
              </p>
            </div>
            {required
              ? <button type="button" className="btn btn-secondary" onClick={() => change(false)} disabled={busy}>Make it optional</button>
              : <div className="zq-row-actions"><ConfirmButton action="Require it" confirm="Yes, require it" name="for every member" what="From now on, nobody signs in with only a password. You can make it optional again." icon={<ShieldCheck size={12} aria-hidden="true" />} onConfirm={() => change(true)} disabled={busy} /></div>}
          </>
        ) : security.error
          ? <LoadProblem what="the two-factor rule" error={security.error} onRetry={security.reload} />
          : <><Placeholder text="Loading the two-factor rule…" /><ButtonShape /></>}
      </div>
    </PagePanel>
  );
}
