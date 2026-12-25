import { useState, useEffect, lazy, Suspense } from 'react';
import type { ReactElement } from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import { Activity } from 'lucide-react';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import AiChatWindow from './components/AiChatWindow';
import AppDialogs from './components/AppDialogs';
import FleetSummaryBanner from './components/FleetSummaryBanner';
import { hasOpenModal } from './components/Modal';
import { useClusters } from './hooks/useClusters';
import type { FleetCluster } from './hooks/useClusters';
import { useAlerts } from './hooks/useAlerts';
import { useDialogs } from './hooks/useDialogs';
import { useEmailLink, CONFIRM_EMAIL_PATH, INVITE_PATH, RESET_PASSWORD_PATH } from './hooks/useEmailLink';
import { useNavCounts } from './hooks/useNavCounts';
import { useNavLayout } from './hooks/useNavLayout';
import { useSession, OIDC_CALLBACK_PATH, SAML_CALLBACK_PATH } from './hooks/useSession';
import { useToast } from './hooks/useToast';
import { useUrlRouter } from './hooks/useUrlRouter';
import { pageTitle } from './navigation';
import { soundFx } from './utils/audioFx';
import type { TabId } from './types/api';

// The overview (the landing page), the app shell and the sign-in dialog are in the entry chunk; every other page is
// code-split so the first load ships only what the first paint needs (PR G-3). Dialogs load in AppDialogs.
import OverviewPage from './pages/OverviewPage';
const NamespacesView = lazy(() => import('./components/NamespacesView'));
const ShowcasePage = lazy(() => import('./pages/ShowcasePage'));
const ClustersPage = lazy(() => import('./pages/ClustersPage'));
const AlertsPage = lazy(() => import('./pages/AlertsPage'));
const ApprovalsPage = lazy(() => import('./pages/ApprovalsPage'));
const RunbooksPage = lazy(() => import('./pages/RunbooksPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const AuditPage = lazy(() => import('./pages/AuditPage'));
const OrgAdminPage = lazy(() => import('./pages/OrgAdminPage'));
const GitOpsPage = lazy(() => import('./pages/GitOpsPage'));
const ReportsPage = lazy(() => import('./pages/ReportsPage'));
const IncidentsPage = lazy(() => import('./pages/IncidentsPage'));
const PodsPage = lazy(() => import('./pages/PodsPage'));
const NodesPage = lazy(() => import('./pages/NodesPage'));
const ResourcesPage = lazy(() => import('./pages/ResourcesPage'));
const FaqPage = lazy(() => import('./pages/FaqPage'));
const loadCommandPalette = () => import('./components/CommandPalette');
const CommandPalette = lazy(loadCommandPalette);

// Shown while a code-split page chunk loads (usually a few ms on a warm cache).
function RouteFallback() {
  return (
    <div role="status" aria-live="polite" className="zq-route-fallback">
      <Activity size={20} className="spin" aria-hidden="true" />
      <span>Loading…</span>
    </div>
  );
}

const matchesSearch = (c: FleetCluster, query: string): boolean =>
  [c.name, c.provider, c.overall_status].some((field) => String(field || '').toLowerCase().includes(query));

/**
 * The app shell: navigation, header, the page for the URL, and the dialogs. Its state lives in hooks, each owning
 * one concern: the session (useSession), the fleet and its live stream (useClusters), alert sounds and metrics
 * retention (useAlerts), open dialogs (useDialogs), the navigation layout (useNavLayout), the URL (useUrlRouter).
 */
export default function App() {
  const [activeTab, setActiveTab] = useState<string>('overview');
  const [selectedCluster, setSelectedCluster] = useState<FleetCluster | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [copilotView, setCopilotView] = useState<'closed' | 'open' | 'minimized'>('closed');

  const { toast, triggerToast } = useToast();
  const session = useSession(triggerToast);
  const { user } = session;
  const dialogs = useDialogs();
  const { emailLink, clearEmailLink } = useEmailLink(() => {
    dialogs.close('tour');
    dialogs.open('auth');
  });
  const nav = useNavLayout(activeTab);
  const navCounts = useNavCounts(user?.id, activeTab);
  const {
    clusters,
    fetchClusters,
    handleAddCluster,
    handleDeleteCluster,
    handleDeleteAllClusters,
  } = useClusters(session.token, triggerToast);
  const {
    sirenActive,
    alertPersona,
    setAlertPersona,
    retentionDays,
    setRetentionDays,
    handleSoundTest,
    handlePurgeMetrics,
  } = useAlerts(clusters, triggerToast);
  const { navigateToTab } = useUrlRouter({ activeTab, setActiveTab, selectedCluster, setSelectedCluster, clusters });

  // Loaded ahead of its first use: what is typed right after Ctrl+K shouldn't get lost while its code loads.
  useEffect(() => {
    loadCommandPalette().catch(() => {}); // offline for a moment: opening it tries again
  }, []);

  // Keyboard shortcuts: Ctrl/⌘+K opens or closes the command palette, Ctrl/⌘+B the terminal. Neither acts over
  // another open dialog (its focus trap keeps the keys).
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return;
      const key = e.key.toLowerCase();
      if (key === 'k') {
        const paletteOpen = dialogs.isOpen('palette');
        if (!paletteOpen && hasOpenModal()) return;
        e.preventDefault();
        if (paletteOpen) dialogs.close('palette');
        else dialogs.open('palette');
      } else if (key === 'b') {
        const terminalOpen = dialogs.isOpen('terminal');
        if (!terminalOpen && hasOpenModal()) return;
        e.preventDefault();
        if (terminalOpen) dialogs.close('terminal');
        else dialogs.open('terminal');
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [dialogs]);

  const query = searchQuery.toLowerCase();
  const filteredClusters = clusters.filter((c) => matchesSearch(c, query));

  const overviewElement = (
    <OverviewPage
      filteredClusters={filteredClusters}
      clusters={clusters}
      searchQuery={searchQuery}
      setSelectedCluster={setSelectedCluster}
      onOpenIncidents={() => navigateToTab('incidents')}
    />
  );
  const pages: Record<TabId, ReactElement> = {
    overview: overviewElement,
    showcase: (
      <ShowcasePage
        filteredClusters={filteredClusters}
        searchQuery={searchQuery}
        setSelectedCluster={setSelectedCluster}
      />
    ),
    clusters: (
      <ClustersPage
        filteredClusters={filteredClusters}
        searchQuery={searchQuery}
        setSearchQuery={setSearchQuery}
        setSelectedCluster={setSelectedCluster}
        clusterCount={clusters.length}
        setShowAddModal={() => dialogs.open('addCluster')}
        handleDeleteCluster={handleDeleteCluster}
        handleDeleteAllClusters={handleDeleteAllClusters}
      />
    ),
    gitops: <GitOpsPage user={user} triggerToast={triggerToast} />,
    reports: <ReportsPage clusterCount={clusters.length} user={user} triggerToast={triggerToast} />,
    incidents: (
      <IncidentsPage
        user={user}
        clusters={clusters}
        searchQuery={searchQuery}
        setSearchQuery={setSearchQuery}
        setSelectedCluster={setSelectedCluster}
        onOpenApprovals={() => navigateToTab('approvals')}
        triggerToast={triggerToast}
      />
    ),
    pods: <PodsPage clusterCount={clusters.length} searchQuery={searchQuery} />,
    nodes: <NodesPage clusterCount={clusters.length} />,
    namespaces: <NamespacesView clusterCount={clusters.length} />,
    resources: <ResourcesPage clusters={clusters} />,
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
      />
    ),
    audit: <AuditPage triggerToast={triggerToast} />,
    organization: (
      <OrgAdminPage user={user} triggerToast={triggerToast} onImported={fetchClusters} onDeleted={session.organizationDeleted} />
    ),
    approvals: <ApprovalsPage clusters={clusters} user={user} triggerToast={triggerToast} />,
    runbooks: <RunbooksPage clusters={clusters} user={user} triggerToast={triggerToast} />,
    settings: (
      <SettingsPage
        user={user}
        retentionDays={retentionDays}
        setRetentionDays={setRetentionDays}
        handlePurgeMetrics={handlePurgeMetrics}
        onSessionRenewed={session.renewed}
        onOpenGitOps={() => navigateToTab('gitops')}
        triggerToast={triggerToast}
      />
    ),
  };

  return (
    <div className={`app-layout nav-${nav.mode} ${sirenActive ? 'siren-active' : ''}`}>
      <Sidebar
        activeTab={activeTab}
        setActiveTab={(tab: string) => { soundFx.playClick(); navigateToTab(tab); }}
        mode={nav.mode}
        open={nav.open}
        onClose={nav.closeNav}
        onToggleCollapsed={nav.toggleCollapsed}
        counts={navCounts}
      />
      {nav.mode === 'drawer' && nav.open && <div className="nav-backdrop" onClick={nav.closeNav} aria-hidden="true" />}

      <main className="main-content">
        <Header
          user={user}
          title={pageTitle(activeTab)}
          viewport={nav.viewport}
          navOpen={nav.open}
          onOpenNav={nav.openNav}
          onOpenSecurityModal={() => dialogs.open('security')}
          onOpenTerminalModal={() => dialogs.open('terminal')}
          onOpenDocsModal={() => dialogs.open('docs')}
          onOpenSplashTour={() => dialogs.open('tour')}
          onOpenAuthModal={() => dialogs.open('auth')}
          copilotOpen={copilotView === 'open'}
          onToggleCopilot={() => setCopilotView((view) => (view === 'open' ? 'closed' : 'open'))}
          onLogout={session.logout}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          onOpenPalette={() => dialogs.open('palette')}
        />

        {toast && (
          <div className={`app-toast ${toast.type === 'error' ? 'is-error' : ''}`} role={toast.type === 'error' ? 'alert' : 'status'}>
            <Activity size={18} color={toast.type === 'error' ? 'var(--color-white)' : 'var(--accent-cyan)'} aria-hidden="true" />
            {toast.msg}
          </div>
        )}

        {activeTab === 'overview' && (
          <FleetSummaryBanner
            clusters={clusters}
            onNavigate={(page) => navigateToTab(page)}
          />
        )}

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
      </main>

      {dialogs.isOpen('palette') && (
        <Suspense fallback={null}>
          <CommandPalette
            user={user}
            clusters={clusters}
            onClose={() => dialogs.close('palette')}
            onOpenPage={(page) => navigateToTab(page)}
            onOpenCluster={setSelectedCluster}
            onSearchPage={(page, text) => { setSearchQuery(text); navigateToTab(page); }}
            onOpenDialog={dialogs.open}
            onOpenCopilot={() => setCopilotView('open')}
            onSignOut={session.logout}
          />
        </Suspense>
      )}

      {/* The copilot's window */}
      <AiChatWindow clusters={clusters} triggerToast={triggerToast} view={copilotView} onViewChange={setCopilotView} />

      <AppDialogs
        dialogs={dialogs}
        clusters={clusters}
        selectedCluster={selectedCluster}
        setSelectedCluster={setSelectedCluster}
        onAddCluster={handleAddCluster}
        onDeleteCluster={handleDeleteCluster}
        onSignedIn={session.signedIn}
        emailLink={emailLink}
        onEmailLinkDone={clearEmailLink}
        onOpenApprovals={() => navigateToTab('approvals')}
      />
    </div>
  );
}
