import { useState } from 'react';
import type { FormEvent, RefObject } from 'react';
import { UserPlus } from 'lucide-react';
import { request } from '../api/request';
import type { Answer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import { formatTime, messageOf } from '../utils/incidents';
import { ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import StateBadge from './StateBadge';

export interface Invite {
  id: string;
  email?: string | null;
  role: Role;
  created_by?: string | null;
  expires_at?: string | null;
  used_at?: string | null;
}

/** POST /api/v1/org/invites */
interface NewInvite {
  invite_token?: string;
  email?: string | null;
  emailed?: boolean;
  email_problem?: string | null;
}

export interface InvitationsCardProps {
  invites: Answer<{ invites?: Invite[] }>;
  /** After anything that takes or frees a place in the plan. */
  onPlaces: () => void;
  emailRef: RefObject<HTMLInputElement>;
  triggerToast?: TriggerToast;
}

const INVITES = '/api/v1/org/invites';
const NONE: FleetCluster[] = [];
const ANYBODY = 'Whoever has the token';

type InviteState = 'Open' | 'Used' | 'Expired';
const stateOf = (invite: Invite, now: number): InviteState => {
  if (invite.used_at) return 'Used';
  return invite.expires_at && Date.parse(invite.expires_at) <= now ? 'Expired' : 'Open';
};
const ORDER: InviteState[] = ['Open', 'Expired', 'Used'];

const delivery = ({ emailed, email_problem: problem, email }: NewInvite) => {
  if (emailed) return `Invite emailed to ${email}. You don't need to send them this token.`;
  return problem ? `${problem} Send ${email} this token yourself.` : 'Send this token to the person you are inviting. They enter it when they register.';
};

/** Inviting people, and the invitations made so far. */
export default function InvitationsCard({ invites, onPlaces, emailRef, triggerToast }: InvitationsCardProps) {
  const now = useNow();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('operator');
  const [hours, setHours] = useState('72');
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<NewInvite | null>(null);

  const sortBy: Record<string, (i: Invite) => SortValue> = {
    email: (i) => i.email || ANYBODY, state: (i) => ORDER.indexOf(stateOf(i, now)), until: (i) => i.expires_at || null,
  };
  const { sort, onSort, page } = useLocalTable(invites.data ? invites.data.invites || [] : null, sortBy, { key: 'state', desc: false }, 20);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setCreated(null);
    try {
      const answer = await request<NewInvite>(INVITES, 'Could not create the invite.', 'POST', { email: email.trim() || null, role, expires_hours: Number(hours) || 72 });
      setCreated(answer);
      setEmail('');
      if (answer.emailed) triggerToast?.(`Invite emailed to ${answer.email}.`, 'success');
      else if (answer.email_problem) triggerToast?.('Invite created, but it was not emailed.', 'warning');
      else triggerToast?.('Invite created. Copy its token now.', 'success');
      invites.reload();
      onPlaces();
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
      onPlaces();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const columns: Column<Invite>[] = [
    { key: 'email', title: 'For', sort: 'asc', className: 'zq-table-mid', cell: (i) => <div>{i.email || ANYBODY}{i.created_by && <div className="zq-inc-muted">from {i.created_by}</div>}</div> },
    { key: 'role', title: 'Role', cell: (i) => ROLE_NAMES[i.role] || i.role },
    {
      key: 'state', title: 'State', sort: 'asc', cell: (i) => {
        const state = stateOf(i, now);
        return <StateBadge health={state === 'Open' ? 'healthy' : 'offline'}>{state}</StateBadge>;
      },
    },
    { key: 'until', title: 'Valid until', sort: 'desc', className: 'zq-table-short', cell: (i) => (i.expires_at ? formatTime(i.expires_at) : 'No end') },
    {
      key: 'actions', title: 'Actions', cell: (i) => (i.used_at ? <span className="zq-inc-muted">None</span> : (
        <div className="zq-row-actions"><ConfirmButton action="Withdraw" name={`the invite for ${i.email || ANYBODY.toLowerCase()}`} onConfirm={() => revoke(i)} /></div>
      )),
    },
  ];

  return (
    <FleetTable
      title="Invitations" name="invitations" clusters={NONE} list={{ ...page, error: invites.error, reload: invites.reload }} columns={columns} rowKey={(i) => i.id} sort={sort} onSort={onSort}
      note="An invite works once. With an address, only that address can use it."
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
            <div className="zq-row-wrap">
              <button type="submit" className="btn btn-primary" disabled={busy}><UserPlus size={15} aria-hidden="true" /> {busy ? 'Creating…' : 'Create invite'}</button>
            </div>
          </form>
          {created?.invite_token && (
            <OneTimeSecret title={`Token for ${created.email || 'your invite'}`} value={created.invite_token} testId="invite-token" onDone={() => setCreated(null)}>
              {delivery(created)}
            </OneTimeSecret>
          )}
        </>
      )}
    />
  );
}
