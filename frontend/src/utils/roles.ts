/** The server decides what someone may do; this only leaves out what it would refuse. */
const LEVELS: Record<string, number> = { viewer: 0, operator: 1, admin: 2 };

export const hasRole = (user: { role?: string } | null | undefined, role: 'operator' | 'admin'): boolean =>
  (LEVELS[(user?.role || '').toLowerCase()] ?? 0) >= LEVELS[role];

/** An admin chose which clusters they see: every list, count and report then holds only those. */
export type Limited = { role?: string; limited_to_clusters?: boolean; operator_clusters?: string[] | null } | null | undefined;
export const LIMITED = 'You see only the clusters an admin of your organization chose for you.';
/** Whether they may change this cluster: their teams can make somebody an operator of some clusters, and a viewer of others. */
export const canOperate = (user: Limited, clusterId: string): boolean => hasRole(user, 'operator') && (user?.operator_clusters?.includes(clusterId) ?? true);
/** Somebody limited to chosen clusters can't add one. */
export const canConnectClusters = (user: Limited): boolean => hasRole(user, 'operator') && !user?.limited_to_clusters && !user?.operator_clusters;

export type Role = 'viewer' | 'operator' | 'admin';

/** Every role by its name, the one that may do least first. */
export const ROLE_NAMES: Record<Role, string> = { viewer: 'Viewer', operator: 'Operator', admin: 'Admin' };
