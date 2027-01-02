import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Pencil, RotateCcw } from 'lucide-react';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import type { Answer } from '../hooks/useAnswer';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import { clustersText } from '../utils/clusterAccess';
import type { ClusterAccess } from '../utils/clusterAccess';
import { messageOf } from '../utils/incidents';
import { ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import MemberClustersForm from './MemberClustersForm';
import { WHO } from './PagePanel';
import StateBadge from './StateBadge';

export interface Member extends ClusterAccess {
  id: string;
  email: string;
  full_name?: string | null;
  role: Role;
  /** Their teams, or their groups in the identity provider, decide the role; it can't be changed here. */
  role_from_group?: boolean;
  /** The names of those that give it. */
  role_groups?: string[];
  /** So do their clusters, as one of those chose clusters. */
  clusters_from_group?: boolean;
  is_active: boolean;
  mfa_enabled?: boolean;
}

export interface MembersCardProps {
  /** Who is signed in: they can't remove or suspend themselves. */
  userId?: string;
  members: Answer<{ members?: Member[] }>;
  /** Every cluster of the organization, to choose from. */
  clusters: FleetCluster[];
  triggerToast?: TriggerToast;
  /** Beside the title. */
  actions?: ReactNode;
}

const MEMBERS = '/api/v1/org/members';
const NONE: FleetCluster[] = [];
const ROLES = Object.keys(ROLE_NAMES) as Role[];
const nameOf = (m: Member) => m.full_name || m.email;
const buttonOf = (m: Member) => `clusters-of-${m.id}`;
const SORT_BY: Record<string, (m: Member) => SortValue> = {
  name: nameOf, role: (m) => -ROLES.indexOf(m.role), state: (m) => (m.is_active ? 1 : 0), mfa: (m) => (m.mfa_enabled ? 1 : 0),
};

/** Who belongs to the organization, and what they may do. */
export default function MembersCard({ userId, members, clusters, triggerToast, actions }: MembersCardProps) {
  const [busy, setBusy] = useState('');
  /** Whose clusters are being chosen. */
  const [choosing, setChoosing] = useState<Member | null>(null);
  const chose = useRef<string | null>(null);
  useEffect(() => {
    if (!choosing && chose.current) document.getElementById(chose.current)?.focus(); // the form that had the focus is gone
    chose.current = choosing && buttonOf(choosing);
  }, [choosing]);
  const rows = members.data ? members.data.members || [] : null;
  const { sort, onSort, page } = useLocalTable(rows, SORT_BY, { key: 'name', desc: false }, 20);

  /** Runs one change at a time and says how it went. */
  const change = async (key: string, run: () => Promise<string>) => {
    setBusy(key);
    try {
      triggerToast?.(await run(), 'success');
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };
  const urlOf = (m: Member) => `${MEMBERS}/${encodeURIComponent(m.id)}`;
  const update = (m: Member, patch: Partial<Pick<Member, 'role' | 'is_active'>>, done: string) => change(m.id, async () => {
    await request(urlOf(m), 'Could not change the member.', 'PATCH', patch);
    await members.reload();
    return done;
  });
  const remove = (m: Member) => change(m.id, async () => {
    await request(urlOf(m), 'Could not remove the member.', 'DELETE');
    await members.reload();
    return `${m.email} was removed.`;
  });
  const resetMfa = (m: Member) => change(m.id, async () => {
    await request(`${urlOf(m)}/mfa/reset`, 'Could not reset two-factor authentication.', 'POST');
    await members.reload();
    return `Two-factor authentication of ${m.email} was reset.`;
  });

  const columns: Column<Member>[] = [
    {
      key: 'name', title: 'Member', sort: 'asc', className: 'zq-table-mid',
      cell: (m) => <div>{nameOf(m)}{m.id === userId && ' (you)'}{m.full_name && <div className="zq-inc-muted">{m.email}</div>}</div>,
    },
    {
      key: 'role', title: 'Role', sort: 'asc', cell: (m) => (m.role_from_group ? (
        <div>{ROLE_NAMES[m.role]}<div className="zq-inc-muted">{m.role_groups?.length ? `from ${m.role_groups.join(', ')}` : 'from a team or group'}</div></div>
      ) : (
        <select
          aria-label={`Role of ${nameOf(m)}`} className="form-input zq-role" value={m.role} disabled={busy === m.id}
          onChange={(e) => update(m, { role: e.target.value as Role }, `${m.email} is now ${ROLE_NAMES[e.target.value as Role].toLowerCase()}.`)}
        >
          {ROLES.map((role) => <option key={role} value={role}>{ROLE_NAMES[role]}</option>)}
        </select>
      )),
    },
    {
      key: 'clusters', title: 'Clusters', cell: (m) => (
        <div className="zq-row-actions">
          <span>{clustersText(m, clusters)}</span>
          {m.role !== 'admin' && !m.clusters_from_group && (
            <button id={buttonOf(m)} type="button" className="btn btn-secondary zq-btn-sm" disabled={busy === m.id} aria-label={`Choose the clusters ${nameOf(m)} sees`} onClick={() => setChoosing(m)}>
              <Pencil size={12} aria-hidden="true" /> Choose
            </button>
          )}
        </div>
      ),
    },
    { key: 'state', title: 'State', sort: 'asc', cell: (m) => <StateBadge health={m.is_active ? 'healthy' : 'offline'}>{m.is_active ? 'Active' : 'Suspended'}</StateBadge> },
    {
      key: 'mfa', title: 'Two-factor', sort: 'asc', cell: (m) => (
        <div className="zq-row-actions">
          <span>{m.mfa_enabled ? 'On' : 'Off'}</span>
          {m.mfa_enabled && m.id !== userId && (
            <ConfirmButton action="Reset" name={`two-factor authentication of ${nameOf(m)}`} what="Turns it off, for example after a lost phone. They sign in with their password and can set it up again." icon={<RotateCcw size={12} aria-hidden="true" />} onConfirm={() => resetMfa(m)} disabled={busy === m.id} />
          )}
        </div>
      ),
    },
    {
      key: 'actions', title: 'Actions', cell: (m) => (m.id === userId ? <span className="zq-inc-muted">None for yourself</span> : (
        <div className="zq-row-actions">
          <button
            type="button" className="btn btn-secondary zq-btn-sm" disabled={busy === m.id} aria-label={`${m.is_active ? 'Suspend' : 'Let back in'} ${nameOf(m)}`}
            onClick={() => update(m, { is_active: !m.is_active }, m.is_active ? `${m.email} was suspended.` : `${m.email} can sign in again.`)}
          >
            {m.is_active ? 'Suspend' : 'Let back in'}
          </button>
          <ConfirmButton action="Remove" name={nameOf(m)} what="Deletes their account at once, and the invites they sent that nobody used. The clusters they connected stay." onConfirm={() => remove(m)} disabled={busy === m.id} />
        </div>
      )),
    },
  ];

  return (
    <FleetTable
      title="Members" name="members" clusters={NONE} list={{ ...page, error: members.error, reload: members.reload }} columns={columns} rowKey={(m) => m.id} sort={sort} onSort={onSort}
      note="The people in your organization, what each of them may do, and with which clusters. Suspend keeps somebody out until you let them back in; Remove deletes their account." who={WHO.admins}
      empty="No members." expected={3}
      above={(
        <>
        {choosing && (
          <MemberClustersForm
            key={choosing.id} url={urlOf(choosing)} name={nameOf(choosing)} access={choosing} clusters={clusters} onCancel={() => setChoosing(null)}
            onSaved={async () => {
              triggerToast?.(`The clusters ${choosing.email} sees were changed.`, 'success');
              await members.reload();
              setChoosing(null);
            }}
          />
        )}
        <details className="zq-inc-more">
          <summary>What each role may do</summary>
          <ul className="zq-roles">
            <li><strong>{ROLE_NAMES.viewer}</strong>: sees everything but the admin settings.</li>
            <li><strong>{ROLE_NAMES.operator}</strong>: also connects clusters, and runs and approves fixes.</li>
            <li><strong>{ROLE_NAMES.admin}</strong>: also manages the organization: people, sign-in, rules, AI and data.</li>
          </ul>
          <p>A viewer or an operator can be limited to chosen clusters. Everything they see is then only about those, and they can’t connect another one.</p>
          <p>Somebody in a team has what the team gives: change the team, or who is in it.</p>
        </details>
        </>
      )}
    >
      {actions}
    </FleetTable>
  );
}
