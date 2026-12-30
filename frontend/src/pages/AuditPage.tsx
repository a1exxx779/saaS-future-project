import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import AuditCheck from '../components/AuditCheck';
import AuditExportsCard from '../components/AuditExportsCard';
import { CopyButton } from '../components/CopyValue';
import FleetTable from '../components/FleetTable';
import type { Column, Sort } from '../components/FleetTable';
import type { TriggerToast } from '../hooks/useToast';
import { usePage, useView } from '../hooks/useView';
import { AUDIT_PAGE, actionName, getAuditPage, isDone, resultName } from '../utils/auditLog';
import type { AuditEntry, AuditPageAnswer } from '../utils/auditLog';
import { formatTime, messageOf } from '../utils/incidents';
import { hasRole } from '../utils/roles';
import { compareWords } from '../utils/sortRows';
import '../styles/forms.css';

const EVERYTHING = { action: '' };
const NEWEST_FIRST: Sort = { key: 'when', desc: true };
const COLUMNS: Column<AuditEntry>[] = [
  { key: 'when', title: 'When', className: 'zq-table-short', cell: (e) => formatTime(e.created_at) },
  { key: 'what', title: 'What', className: 'zq-table-mid', cell: (e) => <div>{actionName(e.action)}<div className="zq-inc-muted">{e.action}</div></div> },
  { key: 'who', title: 'Who', className: 'zq-table-mid', cell: (e) => <div>{e.actor_email || e.actor_id || 'ZELQORA'}{e.ip_address && <div className="zq-inc-muted">from {e.ip_address}</div>}</div> },
  { key: 'target', title: 'On', className: 'zq-table-short', cell: (e) => e.target || <span className="zq-inc-muted">Nothing named</span> },
  { key: 'result', title: 'Result', cell: (e) => (isDone(e.result) ? resultName(e.result) : <span className="badge badge-offline">{resultName(e.result)}</span>) },
  { key: 'details', title: 'Details', className: 'zq-table-wide', cell: (e) => e.details || <span className="zq-inc-muted">None</span> },
  {
    key: 'hash', title: 'Hash', cell: (e) => (e.entry_hash
      ? <CopyButton label="the entry’s hash" value={e.entry_hash} text={e.entry_hash.replace(/^v\d+:/, '').slice(0, 8)} className="zq-btn-sm" />
      : <span className="zq-inc-muted">None</span>),
  },
];

/** Who did what, and when. Admins only: the server refuses everybody else. */
export default function AuditPage({ user = null, triggerToast }: { user?: { role?: string } | null; triggerToast?: TriggerToast }) {
  const isAdmin = hasRole(user, 'admin');
  const [{ action }, show] = useView(EVERYTHING);
  const [page, setPage] = usePage(action, 'page');
  const [answer, setAnswer] = useState<AuditPageAnswer | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const newest = useRef(0);

  const load = useCallback(async () => {
    const id = ++newest.current;
    setLoading(true);
    try {
      const data = await getAuditPage(action, page);
      if (id !== newest.current) return; // another page or filter was chosen meanwhile
      setAnswer(data);
      setError('');
    } catch (err) {
      if (id === newest.current) setError(messageOf(err));
    } finally {
      if (id === newest.current) setLoading(false);
    }
  }, [action, page]);
  useEffect(() => {
    if (isAdmin) load();
    return () => { newest.current += 1; };
  }, [isAdmin, load]);

  if (!isAdmin) {
    return (
      <section className="zq-page-card" aria-labelledby="audit-title">
        <h2 id="audit-title" className="zq-page-title">Audit log</h2>
        <p className="zq-empty-cell">Who did what, and when. Only an organization admin can read it.</p>
      </section>
    );
  }

  // The one an address names is a choice too, also before the list of them is there.
  const actions = [...new Set([...(answer?.actions || []), ...(action ? [action] : [])])].sort((a, b) => compareWords(actionName(a), actionName(b)));
  return (
    <div className="zq-stack-lg">
      <FleetTable
        title="Audit log" name="audit entries" clusters={[]} columns={COLUMNS} rowKey={(e) => e.id} sort={NEWEST_FIRST} onSort={() => {}}
        note="Who did what, and when, the newest first. Each entry holds the hash of the one before it, so a changed or missing entry shows."
        list={{ items: answer && answer.logs, total: answer?.total || 0, page, setPage, pageSize: AUDIT_PAGE, error, reload: load }}
        empty={action || page ? 'Nothing like this is recorded.' : 'Nothing is recorded yet.'}
        above={<AuditCheck />}
      >
        <label className="zq-audit-filter">
          <span>Show</span>
          <select className="form-input" aria-label="Filter by action" value={action} onChange={(e) => show({ action: e.target.value })}>
            <option value="">Everything</option>
            {actions.map((a) => <option key={a} value={a}>{actionName(a)}</option>)}
          </select>
        </label>
        <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>
          <RefreshCw size={14} aria-hidden="true" /> {loading ? 'Loading…' : 'Refresh'}
        </button>
      </FleetTable>
      <AuditExportsCard triggerToast={triggerToast} />
    </div>
  );
}
