import { useState, useEffect, useMemo, useRef, lazy, Suspense } from 'react';
import type { ReactElement } from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import { Activity } from 'lucide-react';
import Placeholder, { TableShape } from './components/Placeholder';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import PageTabs from './components/PageTabs';
import AppDialogs from './components/AppDialogs';
import AuthModal from './components/AuthModal';
import Entrance, { EntrancePanel } from './components/Entrance';
import { AddressContext, useTypedParam } from './hooks/useAddress';
import { ClusterLoadContext } from './hooks/useClusterLoad';
import { DEMO_CLUSTER, useClusters } from './hooks/useClusters';
import type { FleetCluster } from './hooks/useClusters';
import { useAlerts } from './hooks/useAlerts';
import { useDialogs } from './hooks/useDialogs';
import { useEmailLink, CONFIRM_EMAIL_PATH, INVITE_PATH, RESET_PASSWORD_PATH } from './hooks/useEmailLink';
import { useNavCounts } from './hooks/useNavCounts';
import { useNavLayout } from './hooks/useNavLayout';
import { TITLE_LEVEL, usePageTitle } from './hooks/usePageTitle';
import { useShortcuts } from './hooks/useShortcuts';
import { useSession, OIDC_CALLBACK_PATH, SAML_CALLBACK_PATH } from './hooks/useSession';
import { useToast } from './hooks/useToast';
import { useUrlRouter } from './hooks/useUrlRouter';
import { isSearchable, pagePath, pageTitle } from './navigation';
import { clusterState } from './utils/clusterState';
import { hasRole } from './utils/roles';
import { soundFx } from './utils/audioFx';
import type { CopilotView } from './utils/copilotView';
import type { TabId } from './types/api';

// The overview (the landing page), the app shell and the sign-in screen are in the entry chunk; every other page is
// code-split so the first load ships only what the first paint needs (PR G-3). Dialogs load in AppDialogs.
import OverviewPage from './pages/OverviewPage';
const ShowcasePage = lazy(() => import('./pages/ShowcasePage'));
const ClustersPage = lazy(() => import('./pages/ClustersPage'));
const AlertsPage = lazy(() => import('./pages/AlertsPage'));
const ApprovalsPage = lazy(() => import('./pages/ApprovalsPage'));
const RulesPage = lazy(() => import('./pages/RulesPage'));
const RunbooksPage = lazy(() => import('./pages/RunbooksPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const AuditPage = lazy(() => import('./pages/AuditPage'));
const PeoplePage = lazy(() => import('./pages/PeoplePage'));
const SignInPage = lazy(() => import('./pages/SignInPage'));
const AiPage = lazy(() => import('./pages/AiPage'));
const PlanPage = lazy(() => import('./pages/PlanPage'));
const DataPage = lazy(() => import('./pages/DataPage'));
const ServerPage = lazy(() => import('./pages/ServerPage'));
const GitOpsPage = lazy(() => import('./pages/GitOpsPage'));
const CostsPage = lazy(() => import('./pages/CostsPage'));
const ReportsPage = lazy(() => import('./pages/ReportsPage'));
const IncidentsPage = lazy(() => import('./pages/IncidentsPage'));
const PodsPage = lazy(() => import('./pages/PodsPage'));
const NamespacesPage = lazy(() => import('./pages/NamespacesPage'));
const NodesPage = lazy(() => import('./pages/NodesPage'));
const ResourcesPage = lazy(() => import('./pages/ResourcesPage'));
const FaqPage = lazy(() => import('./pages/FaqPage'));
const loadCommandPalette = () => import('./components/CommandPalette');
const CommandPalette = lazy(loadCommandPalette);
const loadCopilot = () => import('./components/AiChatWindow');
const AiChatWindow = lazy(loadCopilot);

// Shown while a code-split page chunk loads (usually a few ms on a warm cache).
const FALLBACK_COLUMNS = ['a', 'b', 'c', 'd'].map((key) => ({ key }));
function RouteFallback() {
  return (
    <section className="zq-page-card" aria-label="Loading">
      <Placeholder text="Loading…"><TableShape className="data-table zq-stack-table zq-ph-table" columns={FALLBACK_COLUMNS} /></Placeholder>
    </section>
  );
}

const matchesSearch = (c: FleetCluster, query: string): boolean =>
  [c.name, c.provider, c.overall_status, clusterState(c).label].some((field) => String(field || '').toLowerCase().includes(query));

/**
 * The app shell: navigation, header, the page for the URL, and the dialogs. Its state lives in hooks, each owning
 * one concern: the session (useSession), the fleet and its live stream (useClusters), alert sounds and metrics
 * retention (useAlerts), open dialogs (useDialogs), the navigation layout (useNavLayout), the URL (useUrlRouter).
 *
 * Signed out there is only the sign-in screen: closed doors (Entrance). Signing in starts the app behind them and opens
 * them; the dialogs and the shortcuts wait until they are open.
 */
export default function App() {
  const [activeTab, setActiveTab] = useState<string>('overview');
  const [selectedCluster, setSelectedCluster] = useState<FleetCluster | null>(null);
  /** Null until it is first opened. Closed later, it stays, and so does the conversation. */
  const [copilotView, setCopilotView] = useState<CopilotView | null>(null);

  const { toast, triggerToast } = useToast();
  const session = useSession(triggerToast);
  const { user } = session;
  const admin = hasRole(user, 'admin');
  const signedIn = Boolean(session.token);
  const [doorsShown, setDoorsShown] = useState(!signedIn);
  if (!signedIn && !doorsShown) {
    // Signed out: the doors are shut again. The cluster that was open isn't the next person's to see.
    setDoorsShown(true);
    setSelectedCluster(null);
  }
  const inside = signedIn && !doorsShown;
  const [refusals, setRefusals] = useState(0);
  const shellRef = useRef<HTMLDivElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const pageRef = useRef<HTMLDivElement>(null);
  const dialogs = useDialogs();
  const { emailLink, clearEmailLink } = useEmailLink(() => {
    dialogs.close('tour');
    if (signedIn) dialogs.open('auth'); // signed out, the sign-in screen starts at the link's step
  });
  const nav = useNavLayout(activeTab);
  const navCounts = useNavCounts(user?.id, activeTab);
  const {
    clusters,
    loadedAt,
    loadError,
    fetchClusters,
    handleAddCluster,
    handleDeleteCluster,
    handleDeleteAllClusters,
  } = useClusters(session.token, triggerToast);
  const clusterLoad = useMemo(() => ({ loaded: loadedAt !== null, loadError, onRetry: fetchClusters }), [loadedAt, loadError, fetchClusters]);
  const {
    sirenActive,
    alertPersona,
    setAlertPersona,
    handleSoundTest,
  } = useAlerts(clusters, triggerToast);
  const { address, navigateToTab: goToTab } = useUrlRouter({
    activeTab,
    setActiveTab,
    selectedCluster,
    setSelectedCluster,
    clusters,
    loaded: loadedAt !== null,
    onClusterMissing: () => triggerToast('This link is about a cluster that isn’t in your organization any more.', 'warning'),
  });
  // The header's search is in the address, and goes along to another page that can be searched.
  const { text: searchQuery, setText: setSearchQuery, flush: keepSearch } = useTypedParam(address, 'q');
  const navigateToTab: typeof goToTab = (...to) => {
    keepSearch();
    goToTab(...to);
  };
  usePageTitle(signedIn ? pageTitle(activeTab) : 'Sign in', TITLE_LEVEL.page);

  // Loaded ahead of their first use: what is typed right after Ctrl+K shouldn't get lost while the code loads.
  useEffect(() => {
    loadCommandPalette().catch(() => {}); // offline for a moment: opening it tries again
    loadCopilot().catch(() => {});
  }, []);

  useShortcuts({
    active: inside,
    admin,
    dialogs,
    goTo: (page) => {
      soundFx.playClick();
      navigateToTab(page);
      pageRef.current?.focus({ preventScroll: true }); // what had the focus belongs to the page that is left
    },
  });

  const query = searchQuery.toLowerCase();
  const filteredClusters = clusters.filter((c) => matchesSearch(c, query));

  const overviewElement = (
    <OverviewPage
      user={user}
      clusters={clusters}
      filteredClusters={filteredClusters}
      searchQuery={searchQuery}
      loadedAt={loadedAt}
      loadError={loadError}
      onRetry={fetchClusters}
      setSelectedCluster={setSelectedCluster}
      onConnectCluster={() => dialogs.open('addCluster')}
      onAddDemo={async () => {
        const { success } = await handleAddCluster(DEMO_CLUSTER);
        if (success) mainRef.current?.focus({ preventScroll: true }); // the button that had the focus is gone
      }}
      onOpenDocs={() => dialogs.open('docs')}
    />
  );
  const pages: Record<TabId, ReactElement> = {
    overview: overviewElement,
    showcase: (
      <ShowcasePage
        filteredClusters={filteredClusters}
        clusterCount={clusters.length}
        loaded={loadedAt !== null}
        searchQuery={searchQuery}
        setSelectedCluster={setSelectedCluster}
      />
    ),
    clusters: (
      <ClustersPage
        user={user}
        filteredClusters={filteredClusters}
        searchQuery={searchQuery}
        setSearchQuery={setSearchQuery}
        setSelectedCluster={setSelectedCluster}
        clusters={clusters}
        loaded={loadedAt !== null}
        loadError={loadError}
        onRetry={fetchClusters}
        setShowAddModal={() => dialogs.open('addCluster')}
        triggerToast={triggerToast}
      />
    ),
    gitops: <GitOpsPage clusters={clusters} setSelectedCluster={setSelectedCluster} user={user} triggerToast={triggerToast} />,
    costs: <CostsPage clusters={clusters} setSelectedCluster={setSelectedCluster} user={user} />,
    // The costs were on this page: a link to its table of costs, sorted or on a later page, still opens that table.
    reports: address.params.has('costs_sort') || address.params.has('costs_page')
      ? <Navigate to={{ pathname: pagePath('costs'), search: address.params.toString() }} replace />
      : <ReportsPage clusters={clusters} setSelectedCluster={setSelectedCluster} triggerToast={triggerToast} />,
    incidents: (
      <IncidentsPage
        user={user}
        clusters={clusters}
        searchQuery={searchQuery}
        setSearchQuery={setSearchQuery}
        setSelectedCluster={setSelectedCluster}
        triggerToast={triggerToast}
      />
    ),
    pods: <PodsPage clusters={clusters} searchQuery={searchQuery} setSearchQuery={setSearchQuery} setSelectedCluster={setSelectedCluster} />,
    nodes: <NodesPage clusters={clusters} searchQuery={searchQuery} setSearchQuery={setSearchQuery} setSelectedCluster={setSelectedCluster} />,
    namespaces: <NamespacesPage clusters={clusters} searchQuery={searchQuery} setSearchQuery={setSearchQuery} setSelectedCluster={setSelectedCluster} />,
    resources: <ResourcesPage clusters={clusters} loaded={loadedAt !== null} loadError={loadError} onRetry={fetchClusters} setSelectedCluster={setSelectedCluster} />,
    alerts: (
      <AlertsPage
        alertPersona={alertPersona}
        setAlertPersona={setAlertPersona}
        clusters={clusters}
        handleSoundTest={handleSoundTest}
        triggerToast={triggerToast}
        user={user}
      />
    ),
    faq: (
      <FaqPage
        onOpenCopilot={() => setCopilotView('open')}
        onOpenDocs={() => dialogs.open('docs')}
        onOpenTour={() => dialogs.open('tour')}
        onOpenShortcuts={nav.viewport === 'phone' ? undefined : () => dialogs.open('shortcuts')}
      />
    ),
    audit: <AuditPage user={user} triggerToast={triggerToast} />,
    organization: <PeoplePage user={user} triggerToast={triggerToast} />,
    'sign-in': <SignInPage user={user} triggerToast={triggerToast} />,
    ai: <AiPage user={user} triggerToast={triggerToast} />,
    plan: <PlanPage user={user} />,
    data: (
      <DataPage
        user={user}
        clusterCount={clusters.length}
        onRemoveAllClusters={handleDeleteAllClusters}
        onImported={fetchClusters}
        onDeleted={session.organizationDeleted}
        triggerToast={triggerToast}
      />
    ),
    server: <ServerPage user={user} triggerToast={triggerToast} />,
    approvals: <ApprovalsPage clusters={clusters} user={user} triggerToast={triggerToast} />,
    rules: <RulesPage clusters={clusters} user={user} triggerToast={triggerToast} />,
    runbooks: <RunbooksPage clusters={clusters} user={user} triggerToast={triggerToast} />,
    settings: <SettingsPage user={user} onSessionRenewed={session.renewed} triggerToast={triggerToast} />,
  };

  const openPage = (tab: string) => { soundFx.playClick(); navigateToTab(tab); };

  const shell = signedIn && (
    <div ref={shellRef} className={`app-layout nav-${nav.mode} ${sirenActive ? 'siren-active' : ''}`}>
      {/* The first stop of the keyboard. Not a jump in the address, which belongs to the router. */}
      <a href="#page" className="zq-skip" onClick={(e) => { e.preventDefault(); pageRef.current?.focus(); }}>Skip to the content</a>
      <Sidebar
        activeTab={activeTab}
        setActiveTab={openPage}
        mode={nav.mode}
        open={nav.open}
        onClose={nav.closeNav}
        onToggleCollapsed={nav.toggleCollapsed}
        counts={navCounts}
      />
      {nav.mode === 'drawer' && nav.open && <div className="nav-backdrop" onClick={nav.closeNav} aria-hidden="true" />}

      <main ref={mainRef} className="main-content" tabIndex={-1}>
        <Header
          user={user}
          title={pageTitle(activeTab)}
          searchable={isSearchable(activeTab)}
          viewport={nav.viewport}
          navOpen={nav.open}
          onOpenNav={nav.openNav}
          onOpenSecurityModal={() => dialogs.open('security')}
          onOpenTerminalModal={() => dialogs.open('terminal')}
          onOpenAuthModal={() => dialogs.open('auth')}
          copilotOpen={copilotView === 'open'}
          onToggleCopilot={() => setCopilotView((view) => (view === 'open' ? 'closed' : 'open'))}
          onLogout={session.logout}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          onOpenPalette={() => dialogs.open('palette')}
        />
        <PageTabs activeTab={activeTab} setActiveTab={openPage} user={user} />

        <div id="page" ref={pageRef} role="group" aria-label={`Page: ${pageTitle(activeTab)}`} tabIndex={-1} className="zq-page">
        <Suspense fallback={<RouteFallback />}>
          <Routes>
            <Route path="/" element={pages[activeTab as TabId] || overviewElement} />
            <Route path="/overview" element={overviewElement} />
            {(Object.keys(pages) as TabId[]).filter((tab) => tab !== 'overview').map((tab) => (
              <Route key={tab} path={`/${tab}`} element={pages[tab]} />
            ))}
            <Route path={OIDC_CALLBACK_PATH} element={overviewElement} />
            <Route path={SAML_CALLBACK_PATH} element={overviewElement} />
            <Route path={CONFIRM_EMAIL_PATH} element={overviewElement} />
            <Route path={INVITE_PATH} element={overviewElement} />
            <Route path={RESET_PASSWORD_PATH} element={overviewElement} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
        </div>
      </main>

      {dialogs.isOpen('palette') && (
        <Suspense fallback={null}>
          <CommandPalette
            user={user}
            clusters={clusters}
            onClose={() => dialogs.close('palette')}
            onOpenPage={(page) => navigateToTab(page)}
            onOpenCluster={setSelectedCluster}
            onSearchPage={(page, text) => navigateToTab(page, undefined, text)}
            onOpenDialog={dialogs.open}
            onOpenCopilot={() => setCopilotView('open')}
            onSignOut={session.logout}
          />
        </Suspense>
      )}

      {copilotView && (
        <Suspense fallback={null}>
          <AiChatWindow clusters={clusters} user={user} triggerToast={triggerToast} view={copilotView} onViewChange={setCopilotView} />
        </Suspense>
      )}
    </div>
  );

  return (
    <AddressContext.Provider value={address}>
    <ClusterLoadContext.Provider value={clusterLoad}>
      {shell}

      {inside && (
        <AppDialogs
          user={user}
          dialogs={dialogs}
          clusters={clusters}
          selectedCluster={selectedCluster}
          setSelectedCluster={setSelectedCluster}
          onAddCluster={handleAddCluster}
          onDeleteCluster={handleDeleteCluster}
          onSignedIn={session.signedIn}
          emailLink={emailLink}
          onEmailLinkDone={clearEmailLink}
          onOpenApprovals={() => navigateToTab('approvals', null)}
        />
      )}

      {doorsShown && (
        <Entrance
          opening={signedIn}
          refusals={refusals}
          behind={shellRef}
          onOpened={() => {
            setDoorsShown(false);
            setRefusals(0);
            clearEmailLink();
            dialogs.close('auth');
            mainRef.current?.focus({ preventScroll: true }); // the button that had the focus is gone
          }}
        >
          {session.arrivedFromSso ? (
            <EntrancePanel title="Signing you in">
              <p className="zq-auth-text" role="status">Checking the answer from your identity provider…</p>
            </EntrancePanel>
          ) : (
            <AuthModal
              key={emailLink?.token || 'auth'}
              frame={EntrancePanel}
              emailLink={emailLink}
              onAuthSuccess={session.signedIn}
              onRefused={() => setRefusals((n) => n + 1)}
            />
          )}
        </Entrance>
      )}

      {toast && (
        <div className={`app-toast ${toast.type === 'error' ? 'is-error' : ''}`} role={toast.type === 'error' ? 'alert' : 'status'}>
          <Activity size={18} color={toast.type === 'error' ? 'var(--color-white)' : 'var(--accent-cyan)'} aria-hidden="true" />
          {toast.msg}
        </div>
      )}
    </ClusterLoadContext.Provider>
    </AddressContext.Provider>
  );
}
