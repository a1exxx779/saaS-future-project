import type { FleetCluster } from '../hooks/useClusters';
import type { AccessChange } from '../types/api';
import { clustersText } from '../utils/clusterAccess';
import { ROLE_NAMES } from '../utils/roles';

export interface AccessChangesProps {
  plan: AccessChange;
  /** Who is signed in. */
  userId?: string;
  /** To name the clusters. */
  clusters: FleetCluster[];
  /** Said when nobody's access changes. */
  none: string;
}

export const people = (count: number) => (count === 1 ? '1 person' : `${count} people`);

/** "Viewer to Operator. Clusters: All to prod-eu", or what stays and what changes of it. */
function difference({ from, to, clusters_from: before, clusters_to: after }: AccessChange['changes'][number], clusters: FleetCluster[]): string {
  const role = from === to ? ROLE_NAMES[to] : `${ROLE_NAMES[from]} to ${ROLE_NAMES[to]}`;
  const [was, is] = [before, after].map((access) => clustersText(access ?? {}, clusters));
  return was === is ? role : `${role}. Clusters, before: ${was}. After: ${is}`;
}

/** Whose access a choice changes, before it is made. */
export default function AccessChanges({ plan, userId, clusters, none }: AccessChangesProps) {
  const more = plan.changed - plan.changes.length;
  const own = plan.changes.find((c) => c.user_id === userId);
  return (
    <>
      {plan.changed > 0 ? (
        <>
          <p>This changes what {people(plan.changed)} may do:</p>
          <ul>
            {plan.changes.map((c) => <li key={c.user_id}>{c.email}{c.user_id === userId && ' (you)'}: {difference(c, clusters)}</li>)}
            {more > 0 && <li>and {more} more</li>}
          </ul>
        </>
      ) : plan.released === 0 && <p>{none}</p>}
      {plan.released > 0 && <p>{people(plan.released)} will keep the role and clusters they have. You change them by hand again, under People.</p>}
      {own && own.to !== 'admin' && <p className="zq-form-warning">You would no longer be an admin, and this page would close for you.</p>}
    </>
  );
}
