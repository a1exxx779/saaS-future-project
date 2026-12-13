import {
  LayoutGrid, Orbit, Server, AlertOctagon, Layers, Cpu, Bell, Settings, Activity, ShieldCheck, GitBranch, FileText,
  HelpCircle, CheckSquare, Users, BookOpen,
} from 'lucide-react';

// The app's pages, in sidebar order: `label` is the sidebar entry, `title` the header title on that page.
export const NAV_ITEMS = [
  { id: 'overview', label: 'OVERVIEW', title: 'Fleet Overview', icon: LayoutGrid },
  { id: 'showcase', label: '3D SHOWCASE', title: '3D Showcase', icon: Orbit },
  { id: 'clusters', label: 'CLUSTERS', title: 'Clusters', icon: Server },
  { id: 'gitops', label: 'GITOPS DRIFT', title: 'GitOps Drift', icon: GitBranch },
  { id: 'reports', label: 'REPORTS', title: 'Reports', icon: FileText },
  { id: 'incidents', label: 'INCIDENTS', title: 'Incidents', icon: AlertOctagon },
  { id: 'approvals', label: 'APPROVALS', title: 'Approvals', icon: CheckSquare },
  { id: 'runbooks', label: 'RUNBOOKS', title: 'Runbooks', icon: BookOpen },
  { id: 'pods', label: 'PODS', title: 'Pods', icon: Layers },
  { id: 'nodes', label: 'NODES', title: 'Nodes', icon: Cpu },
  { id: 'namespaces', label: 'NAMESPACES', title: 'Namespaces', icon: Layers },
  { id: 'resources', label: 'RESOURCES', title: 'Resources', icon: Activity },
  { id: 'alerts', label: 'ALERTS', title: 'Alerts', icon: Bell },
  { id: 'faq', label: 'FAQ & SECURITY', title: 'FAQ & Security', icon: HelpCircle },
  { id: 'audit', label: 'AUDIT LOG', title: 'Audit Log', icon: ShieldCheck },
  { id: 'organization', label: 'ORGANIZATION', title: 'Organization', icon: Users },
  { id: 'settings', label: 'SETTINGS', title: 'Settings', icon: Settings },
];

/** The header title of a page (the overview's for an unknown id). */
export function pageTitle(tabId) {
  return (NAV_ITEMS.find((item) => item.id === tabId) || NAV_ITEMS[0]).title;
}
