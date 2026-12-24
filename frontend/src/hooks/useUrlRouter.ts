import { useEffect, useCallback, useRef } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import type { ClusterOverview, TabId } from '../types/api';

export const VALID_TABS: ReadonlySet<string> = new Set<TabId>([
  'overview',
  'showcase',
  'clusters',
  'gitops',
  'reports',
  'incidents',
  'approvals',
  'runbooks',
  'pods',
  'nodes',
  'namespaces',
  'resources',
  'alerts',
  'faq',
  'audit',
  'organization',
  'settings',
]);

type IdentifiableCluster = {
  cluster_id?: string;
  id?: string;
};

const TRANSIENT_OIDC_PARAMS = ['code', 'state', 'error', 'error_description', 'session_state', 'iss'];

function stripOidcParams(params: URLSearchParams): void {
  for (const key of TRANSIENT_OIDC_PARAMS) {
    params.delete(key);
  }
}

function getClusterIdentifier(cluster: IdentifiableCluster | null | undefined): string | null {
  return cluster?.cluster_id || cluster?.id || null;
}

/**
 * Resolve the active tab from a react-router location pathname or ?tab= query param.
 */
export function resolveTabFromLocation(pathname: string, searchParams: URLSearchParams): TabId {
  const pathSegment = (pathname || '/').replace(/^\/+|\/+$/g, '').split('/')[0];
  if (pathSegment && VALID_TABS.has(pathSegment)) {
    return pathSegment as TabId;
  }
  const queryTab = searchParams.get('tab');
  if (queryTab && VALID_TABS.has(queryTab)) {
    return queryTab as TabId;
  }
  return 'overview';
}

export interface UseUrlRouterParams<TCluster extends IdentifiableCluster = ClusterOverview> {
  activeTab: string;
  setActiveTab: (tab: string) => void;
  selectedCluster: TCluster | null;
  setSelectedCluster: (cluster: TCluster | null) => void;
  clusters: TCluster[];
}

/**
 * React Router-backed URL synchronization for active tab and selected cluster.
 */
export function useUrlRouter<TCluster extends IdentifiableCluster = ClusterOverview>({
  activeTab,
  setActiveTab,
  selectedCluster,
  setSelectedCluster,
  clusters,
}: UseUrlRouterParams<TCluster>): { navigateToTab: (tab: string, clusterId?: string | null) => void } {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  useEffect(() => {
    const resolvedTab = resolveTabFromLocation(location.pathname, searchParams);
    if (resolvedTab !== activeTab) {
      setActiveTab(resolvedTab);
    }

    const urlCluster = searchParams.get('cluster');
    const selectedId = getClusterIdentifier(selectedCluster);
    if (urlCluster && clusters.length > 0 && selectedId !== urlCluster) {
      const match = clusters.find((c) => getClusterIdentifier(c) === urlCluster);
      if (match) setSelectedCluster(match);
    } else if (!urlCluster && selectedCluster) {
      setSelectedCluster(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.search, clusters]);

  const navigateToTab = useCallback(
    (tab: string, clusterId: string | null = getClusterIdentifier(selectedCluster)) => {
      const nextTab = VALID_TABS.has(tab) ? tab : 'overview';
      setActiveTab(nextTab);
      const nextParams = new URLSearchParams(searchParams);
      nextParams.delete('tab');
      nextParams.delete('incident'); // names the open incident on the Incidents page: another page isn't about it
      stripOidcParams(nextParams);
      if (clusterId) {
        nextParams.set('cluster', clusterId);
      } else {
        nextParams.delete('cluster');
      }
      const nextSearch = nextParams.toString();
      const nextPath = nextTab === 'overview' ? '/' : `/${nextTab}`;
      navigate(`${nextPath}${nextSearch ? `?${nextSearch}` : ''}`, { replace: false });
    },
    [navigate, searchParams, selectedCluster, setActiveTab]
  );

  // Writes the selection into the URL when the selection changes, and only then. On mount the URL is the source of
  // truth: nothing is selected yet, and the effect above selects the cluster a link names; writing the still empty
  // selection back would drop ?cluster= from the link. Comparing with the last selection (not a "first run" flag)
  // also holds when StrictMode runs the effect twice on mount.
  const lastSelectionRef = useRef(selectedCluster);
  useEffect(() => {
    if (lastSelectionRef.current === selectedCluster) return;
    lastSelectionRef.current = selectedCluster;
    if (location.pathname === '/auth/oidc/callback' || location.pathname === '/auth/saml/callback') return;
    const currentCluster = searchParams.get('cluster') || null;
    const nextCluster = getClusterIdentifier(selectedCluster);
    if (currentCluster === nextCluster) return;
    if (!nextCluster && currentCluster && clusters.length === 0) return;

    const nextParams = new URLSearchParams(searchParams);
    stripOidcParams(nextParams);
    if (nextCluster) {
      nextParams.set('cluster', nextCluster);
    } else {
      nextParams.delete('cluster');
    }
    const nextSearch = nextParams.toString();
    navigate(`${location.pathname}${nextSearch ? `?${nextSearch}` : ''}`, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedCluster]);

  return { navigateToTab };
}
