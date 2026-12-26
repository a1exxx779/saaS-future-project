import { useState } from 'react';
import { request } from '../api/request';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import { count } from '../utils/words';
import ConfirmButton from './ConfirmButton';
import PagePanel from './PagePanel';

/** How long the server keeps history (`purge_expired_metrics` in backend/app/services/metrics_trend.py). */
export const HISTORY_DAYS = 7;

/** What ZELQORA deletes by itself, and a button to do it now (admins only). */
export default function OldDataCard({ canDelete, triggerToast }: { canDelete: boolean; triggerToast?: TriggerToast }) {
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    setBusy(true);
    try {
      const { purged_records: records } = await request<{ purged_records?: number }>(
        `/api/v1/system/purge-metrics?days=${HISTORY_DAYS}`, 'the server could not be reached', 'POST',
      );
      triggerToast?.(records ? `${count(records, 'old record', 'old records')} deleted.` : `Nothing was older than ${HISTORY_DAYS} days.`, 'success');
    } catch (err) {
      triggerToast?.(`Nothing was deleted: ${messageOf(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };
  return (
    <PagePanel
      title="Old data"
      note={`Every few hours, ZELQORA deletes what is older than ${HISTORY_DAYS} days: CPU and memory history, resolved incidents, entries in incident timelines, and finished fixes. Open incidents, your settings and the audit log stay.`}
    >
      {canDelete && (
        <div className="zq-row-actions"><ConfirmButton action="Delete now" confirm="Yes, delete" name={`what is older than ${HISTORY_DAYS} days`} onConfirm={remove} disabled={busy} /></div>
      )}
    </PagePanel>
  );
}
