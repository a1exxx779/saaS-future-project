import { useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { Building2 } from 'lucide-react';
import { request } from '../api/request';
import type { Answer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import { formatTime, messageOf } from '../utils/incidents';
import { INVITE_STATES, inviteDelivery, inviteState } from '../utils/invites';
import type { InviteDelivery } from '../utils/invites';
import type { SortValue } from '../utils/sortRows';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import { WHO } from './PagePanel';
import StateBadge from './StateBadge';

export const NEW_CUSTOMERS = '/api/v1/operator/organization-invites';

export interface OrganizationInvite {
  id: string;
  email: string;
  org_name: string;
  created_by?: string | null;
  expires_at: string;
  used_at?: string | null;
}

type Created = OrganizationInvite & InviteDelivery & { email: string; invite_token?: string };

export interface NewCustomersCardProps {
  invites: Answer<{ invites?: OrganizationInvite[] }>;
  triggerToast?: TriggerToast;
  /** Beside the title. */
  actions?: ReactNode;
}

const NONE: FleetCluster[] = [];
const VALID_FOR = [[72, '3 days'], [168, '7 days'], [336, '14 days'], [720, '30 days']] as const;

/** Inviting somebody to start an organization of their own. Only for the people who run this server (OPERATOR_EMAILS). */
export default function NewCustomersCard({ invites, triggerToast, actions }: NewCustomersCardProps) {
  const now = useNow();
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [hours, setHours] = useState(168);
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<Created | null>(null);

  const sortBy: Record<string, (i: OrganizationInvite) => SortValue> = {
    name: (i) => i.org_name, state: (i) => INVITE_STATES.indexOf(inviteState(i, now)), until: (i) => i.expires_at,
  };
  const { sort, onSort, page } = useLocalTable(invites.data ? invites.data.invites || [] : null, sortBy, { key: 'state', desc: false }, 20);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setCreated(null);
    try {
      const answer = await request<Created>(NEW_CUSTOMERS, 'Could not create the invite.', 'POST', { email: email.trim(), org_name: name.trim(), expires_hours: hours });
      setCreated(answer);
      setEmail('');
      setName('');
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
  const withdraw = async (invite: OrganizationInvite) => {
    try {
      await request(`${NEW_CUSTOMERS}/${encodeURIComponent(invite.id)}`, 'Could not withdraw the invite.', 'DELETE');
      triggerToast?.('Invite withdrawn.', 'success');
      setCreated((shown) => (shown?.id === invite.id ? null : shown));
      invites.reload();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const columns: Column<OrganizationInvite>[] = [
    { key: 'name', title: 'Organization', sort: 'asc', className: 'zq-table-mid', cell: (i) => <div>{i.org_name}<div className="zq-inc-muted">{i.email}</div></div> },
    {
      key: 'state', title: 'State', sort: 'asc', cell: (i) => {
        const state = inviteState(i, now);
        return <StateBadge health={state === 'Open' ? 'healthy' : 'offline'}>{state}</StateBadge>;
      },
    },
    { key: 'until', title: 'Valid until', sort: 'desc', className: 'zq-table-short', cell: (i) => formatTime(i.expires_at) },
    {
      key: 'actions', title: 'Actions', cell: (i) => (i.used_at ? <span className="zq-inc-muted">None</span> : (
        <div className="zq-row-actions"><ConfirmButton action="Withdraw" name={`the invite for ${i.org_name}`} what="Nobody can start an organization with this invite any more. You can create a new one." onConfirm={() => withdraw(i)} /></div>
      )),
    },
  ];

  return (
    <FleetTable expected={2}
      title="New customers" name="customer invitations" clusters={NONE} list={{ ...page, error: invites.error, reload: invites.reload }} columns={columns} rowKey={(i) => i.id} sort={sort} onSort={onSort}
      note="Gives somebody a new, empty organization of their own, as its admin. They can't see your clusters or members, and you can't see theirs." who={WHO.server}
      empty="Nobody invited yet."
      above={(
        <>
          <form className="zq-inline-form" onSubmit={create} aria-label="Invite a new customer">
            <div className="zq-tiles zq-tiles--fields">
              <label className="zq-field">
                <span>Their email address</span>
                <input type="email" required maxLength={254} className="form-input" placeholder="person@customer.com" value={email} onChange={(e) => setEmail(e.target.value)} />
              </label>
              <label className="zq-field">
                <span>Name of their organization</span>
                <input type="text" required maxLength={100} className="form-input" placeholder="Customer Ltd" value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <label className="zq-field">
                <span>Invite valid for</span>
                <select className="form-input" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                  {VALID_FOR.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
            </div>
            <div className="zq-row-wrap">
              <button type="submit" className="btn btn-primary" disabled={busy}><Building2 size={15} aria-hidden="true" /> {busy ? 'Inviting…' : 'Invite customer'}</button>
            </div>
          </form>
          {created?.invite_token && (
            <OneTimeSecret title={`Token for ${created.email}`} value={created.invite_token} testId="customer-invite-token" onDone={() => setCreated(null)}>
              {inviteDelivery(created)}
            </OneTimeSecret>
          )}
        </>
      )}
    >
      {actions}
    </FleetTable>
  );
}
