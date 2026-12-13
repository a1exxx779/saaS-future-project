import React, { useState, useEffect, useRef, useCallback, lazy, Suspense } from 'react';
import { Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import AiChatWindow from './components/AiChatWindow';
import { hasOpenModal } from './components/Modal';
const ClusterDetailModal = lazy(() => import('./components/ClusterDetailModal'));
const AddClusterModal = lazy(() => import('./components/AddClusterModal'));
const IncidentHistoryModal = lazy(() => import('./components/IncidentHistoryModal'));
const CostRadarModal = lazy(() => import('./components/CostRadarModal'));
const ScorecardModal = lazy(() => import('./components/ScorecardModal'));
const SecurityAuditModal = lazy(() => import('./components/SecurityAuditModal'));
import AuthModal from './components/AuthModal';
const TerminalModal = lazy(() => import('./components/TerminalModal'));
const DocsModal = lazy(() => import('./components/DocsModal'));
const SplashScreenModal = lazy(() => import('./components/SplashScreenModal'));
const InteractiveDemoShowcase = lazy(() => import('./components/InteractiveDemoShowcase'));
const GitOpsDriftModal = lazy(() => import('./components/GitOpsDriftModal'));
const FleetReportModal = lazy(() => import('./components/FleetReportModal'));
const NamespacesView = lazy(() => import('./components/NamespacesView'));
import RecentIncidentsFeed from './components/RecentIncidentsFeed';

// Modular Page Components. The overview (landing route), the app shell and the
// auth modal stay in the entry chunk; every other page and every on-demand modal is
// code-split so the initial bundle only ships what the first paint needs (PR G-3).
import OverviewPage from './pages/OverviewPage';
const ShowcasePage = lazy(() => import('./pages/ShowcasePage'));
const ClustersPage = lazy(() => import('./pages/ClustersPage'));
const AlertsPage = lazy(() => import('./pages/AlertsPage'));
const ApprovalsPage = lazy(() => import('./pages/ApprovalsPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const AuditPage = lazy(() => import('./pages/AuditPage'));
const OrgAdminPage = lazy(() => import('./pages/OrgAdminPage'));
const GitOpsPage = lazy(() => import('./pages/GitOpsPage'));
const ReportsPage = lazy(() => import('./pages/ReportsPage'));
const PodsPage = lazy(() => import('./pages/PodsPage'));
const NodesPage = lazy(() => import('./pages/NodesPage'));
const ResourcesPage = lazy(() => import('./pages/ResourcesPage'));
const FaqPage = lazy(() => import('./pages/FaqPage'));

// Custom Hooks
import { useClusters } from './hooks/useClusters';
import { useAlerts } from './hooks/useAlerts';
import { useUrlRouter } from './hooks/useUrlRouter';
import { useViewport } from './hooks/useViewport';
import { pageTitle } from './navigation';
import { Activity } from 'lucide-react';
import { soundFx } from './utils/audioFx';
import { activatableProps } from './utils/a11y';
import { apiFetch } from './api/client';

let _lastHandledOidcState = null;
const NAV_COLLAPSED_KEY = 'zelqora_nav_collapsed';

// Shown while a code-split page chunk loads (usually a few ms on a warm cache).
function RouteFallback() {
  return (
    <div role="status" aria-live="polite" className="zq-route-fallback">
      <Activity size={20} className="spin" aria-hidden="true" />
      <span>Loading…</span>
    </div>
  );
}

export default function App() {
  const location = useLocation();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedCluster, setSelectedCluster] = useState(null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [showIncidentsModal, setShowIncidentsModal] = useState(false);
  const [showCostRadarModal, setShowCostRadarModal] = useState(false);
  const [showScorecardModal, setShowScorecardModal] = useState(false);
  const [showSecurityModal, setShowSecurityModal] = useState(false);
  const [showTerminalModal, setShowTerminalModal] = useState(false);
  const [showDocsModal, setShowDocsModal] = useState(false);
  const [showPresentationModal, setShowPresentationModal] = useState(false);
  const [showGitOpsModal, setShowGitOpsModal] = useState(false);
  const [showReportModal, setShowReportModal] = useState(false);
  const [openedFromSplash, setOpenedFromSplash] = useState(false);
  const [showSplashTour, setShowSplashTour] = useState(() => {
    return localStorage.getItem('zelqora_hide_splash') !== 'true';
  });
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');

  // User Authentication State
  const [user, setUser] = useState(() => {
    try {
      const saved = localStorage.getItem('zelqora_user');
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [token, setToken] = useState(() => localStorage.getItem('zelqora_token'));

  // Drag and Drop Widget Ordering State
  const [widgetOrder, setWidgetOrder] = useState(() => {
    try {
      const saved = localStorage.getItem('zelqora_widget_order');
      const parsed = saved ? JSON.parse(saved) : null;
      return Array.isArray(parsed) ? parsed : ['orbit_feed', 'matrix_map'];
    } catch {
      return ['orbit_feed', 'matrix_map'];
    }
  });
  const [draggedWidget, setDraggedWidget] = useState(null);
  const searchInputRef = useRef(null);

  // Custom Hooks for Alerts and Clusters
  const [alertToast, setAlertToast] = useState(null);
  const triggerToast = (msg, type = "info") => {
    setAlertToast({ msg, type });
    setTimeout(() => setAlertToast(null), 4000);
  };

  const {
    clusters,
    fetchClusters,
    handleAddCluster,
    handleDeleteCluster,
    handleDeleteAllClusters
  } = useClusters(token, triggerToast);

  const { navigateToTab } = useUrlRouter({
    activeTab,
    setActiveTab,
    selectedCluster,
    setSelectedCluster,
    clusters,
  });

  // Navigation layout: a drawer on phones, an icon rail on tablets, the full sidebar on desktop (collapsible to
  // the rail, remembered in this browser).
  const viewport = useViewport();
  const [navCollapsed, setNavCollapsed] = useState(() => localStorage.getItem(NAV_COLLAPSED_KEY) === 'true');
  const [navOpen, setNavOpen] = useState(false);
  const navMode = viewport === 'phone' ? 'drawer' : viewport === 'tablet' || navCollapsed ? 'rail' : 'full';
  const closeNav = useCallback(() => setNavOpen(false), []);
  const toggleNavCollapsed = useCallback(() => {
    setNavCollapsed((collapsed) => {
      localStorage.setItem(NAV_COLLAPSED_KEY, String(!collapsed));
      return !collapsed;
    });
  }, []);
  useEffect(() => {
    setNavOpen(false);
  }, [activeTab, viewport]);

  const {
    sirenActive,
    alertPersona,
    setAlertPersona,
    retentionDays,
    setRetentionDays,
    handleSoundTest,
    handlePurgeMetrics
  } = useAlerts(clusters, triggerToast);


  // Refresh authenticated user profile (/auth/me) so role or suspension changes take effect immediately
  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    apiFetch('/api/v1/auth/me')
      .then(async (res) => {
        if (cancelled) return;
        if (res.ok) {
          const freshUser = await res.json().catch(() => null);
          if (freshUser && !cancelled) {
            localStorage.setItem('zelqora_user', JSON.stringify(freshUser));
            setUser(freshUser);
          }
        } else if (res.status === 401 || res.status === 403) {
          localStorage.removeItem('zelqora_token');
          localStorage.removeItem('zelqora_refresh_token');
          localStorage.removeItem('zelqora_user');
          setUser(null);
          setToken(null);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [token]);

  // Handle OIDC SSO callback redirect (/auth/oidc/callback?code=...&state=...)
  useEffect(() => {
    const isCallbackPath =
      location.pathname === '/auth/oidc/callback' || window.location.pathname === '/auth/oidc/callback';
    if (!isCallbackPath) return;

    const params = new URLSearchParams(location.search || window.location.search);
    const code = params.get('code');
    const state = params.get('state');
    const errParam = params.get('error_description') || params.get('error');
    const stateKey = state || errParam || '__empty__';
    if (_lastHandledOidcState === stateKey) return;
    _lastHandledOidcState = stateKey;

    navigate('/', { replace: true });

    if (errParam) {
      triggerToast(`OIDC Sign-In failed: ${errParam}`, 'error');
      return;
    }
    if (!code || !state) return;

    (async () => {
      try {
        const res = await apiFetch('/api/v1/auth/oidc/callback', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code, state }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.access_token) {
          throw new Error(data.detail || 'OIDC callback verification failed.');
        }
        localStorage.setItem('zelqora_token', data.access_token);
        if (data.refresh_token) localStorage.setItem('zelqora_refresh_token', data.refresh_token);
        localStorage.setItem('zelqora_user', JSON.stringify(data.user));
        setUser(data.user);
        setToken(data.access_token);
        triggerToast(`Signed in via SSO as ${data.user.email}`, 'success');
      } catch (err) {
        triggerToast(`OIDC SSO Error: ${err.message}`, 'error');
      }
    })();
  }, [location.pathname, location.search, navigate]);

  // Global Keyboard Shortcuts (respecting active modal focus traps)
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        if (hasOpenModal()) return;
        e.preventDefault();
        if (searchInputRef.current) {
          searchInputRef.current.focus();
        }
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
        setShowTerminalModal((prev) => {
          if (!prev && hasOpenModal()) return prev;
          e.preventDefault();
          return !prev;
        });
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    const handleSessionExpired = () => {
      localStorage.removeItem('zelqora_user');
      setUser(null);
      setToken(null);
      triggerToast("Session expired — please sign in again.", "warning");
    };
    window.addEventListener('zelqora:session-expired', handleSessionExpired);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('zelqora:session-expired', handleSessionExpired);
    };
  }, []);

  const handleLogout = async () => {
    soundFx.playClick();
    const refreshTok = localStorage.getItem('zelqora_refresh_token');
    if (localStorage.getItem('zelqora_token') || refreshTok) {
      try {
        await apiFetch('/api/v1/auth/logout', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshTok || null }),
        });
      } catch {}
    }
    localStorage.removeItem('zelqora_token');
    localStorage.removeItem('zelqora_refresh_token');
    localStorage.removeItem('zelqora_user');
    setUser(null);
    setToken(null);
    triggerToast("Logged out successfully.", "info");
  };

  const handleAuthSuccess = (userData, jwtToken) => {
    soundFx.playHealSweep();
    setUser(userData);
    setToken(jwtToken);
    triggerToast(`Welcome back to ZELQORA, ${userData.full_name || userData.email}!`, "success");
  };

  const qLower = searchQuery.toLowerCase();
  const filteredClusters = clusters.filter((c) =>
    String(c.name || '').toLowerCase().includes(qLower) ||
    String(c.provider || '').toLowerCase().includes(qLower) ||
    String(c.overall_status || '').toLowerCase().includes(qLower)
  );

  return (
    <div className={`app-layout nav-${navMode} ${sirenActive ? 'siren-active' : ''}`}>
      {/* Left Navigation Sidebar */}
      <Sidebar
        activeTab={activeTab}
        setActiveTab={(tab) => { soundFx.playClick(); navigateToTab(tab); }}
        mode={navMode}
        open={navOpen}
        onClose={closeNav}
        onToggleCollapsed={viewport === 'desktop' ? toggleNavCollapsed : undefined}
      />
      {navMode === 'drawer' && navOpen && <div className="nav-backdrop" onClick={closeNav} aria-hidden="true" />}

      {/* Main View Area */}
      <main className="main-content">
        <Header
          user={user}
          title={pageTitle(activeTab)}
          viewport={viewport}
          navOpen={navOpen}
          onOpenNav={() => setNavOpen(true)}
          clustersCount={clusters.length}
          onBackToOverview={() => navigateToTab('overview')}
          onOpenSecurityModal={() => setShowSecurityModal(true)}
          onOpenTerminalModal={() => setShowTerminalModal(true)}
          onOpenDocsModal={() => setShowDocsModal(true)}
          onOpenSplashTour={() => setShowSplashTour(true)}
          onOpenGitOpsModal={() => setShowGitOpsModal(true)}
          onOpenReportModal={() => setShowReportModal(true)}
          onOpenAuthModal={() => setShowAuthModal(true)}
          onLogout={handleLogout}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          searchInputRef={searchInputRef}
        />

        {/* Alert Toast */}
        {alertToast && (
          <div className={`app-toast ${alertToast.type === 'error' ? 'is-error' : ''}`}>
            <Activity size={18} color={alertToast.type === 'error' ? 'var(--color-white)' : 'var(--accent-cyan)'} />
            {alertToast.msg}
          </div>
        )}

        {/* Fleet summary banner: on the Overview only */}
        {activeTab === 'overview' && (() => {
          const totalClustersCount = clusters.length;
          const criticalClustersCount = clusters.filter(c => c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2 || ((c.ready_nodes || 0) < (c.total_nodes || 0) && (c.total_nodes || 0) > 0)).length;
          const warningClustersCount = clusters.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Critical').length;
          const healthyClustersCount = clusters.filter(c => c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && (c.ready_nodes || 0) > 0).length;
          const fleetHealthPct = totalClustersCount === 0 ? 0 : Math.round((healthyClustersCount / totalClustersCount) * 100);

          return (
            <div className="stats-banner">
              <div className="stat-card stat-card-wide" style={{ cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); navigateToTab('overview'); })}>
                <div className="stat-title">Fleet Universe</div>
                <div className="stat-value" style={{ color: 'var(--color-white)', fontSize: '1.8rem' }}>
                  Real-time Health
                </div>
                <div className="stat-desc" style={{ color: 'var(--text-muted)' }}>
                  Monitoring {totalClustersCount} {totalClustersCount === 1 ? 'cluster' : 'clusters'}
                </div>
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); navigateToTab('clusters'); })}>
                <div className="stat-title">Total Clusters</div>
                <div className="stat-value" style={{ color: 'var(--accent-cyan)' }}>{totalClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-cyan-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); navigateToTab('clusters'); })}>
                <div className="stat-title">Healthy</div>
                <div className="stat-value" style={{ color: 'var(--color-emerald-500)' }}>{healthyClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-emerald-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); navigateToTab('incidents'); })}>
                <div className="stat-title">Warning</div>
                <div className="stat-value" style={{ color: 'var(--color-amber-500)' }}>{warningClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-amber-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); navigateToTab('incidents'); })}>
                <div className="stat-title">Critical</div>
                <div className="stat-value" style={{ color: 'var(--color-red-500)' }}>{criticalClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-red-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card stat-card-health" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); setShowScorecardModal(true); })}>
                <div>
                  <div className="stat-title">Fleet Health</div>
                  <div className="stat-value" style={{ color: totalClustersCount === 0 ? 'var(--text-muted)' : fleetHealthPct >= 80 ? 'var(--color-emerald-500)' : fleetHealthPct >= 50 ? 'var(--color-amber-500)' : 'var(--color-red-500)', fontSize: '1.8rem' }}>{totalClustersCount === 0 ? 'N/A' : `${fleetHealthPct}%`}</div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{totalClustersCount === 0 ? 'Awaiting Cluster Connection' : `${healthyClustersCount} of ${totalClustersCount} clusters healthy`}</div>
                </div>
                <svg width="60" height="60" viewBox="0 0 36 36">
                  <path stroke="rgba(var(--rgb-white), 0.1)" strokeWidth="3.5" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
                  <path stroke="var(--color-emerald-500)" strokeDasharray={`${fleetHealthPct}, 100`} strokeWidth="3.5" strokeLinecap="round" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
                </svg>
              </div>
            </div>
          );
        })()}

        {(() => {
          const overviewElement = (
            <OverviewPage
              widgetOrder={widgetOrder}
              setWidgetOrder={setWidgetOrder}
              draggedWidget={draggedWidget}
              setDraggedWidget={setDraggedWidget}
              filteredClusters={filteredClusters}
              clusters={clusters}
              searchQuery={searchQuery}
              setSelectedCluster={setSelectedCluster}
              setShowIncidentsModal={setShowIncidentsModal}
              onOpenShowcase={() => navigateToTab('showcase')}
              triggerToast={triggerToast}
            />
          );
          const showcaseElement = (
            <ShowcasePage
              filteredClusters={filteredClusters}
              searchQuery={searchQuery}
              setSelectedCluster={setSelectedCluster}
              onOpenPresentation={() => setShowPresentationModal(true)}
              onBackToOverview={() => navigateToTab('overview')}
            />
          );
          const clustersElement = (
            <ClustersPage
              filteredClusters={filteredClusters}
              searchQuery={searchQuery}
              setSearchQuery={setSearchQuery}
              setSelectedCluster={setSelectedCluster}
              setShowAddModal={setShowAddModal}
              handleDeleteCluster={handleDeleteCluster}
              handleDeleteAllClusters={handleDeleteAllClusters}
            />
          );
          const gitopsElement = <GitOpsPage clusters={clusters} setShowGitOpsModal={setShowGitOpsModal} />;
          const reportsElement = (
            <ReportsPage
              clusters={clusters}
              setShowReportModal={setShowReportModal}
              setShowCostRadarModal={setShowCostRadarModal}
            />
          );
          const incidentsElement = (
            <div className="zq-page-card">
              <h3 style={{ fontSize: '1.2rem', marginBottom: '16px' }}>Active Incident Audit Log</h3>
              <RecentIncidentsFeed
                searchQuery={searchQuery}
                clusters={clusters}
                onOpenIncidentsModal={() => { soundFx.playClick(); setShowIncidentsModal(true); }}
              />
            </div>
          );
          const podsElement = <PodsPage clusters={clusters} />;
          const nodesElement = <NodesPage clusters={clusters} />;
          const namespacesElement = <NamespacesView clusters={clusters} />;
          const resourcesElement = <ResourcesPage clusters={clusters} />;
          const alertsElement = (
            <AlertsPage
              alertPersona={alertPersona}
              setAlertPersona={setAlertPersona}
              clusters={clusters}
              handleSoundTest={handleSoundTest}
              triggerToast={triggerToast}
              user={user}
            />
          );
          const faqElement = (
            <FaqPage
              onOpenCopilot={() => {
                const fab = document.getElementById('ai-copilot-fab');
                if (fab) fab.click();
              }}
              onOpenDocs={() => setShowDocsModal(true)}
            />
          );
          const auditElement = <AuditPage />;
          const organizationElement = <OrgAdminPage user={user} triggerToast={triggerToast} />;
          const approvalsElement = <ApprovalsPage clusters={clusters} user={user} triggerToast={triggerToast} />;
          const settingsElement = (
            <SettingsPage
              user={user}
              retentionDays={retentionDays}
              setRetentionDays={setRetentionDays}
              handlePurgeMetrics={handlePurgeMetrics}
              onBackupRestored={fetchClusters}
              triggerToast={triggerToast}
            />
          );

          const tabElements = {
            overview: overviewElement,
            showcase: showcaseElement,
            clusters: clustersElement,
            gitops: gitopsElement,
            reports: reportsElement,
            incidents: incidentsElement,
            pods: podsElement,
            nodes: nodesElement,
            namespaces: namespacesElement,
            resources: resourcesElement,
            alerts: alertsElement,
            faq: faqElement,
            audit: auditElement,
            organization: organizationElement,
            approvals: approvalsElement,
            settings: settingsElement,
          };

          return (
            <Suspense fallback={<RouteFallback />}>
            <Routes>
              <Route path="/" element={tabElements[activeTab] || overviewElement} />
              <Route path="/overview" element={overviewElement} />
              <Route path="/showcase" element={showcaseElement} />
              <Route path="/clusters" element={clustersElement} />
              <Route path="/gitops" element={gitopsElement} />
              <Route path="/reports" element={reportsElement} />
              <Route path="/incidents" element={incidentsElement} />
              <Route path="/pods" element={podsElement} />
              <Route path="/nodes" element={nodesElement} />
              <Route path="/namespaces" element={namespacesElement} />
              <Route path="/resources" element={resourcesElement} />
              <Route path="/alerts" element={alertsElement} />
              <Route path="/faq" element={faqElement} />
              <Route path="/audit" element={auditElement} />
              <Route path="/organization" element={organizationElement} />
              <Route path="/approvals" element={approvalsElement} />
              <Route path="/settings" element={settingsElement} />
              <Route path="/auth/oidc/callback" element={overviewElement} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
            </Suspense>
          );
        })()}

      </main>

      {/* Conversational AI SRE Copilot Chat Window */}
      <AiChatWindow 
        clusters={clusters}
        triggerToast={triggerToast}
      />


      {/* Modals (lazy chunks; no fallback so nothing flashes while one loads) */}
      <Suspense fallback={null}>
      {selectedCluster && (
        <ClusterDetailModal 
          cluster={clusters.find(c => (c.cluster_id || c.id) === (selectedCluster.cluster_id || selectedCluster.id)) || selectedCluster} 
          onClose={() => setSelectedCluster(null)} 
          onDeleteCluster={handleDeleteCluster}
          onNavigateApprovals={() => {
            setSelectedCluster(null);
            navigateToTab('approvals');
          }}
        />
      )}

      {showAddModal && (
        <AddClusterModal 
          onClose={() => setShowAddModal(false)} 
          onSubmit={handleAddCluster} 
          onOpenDocs={() => setShowDocsModal(true)}
        />
      )}

      {showIncidentsModal && (
        <IncidentHistoryModal 
          user={user}
          onClose={() => setShowIncidentsModal(false)} 
        />
      )}

      {showCostRadarModal && (
        <CostRadarModal 
          onClose={() => setShowCostRadarModal(false)} 
        />
      )}

      {showScorecardModal && (
        <ScorecardModal 
          clusterId={selectedCluster?.cluster_id || selectedCluster?.id || clusters[0]?.cluster_id || clusters[0]?.id}
          onClose={() => setShowScorecardModal(false)} 
        />
      )}

      {showSecurityModal && (
        <SecurityAuditModal 
          onClose={() => setShowSecurityModal(false)} 
        />
      )}

      {showTerminalModal && (
        <TerminalModal 
          onClose={() => {
            setShowTerminalModal(false);
            if (openedFromSplash) {
              setOpenedFromSplash(false);
              setShowSplashTour(true);
            }
          }} 
        />
      )}

      {showDocsModal && (
        <DocsModal 
          onClose={() => {
            setShowDocsModal(false);
            if (openedFromSplash) {
              setOpenedFromSplash(false);
              setShowSplashTour(true);
            }
          }} 
        />
      )}

      {showPresentationModal && (
        <InteractiveDemoShowcase 
          onClose={() => {
            setShowPresentationModal(false);
            if (openedFromSplash) {
              setOpenedFromSplash(false);
              setShowSplashTour(true);
            }
          }}
        />
      )}

      {showSplashTour && (
        <SplashScreenModal 
          onClose={() => setShowSplashTour(false)}
          onOpenTerminal={() => {
            setOpenedFromSplash(true);
            setShowSplashTour(false);
            setShowTerminalModal(true);
          }}
          onOpenDocs={() => {
            setOpenedFromSplash(true);
            setShowSplashTour(false);
            setShowDocsModal(true);
          }}
          onOpenPresentation={() => {
            setOpenedFromSplash(true);
            setShowSplashTour(false);
            setShowPresentationModal(true);
          }}
        />
      )}

      {showGitOpsModal && (
        <GitOpsDriftModal 
          onClose={() => setShowGitOpsModal(false)}
          triggerToast={triggerToast}
        />
      )}

      {showReportModal && (
        <FleetReportModal 
          clusters={clusters}
          onClose={() => setShowReportModal(false)}
        />
      )}
      </Suspense>

      {showAuthModal && (
        <AuthModal 
          onClose={() => setShowAuthModal(false)} 
          onAuthSuccess={handleAuthSuccess}
        />
      )}
    </div>
  );
}
