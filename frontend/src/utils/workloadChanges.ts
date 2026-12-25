import type { WorkloadChange } from '../types/api';
import { sortRows } from './sortRows';
import type { SortValue } from './sortRows';

const KINDS: Record<string, string> = {
  image_update: 'New image',
  deployment_revision: 'New rollout',
  revision_bump: 'New rollout',
  configmap_update: 'ConfigMap changed',
  configmap_diff: 'ConfigMap changed',
  spec_template_update: 'Pod settings changed',
};

/** What changed, in plain words. Integrations can record kinds of their own. */
export function changeKind({ change_type: type }: Pick<WorkloadChange, 'change_type'>): string {
  const words = (type || '').replace(/_/g, ' ').trim();
  return KINDS[type] || (words && words !== 'custom' ? words[0].toUpperCase() + words.slice(1) : 'Other change');
}

const SORT_BY: Record<string, (change: WorkloadChange) => SortValue> = {
  when: (c) => Date.parse(c.ts) || null,
  workload: (c) => c.pod_name || null,
  namespace: (c) => c.namespace || null,
  kind: changeKind,
};

/** Sorted by one column; equal ones keep the server's order, the latest first. */
export const sortChanges = (changes: WorkloadChange[], key: string, desc: boolean): WorkloadChange[] =>
  sortRows(changes, SORT_BY[key] || SORT_BY.when, desc);
