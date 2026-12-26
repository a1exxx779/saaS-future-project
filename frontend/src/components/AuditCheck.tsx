import { useCallback, useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { getJson } from '../api/fleetLists';
import { messageOf } from '../utils/incidents';
import StateBadge from './StateBadge';

interface CheckAnswer {
  valid: boolean;
  /** What was checked, or where the chain breaks. */
  message: string;
}

/** Whether the audit log is as it was written. A check that couldn't run says so: it isn't a pass. */
export default function AuditCheck() {
  const [answer, setAnswer] = useState<CheckAnswer | null>(null);
  const [error, setError] = useState('');
  const [checking, setChecking] = useState(true);

  const check = useCallback(async () => {
    setChecking(true);
    try {
      setAnswer(await getJson<CheckAnswer>('/api/v1/audit-logs/verify'));
      setError('');
    } catch (err) {
      setAnswer(null);
      setError(messageOf(err));
    } finally {
      setChecking(false);
    }
  }, []);
  useEffect(() => { check(); }, [check]);

  const tone = !answer ? 'offline' : answer.valid ? 'healthy' : 'critical';
  const words = answer ? (answer.valid ? 'Nothing was changed or removed' : 'Entries were changed or removed') : checking ? 'Checking' : 'Not checked';
  return (
    <div className="zq-audit-check" role={tone === 'critical' ? 'alert' : 'status'}>
      <StateBadge health={tone}>{words}</StateBadge>
      <span>{answer?.message || (checking ? 'Comparing the entries with their hashes…' : `The check couldn’t run: ${error}`)}</span>
      <button type="button" className="btn btn-secondary zq-btn-sm" onClick={check} disabled={checking}>
        <ShieldCheck size={13} aria-hidden="true" /> {checking ? 'Checking…' : 'Check again'}
      </button>
    </div>
  );
}
