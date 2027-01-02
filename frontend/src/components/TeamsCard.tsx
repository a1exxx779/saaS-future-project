import { useEffect, useRef, useState } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { request } from '../api/request';
import type { Answer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import type { AccessChange, Team } from '../types/api';
import { CHOOSE_ONE, clustersText, clustersToSend } from '../utils/clusterAccess';
import { ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import { people } from './AccessChanges';
import AccessForm from './AccessForm';
import ClusterChoice from './ClusterChoice';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import type { Member } from './MembersCard';
import { WHO } from './PagePanel';

export interface TeamsCardProps {
  userId?: string;
  teams: Answer<{ teams?: Team[] }>;
  members: Member[];
  clusters: FleetCluster[];
  /** After a change: what the members may do changed with it. */
  onChanged: () => Promise<unknown>;
  triggerToast?: TriggerToast;
}

const TEAMS = '/api/v1/org/teams';
const NONE: FleetCluster[] = [];
const ROLES = Object.keys(ROLE_NAMES) as Role[];
const NAMES_SHOWN = 3;
const NEW = { name: '', role: 'viewer' as Role, all_clusters: true, cluster_ids: [] as string[], member_ids: [] as string[] };
const SORT_BY: Record<string, (t: Team) => SortValue> = {
  name: (t) => t.name, role: (t) => -ROLES.indexOf(t.role), members: (t) => t.member_ids.length,
};
const urlOf = (team: Team | null) => (team ? `${TEAMS}/${encodeURIComponent(team.id)}` : TEAMS);
const nameOf = (m: Member) => m.full_name || m.email;
type Open = { team: Team | null; remove?: boolean; from: string };

interface FormProps extends Pick<TeamsCardProps, 'userId' | 'members' | 'clusters'> {
  team: Team | null;
  onSaved: (said: string, done: AccessChange) => Promise<void>;
  onCancel: () => void;
}

/** A team's name, role, clusters and members. */
function TeamForm({ team, userId, members, clusters, onSaved, onCancel }: FormProps) {
  const [v, setV] = useState(() => (team ? { ...team, role: team.role as Role } : NEW));
  const name = v.name.trim();
  const access = v.role === 'admin' ? NEW : v;
  const body = { name, role: v.role, ...clustersToSend(access), member_ids: v.member_ids };
  const toggle = (id: string) => setV((prev) => ({ ...prev, member_ids: prev.member_ids.includes(id) ? prev.member_ids.filter((m) => m !== id) : [...prev.member_ids, id] }));
  return (
    <AccessForm
      label={team ? `Change ${team.name}` : 'New team'} choice={JSON.stringify(body)} action={team ? 'Save the team' : 'Create the team'} none="Nobody’s access changes." userId={userId} clusters={clusters}
      missing={!name ? 'Give the team a name.' : !access.all_clusters && !access.cluster_ids.length ? CHOOSE_ONE : ''}
      send={(preview) => request<AccessChange>(urlOf(team), 'Could not save the team.', team ? 'PUT' : 'POST', { ...body, preview })}
      onSaved={(done) => onSaved(`${name} was ${team ? 'changed' : 'created'}.`, done)} onCancel={onCancel}
    >
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Name of the team</span>
          <input type="text" className="form-input" maxLength={80} value={v.name} onChange={(e) => setV((prev) => ({ ...prev, name: e.target.value }))} />
        </label>
        <label className="zq-field">
          <span>Role</span>
          <select className="form-input" value={v.role} onChange={(e) => setV((prev) => ({ ...prev, role: e.target.value as Role }))}>
            {ROLES.map((role) => <option key={role} value={role}>{ROLE_NAMES[role]}</option>)}
          </select>
        </label>
      </div>
      {v.role === 'admin' ? <p className="zq-section-note">An admin always sees every cluster.</p>
        : <ClusterChoice all={v.all_clusters} ids={v.cluster_ids} clusters={clusters} onChange={(change) => setV((prev) => ({ ...prev, ...change }))} />}
      <fieldset className="zq-fieldset">
        <legend>Members</legend>
        <div className="zq-check-list">
          {members.map((m) => (
            <label key={m.id} className="zq-check">
              <input type="checkbox" checked={v.member_ids.includes(m.id)} onChange={() => toggle(m.id)} />
              <span>{nameOf(m)}{m.id === userId && ' (you)'}</span>
            </label>
          ))}
        </div>
      </fieldset>
    </AccessForm>
  );
}

/** Teams: several people with the same role and clusters. */
export default function TeamsCard({ userId, teams, members, clusters, onChanged, triggerToast }: TeamsCardProps) {
  const [open, setOpen] = useState<Open | null>(null);
  const from = useRef<string | null>(null);
  useEffect(() => {
    // The form that had the keyboard is gone. So is the button, when it deleted its team.
    if (!open && from.current) (document.getElementById(from.current) ?? document.getElementById('new-team'))?.focus();
    from.current = open && open.from;
  }, [open]);
  const rows = teams.data ? teams.data.teams || [] : null;
  const { sort, onSort, page } = useLocalTable(rows, SORT_BY, { key: 'name', desc: false }, 20);
  const close = () => setOpen(null);
  const saved = async (said: string, done: AccessChange) => {
    triggerToast?.(done.changed ? `${said} It changed what ${people(done.changed)} may do.` : said, 'success');
    await Promise.all([teams.reload(), onChanged()]);
    close();
  };
  const namesIn = (t: Team) => {
    const names = t.member_ids.map((id) => members.find((m) => m.id === id)).filter((m): m is Member => Boolean(m)).map(nameOf).sort((a, b) => a.localeCompare(b));
    const more = t.member_ids.length - Math.min(names.length, NAMES_SHOWN);
    return [...names.slice(0, NAMES_SHOWN), ...(more > 0 ? [names.length ? `${more} more` : people(more)] : [])].join(', ') || 'Nobody yet';
  };

  const columns: Column<Team>[] = [
    { key: 'name', title: 'Team', sort: 'asc', className: 'zq-table-mid', cell: (t) => t.name },
    { key: 'role', title: 'Role', sort: 'asc', cell: (t) => ROLE_NAMES[t.role] },
    { key: 'clusters', title: 'Clusters', cell: (t) => clustersText(t, clusters) },
    { key: 'members', title: 'Members', sort: 'desc', className: 'zq-table-mid', cell: namesIn },
    {
      key: 'actions', title: 'Actions', cell: (t) => (
        <div className="zq-row-actions">
          <button id={`change-${t.id}`} type="button" className="btn btn-secondary zq-btn-sm" aria-label={`Change ${t.name}`} onClick={() => setOpen({ team: t, from: `change-${t.id}` })}><Pencil size={12} aria-hidden="true" /> Change</button>
          <button id={`delete-${t.id}`} type="button" className="btn btn-secondary zq-btn-sm zq-btn-danger" aria-label={`Delete ${t.name}`} onClick={() => setOpen({ team: t, remove: true, from: `delete-${t.id}` })}><Trash2 size={12} aria-hidden="true" /> Delete</button>
        </div>
      ),
    },
  ];

  return (
    <FleetTable
      title="Teams" name="teams" clusters={NONE} list={{ ...page, error: teams.error, reload: teams.reload }} columns={columns} rowKey={(t) => t.id} sort={sort} onSort={onSort} expected={2}
      note="Gives several people the same role and clusters at once, and takes them away when they leave the team." who={WHO.admins}
      empty="No teams yet. Without one, you choose each member’s role and clusters by hand."
      above={(
        <>
          {open && (open.remove && open.team ? (
            <AccessForm
              askNow key={open.from} label={`Delete ${open.team.name}`} choice="" missing="" action="Delete the team" none="Nobody’s access changes." userId={userId} clusters={clusters} onCancel={close}
              send={(preview) => request<AccessChange>(`${urlOf(open.team)}?preview=${preview}`, 'Could not delete the team.', 'DELETE')}
              onSaved={(done) => saved(`${open.team?.name} was deleted.`, done)}
            >
              <p className="zq-section-note">Deletes the team <strong>{open.team.name}</strong>. Its members lose what it gives them. Their accounts stay.</p>
            </AccessForm>
          ) : (
            <TeamForm key={open.from} team={open.team} userId={userId} members={members} clusters={clusters} onSaved={saved} onCancel={close} />
          ))}
          <details className="zq-inc-more">
            <summary>How teams work</summary>
            <ul className="zq-roles">
              <li>The role counts only for the team’s own clusters. Somebody can be an operator of one team’s clusters and only look at another’s.</li>
              <li>While somebody is in a team, their role comes from it. So do their clusters, once one of their teams has chosen clusters.</li>
              <li>Somebody who leaves their last team gets the role new people get, or keeps a lower one. If a team had chosen clusters, they see none until you or a team give them some.</li>
              <li>Groups of your identity provider work the same way. You choose what each gives under Sign-in.</li>
            </ul>
          </details>
        </>
      )}
    >
      <button id="new-team" type="button" className="btn btn-secondary" disabled={!members.length} onClick={() => setOpen({ team: null, from: 'new-team' })}><Plus size={14} aria-hidden="true" /> New team</button>
    </FleetTable>
  );
}
