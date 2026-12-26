/** The server decides what someone may do; this only leaves out what it would refuse. */
const LEVELS: Record<string, number> = { viewer: 0, operator: 1, admin: 2 };

export const hasRole = (user: { role?: string } | null | undefined, role: 'operator' | 'admin'): boolean =>
  (LEVELS[(user?.role || '').toLowerCase()] ?? 0) >= LEVELS[role];
