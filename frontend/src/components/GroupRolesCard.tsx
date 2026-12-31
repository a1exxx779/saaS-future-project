import { useEffect, useId, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import type { Answer } from '../hooks/useAnswer';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import type { GroupRoleChange, IdpGroup, OrgGroups } from '../types/api';
import { messageOf } from '../utils/incidents';
import { ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import { WHO } from './PagePanel';

export const GROUPS = '/api/v1/org/groups';
const NONE: FleetCluster[] = [];
const ROLES = Object.keys(ROLE_NAMES) as Role[];
/** What the choice for no role is worth in the select. */
const NO_ROLE = '';
const SORT_BY: Record<string, (g: IdpGroup) => SortValue> = {
  name: (g) => g.name, members: (g) => g.members, role: (g) => (g.role ? ROLES.indexOf(g.role) : -1),
};

const people = (count: number) => (count === 1 ? '1 person' : `${count} people`);
const urlOf = (g: IdpGroup) => `${GROUPS}/${encodeURIComponent(g.id)}`;

/** Whose role a choice changes, before it is made. */
function Consequences({ plan, userId }: { plan: GroupRoleChange; userId?: string }) {
  const more = plan.changed - plan.changes.length;
  const own = plan.changes.find((c) => c.user_id === userId);
  return (
    <>
      {plan.changed > 0 ? (
        <>
          <p>This changes the role of {people(plan.changed)}:</p>
          <ul>
            {plan.changes.map((c) => (
              <li key={c.user_id}>{c.email}{c.user_id === userId && ' (you)'}: {ROLE_NAMES[c.from]} to {ROLE_NAMES[c.to]}</li>
            ))}
            {more > 0 && <li>and {more} more</li>}
          </ul>
        </>
      ) : plan.role && <p>Nobody’s role changes now. Whoever joins the group gets this one.</p>}
      {plan.released > 0 && <p>{people(plan.released)} will keep the role they have. You change it by hand again, under People.</p>}
      {!plan.role && plan.changed === 0 && plan.released === 0 && <p>Nobody’s role changes.</p>}
      {own && own.to !== 'admin' && <p className="zq-form-warning">You would no longer be an admin, and this page would close for you.</p>}
      {plan.role === 'admin' && <p className="zq-form-warning">Whoever manages this group in your identity provider then decides who is an admin here.</p>}
    </>
  );
}

interface RoleChoiceProps {
  group: IdpGroup;
  userId?: string;
  /** After the role was saved, with what it changed. */
  onSaved: (group: IdpGroup, done: GroupRoleChange) => Promise<void>;
}

/** The role a group gives. Choosing another one first says whose role that changes. */
function RoleChoice({ group, userId, onSaved }: RoleChoiceProps) {
  const id = useId();
  const saved = group.role ?? NO_ROLE;
  const [choice, setChoice] = useState<string>(saved);
  const [plan, setPlan] = useState<GroupRoleChange | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const select = useRef<HTMLSelectElement>(null);
  const asked = useRef(0);
  // The button that was pressed goes away: the keyboard returns to the select, once it can be used again.
  const back = useRef(false);
  useEffect(() => {
    if (busy || !back.current) return;
    back.current = false;
    select.current?.focus();
  }, [busy]);
  const cancel = (why = '') => {
    asked.current += 1;
    setChoice(saved);
    setPlan(null);
    setError(why);
  };
  // Changed by somebody else, or saved: what was being chosen was about the role before. Not when the card first
  // shows: that would undo a choice made right then.
  const known = useRef(saved);
  useEffect(() => {
    if (known.current === saved) return;
    known.current = saved;
    asked.current += 1;
    setChoice(saved);
    setPlan(null);
  }, [saved]);

  const send = (role: string, preview: boolean) => request<GroupRoleChange>(
    `${urlOf(group)}/role`, 'Could not change the role of the group.', 'PUT', { role: role || null, preview },
  );
  const choose = async (role: string) => {
    cancel();
    if (role === saved) return;
    setChoice(role);
    const mine = asked.current;
    try {
      const answer = await send(role, true);
      if (asked.current === mine) setPlan(answer);
    } catch (err) {
      if (asked.current === mine) cancel(messageOf(err));
    }
  };
  const save = async () => {
    setBusy(true);
    try {
      await onSaved(group, await send(choice, false));
    } catch (err) {
      cancel(messageOf(err));
    } finally {
      back.current = true;
      setBusy(false);
    }
  };

  return (
    <div className="zq-group-role">
      <select
        ref={select} aria-label={`Role of the group ${group.name}`} aria-describedby={id} className="form-input zq-role"
        value={choice} disabled={busy} onChange={(e) => choose(e.target.value)}
      >
        <option value={NO_ROLE}>No role</option>
        {ROLES.map((role) => <option key={role} value={role}>{ROLE_NAMES[role]}</option>)}
      </select>
      <div id={id} role="status">
        {choice !== saved && (plan ? <Consequences plan={plan} userId={userId} /> : <p>Checking whose role this changes…</p>)}
      </div>
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      {plan && (
        <div className="zq-row-actions">
          <button type="button" className="btn btn-primary zq-btn-sm" onClick={save} disabled={busy}>
            {choice === NO_ROLE ? 'Take the role off' : `Give the role ${ROLE_NAMES[choice as Role]}`}
          </button>
          <button type="button" className="btn btn-secondary zq-btn-sm" disabled={busy} onClick={() => { cancel(); select.current?.focus(); }}>Cancel</button>
        </div>
      )}
    </div>
  );
}

export interface GroupRolesCardProps {
  userId?: string;
  groups: Answer<Partial<OrgGroups>>;
  triggerToast?: TriggerToast;
  /** Beside the title. */
  actions?: ReactNode;
}

/** The groups the identity provider sends, and what the members of each may do here. */
export default function GroupRolesCard({ userId, groups, triggerToast, actions }: GroupRolesCardProps) {
  const [removing, setRemoving] = useState('');
  const rows = groups.data ? groups.data.groups || [] : null;
  const { sort, onSort, page } = useLocalTable(rows, SORT_BY, { key: 'name', desc: false }, 20);

  const saved = async (group: IdpGroup, done: GroupRoleChange) => {
    const said = done.role ? `${group.name} now gives the role ${ROLE_NAMES[done.role]}.` : `${group.name} no longer gives a role.`;
    triggerToast?.(done.changed ? `${said} ${people(done.changed)} got another role.` : said, 'success');
    await groups.reload();
  };
  const remove = async (group: IdpGroup) => {
    setRemoving(group.id);
    try {
      await request(urlOf(group), 'Could not remove the group.', 'DELETE');
      triggerToast?.(`${group.name} was removed.`, 'success');
      await groups.reload();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setRemoving('');
    }
  };

  const columns: Column<IdpGroup>[] = [
    { key: 'name', title: 'Group', sort: 'asc', className: 'zq-table-mid', cell: (g) => g.name },
    { key: 'members', title: 'Members', sort: 'desc', cell: (g) => g.members },
    { key: 'role', title: 'Role here', sort: 'desc', className: 'zq-table-wide', cell: (g) => <RoleChoice group={g} userId={userId} onSaved={saved} /> },
    {
      key: 'actions', title: 'Actions', cell: (g) => (g.role ? <span className="zq-inc-muted">None while it gives a role</span> : (
        <div className="zq-row-actions"><ConfirmButton action="Remove" name={`the group ${g.name}`} what="Takes the group off this list. It gives no role, so nobody’s role changes." onConfirm={() => remove(g)} disabled={removing === g.id} /></div>
      )),
    },
  ];

  const lowest = ROLE_NAMES[groups.data?.default_role ?? 'viewer'];
  return (
    <FleetTable
      title="Groups and roles" name="groups" clusters={NONE} list={{ ...page, error: groups.error, reload: groups.reload }} columns={columns} rowKey={(g) => g.id} sort={sort} onSort={onSort} expected={2}
      note="Gives everybody in a group of your identity provider the role you choose for that group." who={WHO.admins}
      empty="No groups yet. They appear once your identity provider sends them: turn on group provisioning there (Okta calls it Push Groups)."
      above={(
        <details className="zq-inc-more">
          <summary>How roles from groups work</summary>
          <ul className="zq-roles">
            <li>Somebody in several groups gets the highest of their roles.</li>
            <li>Somebody who leaves gets the role {lowest}, or keeps a lower one.</li>
            <li>Everybody else’s role stays yours to choose, under People.</li>
          </ul>
        </details>
      )}
    >
      {actions}
    </FleetTable>
  );
}
