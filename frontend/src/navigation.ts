import {
  LayoutGrid, Orbit, Server, AlertOctagon, Layers, Box, Cpu, Bell, Settings, Gauge, ShieldCheck, GitBranch, FileText,
  HelpCircle, CheckSquare, Users, BookOpen,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { TabId } from './types/api';

export interface NavItem {
  id: TabId;
  /** The menu entry and the header title. */
  title: string;
  /** Other words the command palette finds the page by. */
  keywords: string;
  /** The header's search narrows down what the page shows. */
  searchable?: boolean;
  /** G and this key open it: the main pages have one. */
  goKey?: string;
  icon: LucideIcon;
}

/** The app's pages as the menu shows them: a few groups, the pages used most first. */
export const NAV_GROUPS: { name: string; items: NavItem[] }[] = [
  {
    name: 'Operate',
    items: [
      { id: 'overview', title: 'Overview', keywords: 'fleet home start attention', searchable: true, goKey: 'o', icon: LayoutGrid },
      { id: 'incidents', title: 'Incidents', keywords: 'outage crash failing history', searchable: true, goKey: 'i', icon: AlertOctagon },
      { id: 'approvals', title: 'Approvals', keywords: 'approve reject fixes policy automatic', goKey: 'a', icon: CheckSquare },
      { id: 'runbooks', title: 'Runbooks', keywords: 'fix steps restart scale', goKey: 'r', icon: BookOpen },
      { id: 'alerts', title: 'Alerts', keywords: 'slack teams discord email webhook pagerduty notifications sound', icon: Bell },
    ],
  },
  {
    name: 'Fleet',
    items: [
      { id: 'clusters', title: 'Clusters', keywords: 'connect remove kubernetes', searchable: true, goKey: 'c', icon: Server },
      { id: 'nodes', title: 'Nodes', keywords: 'machines cpu memory', searchable: true, goKey: 'n', icon: Cpu },
      { id: 'pods', title: 'Pods', keywords: 'failing crash restart', searchable: true, goKey: 'p', icon: Box },
      { id: 'namespaces', title: 'Namespaces', keywords: 'teams usage', searchable: true, icon: Layers },
      { id: 'resources', title: 'Resources', keywords: 'cpu memory capacity deployments', icon: Gauge },
      { id: 'showcase', title: '3D View', keywords: 'three dimensions map', searchable: true, icon: Orbit },
    ],
  },
  {
    name: 'Changes and cost',
    items: [
      { id: 'gitops', title: 'GitOps Drift', keywords: 'git repository branch argo flux manifests', goKey: 'd', icon: GitBranch },
      { id: 'reports', title: 'Reports', keywords: 'idle costs prices money recovery', icon: FileText },
    ],
  },
  {
    name: 'Manage',
    items: [
      { id: 'organization', title: 'Organization', keywords: 'users members invite roles groups sso saml scim plan export import', icon: Users },
      { id: 'audit', title: 'Audit Log', keywords: 'history who changed siem splunk', icon: ShieldCheck },
      { id: 'settings', title: 'Settings', keywords: 'password two-factor mfa ai key prometheus loki retention', icon: Settings },
      { id: 'faq', title: 'FAQ & Security', keywords: 'help questions answers', icon: HelpCircle },
    ],
  },
];

export const NAV_ITEMS = NAV_GROUPS.flatMap((group) => group.items);

/** A page (the overview for an unknown id). */
const pageOf = (tabId: string): NavItem => NAV_ITEMS.find((item) => item.id === tabId) || NAV_ITEMS[0];

/** The header title of a page. */
export const pageTitle = (tabId: string): string => pageOf(tabId).title;

/** Whether the header's search narrows down what a page shows. */
export const isSearchable = (tabId: string): boolean => Boolean(pageOf(tabId).searchable);

/** The URL path of a page. */
export function pagePath(tabId: string): string {
  return tabId === 'overview' ? '/' : `/${tabId}`;
}
