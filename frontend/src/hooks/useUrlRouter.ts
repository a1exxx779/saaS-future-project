import { useEffect, useCallback, useRef } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import type { ClusterSummary, TabId } from '../types/api';
import { VALID_TABS } from '../utils/tabs';

export { VALID_TABS };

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

export interface UseUrlRouterParams<TCluster extends IdentifiableCluster = ClusterSummary> {
  activeTab: string;
  setActiveTab: (tab: string) => void;
  selectedCluster: TCluster | null;
  setSelectedCluster: (cluster: TCluster | null) => void;
  clusters: TCluster[];
  /** The cluster list was loaded, so a cluster that isn't in it isn't there. */
  loaded?: boolean;
  /** The address the visit began with names a cluster that isn't there. Told once; the address drops it. */
  onClusterMissing?: () => void;
}

/**
 * React Router-backed URL synchronization for active tab and selected cluster.
 */
export function useUrlRouter<TCluster extends IdentifiableCluster = ClusterSummary>({
  activeTab,
  setActiveTab,
  selectedCluster,
  setSelectedCluster,
  clusters,
  loaded = false,
  onClusterMissing,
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

  // A link from an alert may be older than the cluster. Only the first list answers this: later ones also shrink when
  // somebody removes the cluster that is open.
  const linkChecked = useRef(false);
  useEffect(() => {
    if (!loaded) {
      linkChecked.current = false; // signed out: the next session's list answers again
      return;
    }
    if (linkChecked.current) return;
    linkChecked.current = true;
    const urlCluster = searchParams.get('cluster');
    if (!urlCluster || clusters.some((c) => getClusterIdentifier(c) === urlCluster)) return;
    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete('cluster');
    const nextSearch = nextParams.toString();
    navigate(`${location.pathname}${nextSearch ? `?${nextSearch}` : ''}`, { replace: true });
    onClusterMissing?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, clusters]);

  return { navigateToTab };
}
