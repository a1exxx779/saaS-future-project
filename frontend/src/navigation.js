import {
  LayoutGrid, Orbit, Server, AlertOctagon, Layers, Box, Cpu, Bell, Settings, Gauge, ShieldCheck, GitBranch, FileText,
  HelpCircle, CheckSquare, Users, BookOpen,
} from 'lucide-react';

/**
 * The app's pages as the menu shows them: a few groups, the pages used most first. `title` is the menu entry and the
 * header title; `label` replaces it in the menu.
 */
export const NAV_GROUPS = [
  {
    name: 'Operate',
    items: [
      { id: 'overview', title: 'Fleet Overview', label: 'Overview', icon: LayoutGrid },
      { id: 'incidents', title: 'Incidents', icon: AlertOctagon },
      { id: 'approvals', title: 'Approvals', icon: CheckSquare },
      { id: 'runbooks', title: 'Runbooks', icon: BookOpen },
      { id: 'alerts', title: 'Alerts', icon: Bell },
    ],
  },
  {
    name: 'Fleet',
    items: [
      { id: 'clusters', title: 'Clusters', icon: Server },
      { id: 'nodes', title: 'Nodes', icon: Cpu },
      { id: 'pods', title: 'Pods', icon: Box },
      { id: 'namespaces', title: 'Namespaces', icon: Layers },
      { id: 'resources', title: 'Resources', icon: Gauge },
      { id: 'showcase', title: '3D Showcase', icon: Orbit },
    ],
  },
  {
    name: 'Changes and cost',
    items: [
      { id: 'gitops', title: 'GitOps Drift', icon: GitBranch },
      { id: 'reports', title: 'Reports', icon: FileText },
    ],
  },
  {
    name: 'Manage',
    items: [
      { id: 'organization', title: 'Organization', icon: Users },
      { id: 'audit', title: 'Audit Log', icon: ShieldCheck },
      { id: 'settings', title: 'Settings', icon: Settings },
      { id: 'faq', title: 'FAQ & Security', icon: HelpCircle },
    ],
  },
];

export const NAV_ITEMS = NAV_GROUPS.flatMap((group) => group.items);

/** The header title of a page (the overview's for an unknown id). */
export function pageTitle(tabId) {
  return (NAV_ITEMS.find((item) => item.id === tabId) || NAV_ITEMS[0]).title;
}

/** The URL path of a page. */
export function pagePath(tabId) {
  return tabId === 'overview' ? '/' : `/${tabId}`;
}
