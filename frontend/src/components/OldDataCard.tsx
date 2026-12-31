import { useState } from 'react';
import { request } from '../api/request';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import { count } from '../utils/words';
import ConfirmButton from './ConfirmButton';
import PagePanel from './PagePanel';

/** How many days the server keeps history (backend/app/services/metrics_trend.py). */
export const METRICS_DAYS = 7;
export const INCIDENT_DAYS = 30;

/** What ZELQORA deletes by itself, and a button to do it now (admins only). */
export default function OldDataCard({ canDelete, triggerToast }: { canDelete: boolean; triggerToast?: TriggerToast }) {
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    setBusy(true);
    try {
      const { purged_records: records } = await request<{ purged_records?: number }>(
        `/api/v1/system/purge-metrics?days=${METRICS_DAYS}`, 'the server could not be reached', 'POST',
      );
      triggerToast?.(records ? `${count(records, 'old record', 'old records')} deleted.` : 'Nothing was old enough to delete.', 'success');
    } catch (err) {
      triggerToast?.(`Nothing was deleted: ${messageOf(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };
  return (
    <PagePanel
      title="Old data"
      who={canDelete ? 'It runs by itself. Only admins can start it now.' : 'It runs by itself.'}
      note={`Every few hours, ZELQORA deletes CPU and memory history older than ${METRICS_DAYS} days, and resolved incidents, entries in incident timelines and finished fixes older than ${INCIDENT_DAYS} days. Open incidents, your settings and the audit log stay.`}
    >
      {canDelete && (
        <div className="zq-row-actions"><ConfirmButton action="Delete now" confirm="Yes, delete" name="what is old enough" what="Deletes it now instead of in the next hours. That can’t be undone." onConfirm={remove} disabled={busy} /></div>
      )}
    </PagePanel>
  );
}
