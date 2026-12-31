import type { FleetCluster } from '../hooks/useClusters';
import { idOf } from './attention';
import type { AttentionRow } from './attention';
import { clusterState } from './clusterState';
import { count } from './words';

export interface Headline {
  title: string;
  /** What to know beside it. */
  lead: string;
  /** Everything loaded, everything reported, and nothing is wrong. */
  calm: boolean;
}

const SILENT_TITLES: Record<string, string> = {
  'Stopped reporting': 'stopped reporting',
  'Hasn’t reported yet': 'hasn’t reported yet',
  'Report overdue': 'is late with its report',
  'No recent report': 'hasn’t reported recently',
};

function listed(names: string[]): string {
  if (names.length > 3) return `${names.slice(0, 2).join(', ')} and ${names.length - 2} more`;
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0];
}

/** Where the problems are, and that the other clusters are well when they are. */
function whereOf(problems: AttentionRow[], clusters: FleetCluster[]): string {
  const ids = new Set(problems.map((row) => row.clusterId));
  const affected = clusters.filter((c) => ids.has(idOf(c)));
  const others = clusters.filter((c) => !ids.has(idOf(c)));
  if (affected.length === 0) return '';
  if (affected.length === 1) return `On ${affected[0].name}.${wellSaid(others)}`;
  return others.length === 0 ? `On all ${clusters.length} of your clusters.` : `On ${affected.length} of your ${clusters.length} clusters.${wellSaid(others)}`;
}

function wellSaid(others: FleetCluster[]): string {
  if (others.length === 0 || others.some((c) => clusterState(c).health !== 'healthy')) return '';
  return others.length === 1 ? ' The other one is healthy.' : ` The other ${others.length} are healthy.`;
}

export interface HeadlineFacts {
  rows: AttentionRow[];
  /** Open incidents that aren't in `rows`: a large fleet has more than were loaded. */
  notLoaded: number;
  /** A list couldn't be loaded, or the clusters couldn't be loaded again: there may be more than is known. */
  unsure: boolean;
  /** The clusters that match the search. */
  clusters: FleetCluster[];
  search: string;
}

/** The answer to "is something wrong?". It says that nothing is only when that is known. */
export function overviewHeadline({ rows, notLoaded, unsure, clusters, search }: HeadlineFacts): Headline {
  const problems = rows.filter((row) => row.level !== null);
  const total = problems.length + notLoaded;
  const matching = search ? `Only what matches “${search}”.` : '';
  if (total > 0 && notLoaded === 0 && !unsure && rows.every((row) => row.silent)) {
    const more = total === 1 ? 'Until it reports, new problems in it aren’t known.' : `${listed(rows.map((row) => row.where))}. Until they report, new problems in them aren’t known.`;
    return {
      title: total === 1 ? `${rows[0].where} ${SILENT_TITLES[rows[0].title]}` : `${total} clusters aren’t reporting`,
      lead: [more, matching].filter(Boolean).join(' '), calm: false,
    };
  }
  if (total > 0) {
    const sure = !unsure && notLoaded === 0 && !search;
    return { title: `${unsure ? 'At least ' : ''}${count(total, 'problem', 'problems')} ${total === 1 ? 'needs' : 'need'} you`, lead: sure ? whereOf(problems, clusters) : matching, calm: false };
  }
  if (rows.length > 0) return { title: `${count(rows.length, 'fix', 'fixes')} ${rows.length === 1 ? 'waits' : 'wait'} for approval`, lead: matching, calm: false };
  if (unsure) return { title: 'Can’t tell if something needs you', lead: '', calm: false };
  if (search) return { title: `Nothing here matches “${search}”`, lead: '', calm: false };
  return {
    title: 'Nothing needs you now',
    lead: clusters.length > 1 ? `All ${clusters.length} clusters are healthy.` : 'Nothing is failing, no incident is open and no fix waits for approval.',
    calm: true,
  };
}
