import { useEffect, useCallback } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';

export const VALID_TABS = new Set([
  'overview',
  'clusters',
  'gitops',
  'reports',
  'incidents',
  'approvals',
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

/**
 * Resolve the active tab from a react-router location pathname or ?tab= query param.
 * @param {string} pathname
 * @param {URLSearchParams} searchParams
 * @returns {string}
 */
export function resolveTabFromLocation(pathname, searchParams) {
  const pathSegment = (pathname || '/').replace(/^\/+|\/+$/g, '').split('/')[0];
  if (pathSegment && VALID_TABS.has(pathSegment)) {
    return pathSegment;
  }
  const queryTab = searchParams.get('tab');
  if (queryTab && VALID_TABS.has(queryTab)) {
    return queryTab;
  }
  return 'overview';
}

/**
 * React Router-backed URL synchronization for active tab and selected cluster.
 */
export function useUrlRouter({ activeTab, setActiveTab, selectedCluster, setSelectedCluster, clusters }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  // Sync URL -> state on mount and navigation (including browser back/forward)
  useEffect(() => {
    const resolvedTab = resolveTabFromLocation(location.pathname, searchParams);
    if (resolvedTab !== activeTab) {
      setActiveTab(resolvedTab);
    }

    const urlCluster = searchParams.get('cluster');
    if (urlCluster && clusters.length > 0 && (!selectedCluster || selectedCluster.cluster_id !== urlCluster)) {
      const match = clusters.find((c) => c.cluster_id === urlCluster);
      if (match) setSelectedCluster(match);
    } else if (!urlCluster && selectedCluster) {
      setSelectedCluster(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.search, clusters]);

  // Helper to navigate via react-router-dom when tab or cluster changes
  const navigateToTab = useCallback(
    (tab, clusterId = selectedCluster?.cluster_id || null) => {
      const nextTab = VALID_TABS.has(tab) ? tab : 'overview';
      setActiveTab(nextTab);
      const nextParams = new URLSearchParams(searchParams);
      nextParams.delete('tab');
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

  // Sync selectedCluster changes into ?cluster= query param
  useEffect(() => {
    const currentCluster = searchParams.get('cluster') || null;
    const nextCluster = selectedCluster?.cluster_id || null;
    if (currentCluster === nextCluster) return;
    // Preserve deep-linked ?cluster= on initial load until clusters have loaded
    if (!nextCluster && currentCluster && clusters.length === 0) return;

    const nextParams = new URLSearchParams(searchParams);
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
