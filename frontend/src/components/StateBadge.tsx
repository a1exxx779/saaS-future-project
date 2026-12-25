import type { ReactNode } from 'react';
import type { ClusterHealth } from '../utils/clusterHealth';

/** A state in its colour, with the shape that says the same without it. */
export default function StateBadge({ health, children }: { health: ClusterHealth; children: ReactNode }) {
  return <span className={`badge badge-${health}`}><span className={`pulse-dot ${health}`} aria-hidden="true" />{children}</span>;
}
