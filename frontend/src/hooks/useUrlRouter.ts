import { useEffect, useCallback, useRef } from 'react';
import { isSearchable, pagePath } from '../navigation';
import type { ClusterSummary, TabId } from '../types/api';
import { VALID_TABS } from '../utils/tabs';
import { asSearch, useAddressState, VIEW_PARAMS } from './useAddress';
import type { Address } from './useAddress';

export { VALID_TABS };

type IdentifiableCluster = {
  cluster_id?: string;
  id?: string;
};

const TRANSIENT_OIDC_PARAMS = ['code', 'state', 'error', 'error_description', 'session_state', 'iss'];

function stripOidcParams(params: URLSearchParams): void {
  if (!params.has('code') && !params.has('error')) return; // a list's `state` is one of its filters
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

/** An address without its cluster, and without the tab the cluster was open at. */
function withoutCluster(search: string): string {
  const params = new URLSearchParams(search);
  params.delete('cluster');
  params.delete('show');
  return asSearch(params);
}

/**
 * React Router-backed URL synchronization for active tab and selected cluster. Opening a cluster is a step in the
 * browser's history, so Back closes it; closing it takes that step back, so Back doesn't open it again.
 */
export function useUrlRouter<TCluster extends IdentifiableCluster = ClusterSummary>({
  activeTab,
  setActiveTab,
  selectedCluster,
  setSelectedCluster,
  clusters,
  loaded = false,
  onClusterMissing,
}: UseUrlRouterParams<TCluster>): {
  address: Address;
  /** `search`: what the page's list is searched for; without it, what the address says now goes along. */
  navigateToTab: (tab: string, clusterId?: string | null, search?: string) => void;
} {
  const { address, latest, go, goBack } = useAddressState();

  // Writes the selection into the URL when the selection changes, and only then. On mount the URL is the source of
  // truth: nothing is selected yet, and the effect below selects the cluster a link names; writing the still empty
  // selection back would drop ?cluster= from the link. Comparing with the last selection (not a "first run" flag)
  // also holds when StrictMode runs the effect twice on mount. It comes before the effect that reads the URL: a list
  // that arrives together with the selection would undo it otherwise.
  const lastSelectionRef = useRef(selectedCluster);
  useEffect(() => {
    if (lastSelectionRef.current === selectedCluster) return;
    lastSelectionRef.current = selectedCluster;
    const { pathname, search, state } = latest.current;
    if (pathname === '/auth/oidc/callback' || pathname === '/auth/saml/callback') return;
    const nextParams = new URLSearchParams(search);
    const currentCluster = nextParams.get('cluster') || null;
    const nextCluster = getClusterIdentifier(selectedCluster);
    if (currentCluster === nextCluster) return;
    if (!nextCluster && currentCluster && clusters.length === 0) return;

    stripOidcParams(nextParams);
    const closed = withoutCluster(asSearch(nextParams));
    if (nextCluster) {
      const opened = new URLSearchParams(closed);
      opened.set('cluster', nextCluster);
      // `under`: the address of the step before this one, which shows the page without the cluster.
      if (currentCluster) go({ search: asSearch(opened) }, { replace: true });
      else go({ search: asSearch(opened), state: { under: asSearch(new URLSearchParams(search)) } });
    } else if ((state as { under?: string } | null)?.under === closed) {
      goBack(closed);
    } else {
      go({ search: closed, state: null }, { replace: true }); // a link opened it: there is no step to take back
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedCluster]);

  useEffect(() => {
    const { pathname, search } = latest.current;
    const params = new URLSearchParams(search);
    const resolvedTab = resolveTabFromLocation(pathname, params);
    if (resolvedTab !== activeTab) {
      setActiveTab(resolvedTab);
    }

    const urlCluster = params.get('cluster');
    const selectedId = getClusterIdentifier(selectedCluster);
    if (urlCluster && clusters.length > 0 && selectedId !== urlCluster) {
      const match = clusters.find((c) => getClusterIdentifier(c) === urlCluster);
      if (match) setSelectedCluster(match);
    } else if (!urlCluster && selectedCluster) {
      setSelectedCluster(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [address.params, clusters]);

  const navigateToTab = useCallback(
    (tab: string, clusterId: string | null = getClusterIdentifier(selectedCluster), search?: string) => {
      const nextTab = VALID_TABS.has(tab) ? tab : 'overview';
      const { pathname, search: before, hash } = latest.current;
      const nextParams = new URLSearchParams(before);
      const words = search ?? nextParams.get('q');
      // The same page keeps its filters: the menu leads from an open incident to the list it was opened from.
      if (resolveTabFromLocation(pathname, nextParams) !== nextTab || search !== undefined) VIEW_PARAMS.forEach((name) => nextParams.delete(name));
      if (words && isSearchable(nextTab)) nextParams.set('q', words);
      setActiveTab(nextTab);
      nextParams.delete('tab');
      nextParams.delete('incident'); // names the open incident on the Incidents page: another page isn't about it
      stripOidcParams(nextParams);
      if (clusterId) {
        nextParams.set('cluster', clusterId);
      } else {
        nextParams.delete('cluster');
        nextParams.delete('show');
      }
      const next = { pathname: pagePath(nextTab), search: asSearch(nextParams), hash: '' };
      const same = next.pathname === pathname && next.search === before && !hash;
      go(same ? next : { ...next, state: null }, { replace: same }); // where one already is isn't a new step
    },
    [go, latest, selectedCluster, setActiveTab]
  );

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
    const { search } = latest.current;
    const urlCluster = new URLSearchParams(search).get('cluster');
    if (!urlCluster || clusters.some((c) => getClusterIdentifier(c) === urlCluster)) return;
    go({ search: withoutCluster(search), state: null }, { replace: true });
    onClusterMissing?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, clusters]);

  return { address, navigateToTab };
}
