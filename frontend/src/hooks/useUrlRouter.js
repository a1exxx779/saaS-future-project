import { useEffect } from 'react';

const VALID_TABS = new Set([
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
  'settings',
]);

/**
 * Synchronizes active dashboard tab and selected cluster/incident deep links with browser URL.
 */
export function useUrlRouter({ activeTab, setActiveTab, selectedCluster, setSelectedCluster, clusters }) {
  // Parse initial URL on mount and listen to browser back/forward navigation
  useEffect(() => {
    const syncFromUrl = () => {
      const params = new URLSearchParams(window.location.search);
      const tabParam = params.get('tab') || window.location.hash.replace(/^#\/?/, '').split('?')[0];
      if (tabParam && VALID_TABS.has(tabParam)) {
        setActiveTab(tabParam);
      }
      const clusterIdParam = params.get('cluster');
      if (clusterIdParam && clusters && clusters.length > 0) {
        const found = clusters.find((c) => c.cluster_id === clusterIdParam || c.id === clusterIdParam);
        if (found) {
          setSelectedCluster(found);
        }
      }
    };

    syncFromUrl();
    window.addEventListener('popstate', syncFromUrl);
    return () => window.removeEventListener('popstate', syncFromUrl);
  }, [clusters, setActiveTab, setSelectedCluster]);

  // Push URL state when activeTab or selectedCluster changes
  useEffect(() => {
    try {
      const url = new URL(window.location.href);
      if (activeTab && activeTab !== 'overview') {
        url.searchParams.set('tab', activeTab);
      } else {
        url.searchParams.delete('tab');
      }
      const cid = selectedCluster?.cluster_id || selectedCluster?.id;
      if (cid) {
        url.searchParams.set('cluster', cid);
      } else {
        url.searchParams.delete('cluster');
      }
      if (url.search !== window.location.search) {
        window.history.replaceState({}, '', url.toString());
      }
    } catch {
      // ignore in headless/non-standard URL environments
    }
  }, [activeTab, selectedCluster]);
}
