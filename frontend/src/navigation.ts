import {
  Coins, LayoutGrid, Orbit, Server, AlertOctagon, Layers, Box, Cpu, Bell, Settings, Gauge, ShieldCheck, GitBranch, FileText,
  HelpCircle, CheckSquare, Users, BookOpen, SlidersHorizontal, Bot, Database, KeyRound, Package, HardDrive,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { TabId } from './types/api';
import { hasRole } from './utils/roles';

export interface NavItem {
  id: TabId;
  /** The header title, and the name of its tab when its menu entry has several pages. */
  title: string;
  /** Other words the command palette finds the page by. */
  keywords: string;
  /** The header's search narrows down what the page shows. */
  searchable?: boolean;
  /** G and this key open it: the main pages have one. */
  goKey?: string;
  icon: LucideIcon;
  /** Offered only to an admin, or to an admin who runs this server. Its address says so to everybody else. */
  needs?: 'admin' | 'server';
}

/** Who looks at the menu. */
export type Visitor = { role?: string; can_invite_organizations?: boolean } | null | undefined;

/** Somebody who runs this server (OPERATOR_EMAILS), while they are an admin of their own organization. */
export const runsServer = (user: Visitor): boolean => hasRole(user, 'admin') && user?.can_invite_organizations === true;

export interface NavEntry {
  title: string;
  /** The first page is what the entry opens. An entry with several pages shows them as tabs above the page. */
  pages: NavItem[];
  /** Below a line: what is about ZELQORA itself, not about the clusters. */
  apart?: boolean;
}

/** The menu: what somebody comes to do, not every page there is. Each page is under exactly one entry. */
export const NAV_MENU: NavEntry[] = [
  { title: 'Overview', pages: [{ id: 'overview', title: 'Overview', keywords: 'fleet home start attention', searchable: true, goKey: 'o', icon: LayoutGrid }] },
  { title: 'Incidents', pages: [{ id: 'incidents', title: 'Incidents', keywords: 'outage crash failing history', searchable: true, goKey: 'i', icon: AlertOctagon }] },
  { title: 'Approvals', pages: [{ id: 'approvals', title: 'Approvals', keywords: 'approve reject fixes waiting decision', goKey: 'a', icon: CheckSquare }] },
  {
    title: 'Clusters',
    pages: [
      { id: 'clusters', title: 'Clusters', keywords: 'connect remove kubernetes', searchable: true, goKey: 'c', icon: Server },
      { id: 'nodes', title: 'Nodes', keywords: 'machines cpu memory', searchable: true, goKey: 'n', icon: Cpu },
      { id: 'pods', title: 'Pods', keywords: 'failing crash restart', searchable: true, goKey: 'p', icon: Box },
      { id: 'namespaces', title: 'Namespaces', keywords: 'teams usage', searchable: true, icon: Layers },
      { id: 'resources', title: 'Resources', keywords: 'cpu memory capacity deployments', icon: Gauge },
      { id: 'showcase', title: '3D View', keywords: 'three dimensions map', searchable: true, icon: Orbit },
    ],
  },
  {
    title: 'Automation',
    pages: [
      { id: 'rules', title: 'Rules', keywords: 'automation policy automatic allowed fixes ask first without asking limits', icon: SlidersHorizontal },
      { id: 'runbooks', title: 'Runbooks', keywords: 'automation own fix steps restart scale', goKey: 'r', icon: BookOpen },
    ],
  },
  {
    title: 'Changes',
    pages: [
      { id: 'gitops', title: 'GitOps Drift', keywords: 'changes git repository branch argo flux manifests', goKey: 'd', icon: GitBranch },
      { id: 'audit', title: 'Audit Log', keywords: 'changes history who changed siem splunk', icon: ShieldCheck },
    ],
  },
  {
    title: 'Costs',
    pages: [
      { id: 'costs', title: 'Costs', keywords: 'idle unused waste prices money savings', icon: Coins },
      { id: 'reports', title: 'Reports', keywords: 'recovery time incident-free fixes compare download', icon: FileText },
    ],
  },
  {
    title: 'Settings',
    apart: true,
    pages: [
      { id: 'settings', title: 'Your account', keywords: 'settings password two-factor mfa organization id version', icon: Settings },
      { id: 'organization', title: 'People', keywords: 'organization users members invite roles suspend', icon: Users, needs: 'admin' },
      { id: 'sign-in', title: 'Sign-in', keywords: 'single sign-on sso oidc saml scim groups roles require two-factor mfa', icon: KeyRound, needs: 'admin' },
      { id: 'alerts', title: 'Alerts', keywords: 'slack teams discord email webhook pagerduty notifications sound', icon: Bell },
      { id: 'ai', title: 'AI and data sources', keywords: 'ai key model claude openai prometheus loki', icon: Bot, needs: 'admin' },
      { id: 'plan', title: 'Plan', keywords: 'limits places clusters nodes users', icon: Package, needs: 'admin' },
      { id: 'data', title: 'Your data', keywords: 'api key keys script retention export import download delete organization remove all clusters', icon: Database },
      { id: 'server', title: 'This server', keywords: 'new customers operator problems encryption key', icon: HardDrive, needs: 'server' },
    ],
  },
  { title: 'Help', pages: [{ id: 'faq', title: 'Help', keywords: 'faq security questions answers setup guide tour shortcuts', icon: HelpCircle }] },
];

export const NAV_ITEMS = NAV_MENU.flatMap((entry) => entry.pages);

/** A page (the overview for an unknown id). */
const pageOf = (tabId: string): NavItem => NAV_ITEMS.find((item) => item.id === tabId) || NAV_ITEMS[0];

/** The menu entry a page is under. */
export const entryOf = (tabId: string): NavEntry => NAV_MENU.find(({ pages }) => pages.includes(pageOf(tabId))) || NAV_MENU[0];

/** Whether the tabs and the command palette offer a page to somebody. */
export const isOffered = ({ needs }: NavItem, user: Visitor): boolean => !needs || (needs === 'admin' ? hasRole(user, 'admin') : runsServer(user));

/** The header title of a page. */
export const pageTitle = (tabId: string): string => pageOf(tabId).title;

/** Whether the header's search narrows down what a page shows. */
export const isSearchable = (tabId: string): boolean => Boolean(pageOf(tabId).searchable);

/** The URL path of a page. */
export function pagePath(tabId: string): string {
  return tabId === 'overview' ? '/' : `/${tabId}`;
}
