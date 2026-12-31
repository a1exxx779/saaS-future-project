import type { TabId } from '../types/api';

/** The app's pages, by the first part of their address. */
export const VALID_TABS: ReadonlySet<string> = new Set<TabId>([
  'overview',
  'showcase',
  'clusters',
  'gitops',
  'costs',
  'reports',
  'incidents',
  'approvals',
  'rules',
  'runbooks',
  'pods',
  'nodes',
  'namespaces',
  'resources',
  'alerts',
  'faq',
  'audit',
  'organization',
  'sign-in',
  'ai',
  'plan',
  'data',
  'server',
  'settings',
]);
