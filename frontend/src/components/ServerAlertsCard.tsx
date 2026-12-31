import { useState } from 'react';
import { Send } from 'lucide-react';
import { request } from '../api/request';
import type { Answer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import PagePanel, { LoadProblem, WHO } from './PagePanel';

export const SERVER_ALERTS = '/api/v1/operator/server-alerts';

/** GET /api/v1/operator/server-alerts */
export interface ServerAlerts {
  /** Who is told: OPERATOR_EMAILS. */
  emails: string[];
  /** Whether the server has a mail server. */
  can_send: boolean;
}

/** Who hears about it when ZELQORA itself has a problem. Only for the people who run this server (OPERATOR_EMAILS). */
export default function ServerAlertsCard({ alerts, triggerToast }: { alerts: Answer<ServerAlerts>; triggerToast?: TriggerToast }) {
  const [sending, setSending] = useState(false);
  const test = async () => {
    setSending(true);
    try {
      const answer = await request<ServerAlerts>(`${SERVER_ALERTS}/test`, 'Could not send the test email.', 'POST');
      triggerToast?.(`Test email sent to ${answer.emails.join(', ')}.`, 'success');
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setSending(false);
    }
  };

  const { data } = alerts;
  if (!data && !alerts.error) return null;
  return (
    <PagePanel title="Problems of this server" note="Tells the people who run this server when ZELQORA itself has a problem. Alerts about your clusters are on the Alerts page." who={WHO.server}>
      {!data ? <LoadProblem what="who is told about problems" error={alerts.error} onRetry={alerts.reload} /> : (
        <div className="zq-stack">
          {data.can_send ? (
            <>
              <p>When ZELQORA has a problem of its own, such as a database it can’t reach, it emails <strong className="zq-breakable">{data.emails.join(', ')}</strong>.</p>
              <div className="zq-row-wrap">
                <button type="button" className="btn btn-secondary" onClick={test} disabled={sending}><Send size={14} aria-hidden="true" /> {sending ? 'Sending…' : 'Send a test email'}</button>
              </div>
            </>
          ) : (
            <p><strong>Nobody is told.</strong> This server can’t send email: set <code>SMTP_HOST</code> and <code>SMTP_FROM</code> in its settings. Until then, problems are only in its log.</p>
          )}
          <p className="zq-section-note">A server that is down can’t email you. For that, let an uptime checker open <code className="zq-breakable">{`${window.location.origin}/readyz`}</code> every few minutes.</p>
        </div>
      )}
    </PagePanel>
  );
}
