import { useState } from 'react';
import type { FormEvent, RefObject } from 'react';
import { UserPlus } from 'lucide-react';
import { request } from '../api/request';
import type { Answer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import { CHOOSE_ONE, clustersText, clustersToSend } from '../utils/clusterAccess';
import type { ClusterAccess } from '../utils/clusterAccess';
import { formatTime, messageOf } from '../utils/incidents';
import { INVITE_STATES, inviteDelivery, inviteState } from '../utils/invites';
import type { InviteDelivery } from '../utils/invites';
import { ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import ClusterChoice from './ClusterChoice';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import { WHO } from './PagePanel';
import StateBadge from './StateBadge';

export interface Invite extends ClusterAccess {
  id: string;
  email?: string | null;
  role: Role;
  created_by?: string | null;
  expires_at?: string | null;
  used_at?: string | null;
}

/** POST /api/v1/org/invites */
interface NewInvite extends InviteDelivery {
  invite_token?: string;
}

export interface InvitationsCardProps {
  invites: Answer<{ invites?: Invite[] }>;
  /** Every cluster of the organization, to choose from. */
  clusters: FleetCluster[];
  emailRef: RefObject<HTMLInputElement>;
  triggerToast?: TriggerToast;
}

const INVITES = '/api/v1/org/invites';
const NONE: FleetCluster[] = [];
const EVERYTHING = { all_clusters: true, cluster_ids: [] as string[] };
const ANYBODY = 'Whoever has the token';

/** Inviting people, and the invitations made so far. */
export default function InvitationsCard({ invites, clusters, emailRef, triggerToast }: InvitationsCardProps) {
  const now = useNow();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('operator');
  const [hours, setHours] = useState('72');
  const [access, setAccess] = useState(EVERYTHING);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<NewInvite | null>(null);

  const sortBy: Record<string, (i: Invite) => SortValue> = {
    email: (i) => i.email || ANYBODY, state: (i) => INVITE_STATES.indexOf(inviteState(i, now)), until: (i) => i.expires_at || null,
  };
  const { sort, onSort, page } = useLocalTable(invites.data ? invites.data.invites || [] : null, sortBy, { key: 'state', desc: false }, 20);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    const chosen = role === 'admin' ? EVERYTHING : access;
    const missing = !chosen.all_clusters && chosen.cluster_ids.length === 0;
    setProblem(missing ? CHOOSE_ONE : '');
    if (missing) return;
    setBusy(true);
    setCreated(null);
    try {
      const answer = await request<NewInvite>(INVITES, 'Could not create the invite.', 'POST', { email: email.trim() || null, role, expires_hours: Number(hours) || 72, ...clustersToSend(chosen) });
      setCreated(answer);
      setEmail('');
      setAccess(EVERYTHING);
      if (answer.emailed) triggerToast?.(`Invite emailed to ${answer.email}.`, 'success');
      else if (answer.email_problem) triggerToast?.('Invite created, but it was not emailed.', 'warning');
      else triggerToast?.('Invite created. Copy its token now.', 'success');
      invites.reload();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy(false);
    }
  };
  const revoke = async (invite: Invite) => {
    try {
      await request(`${INVITES}/${encodeURIComponent(invite.id)}`, 'Could not withdraw the invite.', 'DELETE');
      triggerToast?.('Invite withdrawn.', 'success');
      invites.reload();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const columns: Column<Invite>[] = [
    { key: 'email', title: 'For', sort: 'asc', className: 'zq-table-mid', cell: (i) => <div>{i.email || ANYBODY}{i.created_by && <div className="zq-inc-muted">from {i.created_by}</div>}</div> },
    { key: 'role', title: 'Role', cell: (i) => <div>{ROLE_NAMES[i.role] || i.role}{i.all_clusters === false && <div className="zq-inc-muted">{clustersText(i, clusters)}</div>}</div> },
    {
      key: 'state', title: 'State', sort: 'asc', cell: (i) => {
        const state = inviteState(i, now);
        return <StateBadge health={state === 'Open' ? 'healthy' : 'offline'}>{state}</StateBadge>;
      },
    },
    { key: 'until', title: 'Valid until', sort: 'desc', className: 'zq-table-short', cell: (i) => (i.expires_at ? formatTime(i.expires_at) : 'No end') },
    {
      key: 'actions', title: 'Actions', cell: (i) => (i.used_at ? <span className="zq-inc-muted">None</span> : (
        <div className="zq-row-actions"><ConfirmButton action="Withdraw" name={`the invite for ${i.email || ANYBODY.toLowerCase()}`} what="Nobody can join with this invite any more. You can create a new one." onConfirm={() => revoke(i)} /></div>
      )),
    },
  ];

  return (
    <FleetTable expected={2}
      title="Invitations" name="invitations" clusters={NONE} list={{ ...page, error: invites.error, reload: invites.reload }} columns={columns} rowKey={(i) => i.id} sort={sort} onSort={onSort}
      note="Each invite lets one person join your organization, with the role and clusters you choose. With an address, only that address can use it." who={WHO.admins}
      empty="No invitations yet."
      above={(
        <>
          <form className="zq-inline-form" onSubmit={create} aria-label="Invite somebody">
            <div className="zq-tiles zq-tiles--fields">
              <label className="zq-field">
                <span>Email address (optional)</span>
                <input ref={emailRef} type="email" className="form-input" placeholder="teammate@company.com" value={email} onChange={(e) => setEmail(e.target.value)} />
              </label>
              <label className="zq-field">
                <span>Role</span>
                <select className="form-input" value={role} onChange={(e) => setRole(e.target.value as Role)}>
                  {Object.entries(ROLE_NAMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
              <label className="zq-field">
                <span>Valid for (hours)</span>
                <input type="number" min={1} max={720} required className="form-input" value={hours} onChange={(e) => setHours(e.target.value)} />
              </label>
            </div>
            {role !== 'admin' && <ClusterChoice all={access.all_clusters} ids={access.cluster_ids} clusters={clusters} onChange={(change) => setAccess((prev) => ({ ...prev, ...change }))} />}
            {problem && <p className="zq-form-error" role="alert">{problem}</p>}
            <div className="zq-row-wrap">
              <button type="submit" className="btn btn-primary" disabled={busy}><UserPlus size={15} aria-hidden="true" /> {busy ? 'Creating…' : 'Create invite'}</button>
            </div>
          </form>
          {created?.invite_token && (
            <OneTimeSecret title={`Token for ${created.email || 'your invite'}`} value={created.invite_token} testId="invite-token" onDone={() => setCreated(null)}>
              {inviteDelivery(created)}
            </OneTimeSecret>
          )}
        </>
      )}
    />
  );
}
