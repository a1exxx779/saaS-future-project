import React, { useState, useEffect, useRef } from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import AiChatWindow from './components/AiChatWindow';
import ClusterDetailModal from './components/ClusterDetailModal';
import AddClusterModal from './components/AddClusterModal';
import IncidentHistoryModal from './components/IncidentHistoryModal';
import CostRadarModal from './components/CostRadarModal';
import ScorecardModal from './components/ScorecardModal';
import SecurityAuditModal from './components/SecurityAuditModal';
import AuthModal from './components/AuthModal';
import UpgradeModal from './components/UpgradeModal';
import TerminalModal from './components/TerminalModal';
import DocsModal from './components/DocsModal';
import SplashScreenModal from './components/SplashScreenModal';
import InteractiveDemoShowcase from './components/InteractiveDemoShowcase';
import GitOpsDriftModal from './components/GitOpsDriftModal';
import FleetReportModal from './components/FleetReportModal';
import NamespacesView from './components/NamespacesView';
import RecentIncidentsFeed from './components/RecentIncidentsFeed';

// Modular Page Components
import OverviewPage from './pages/OverviewPage';
import ClustersPage from './pages/ClustersPage';
import AlertsPage from './pages/AlertsPage';
import ApprovalsPage from './pages/ApprovalsPage';
import SettingsPage from './pages/SettingsPage';
import AuditPage from './pages/AuditPage';
import OrgAdminPage from './pages/OrgAdminPage';
import GitOpsPage from './pages/GitOpsPage';
import ReportsPage from './pages/ReportsPage';
import PodsPage from './pages/PodsPage';
import NodesPage from './pages/NodesPage';
import ResourcesPage from './pages/ResourcesPage';
import FaqPage from './pages/FaqPage';

// Custom Hooks
import { useClusters } from './hooks/useClusters';
import { useAlerts } from './hooks/useAlerts';
import { useUrlRouter } from './hooks/useUrlRouter';
import { Activity, Bot } from 'lucide-react';
import { soundFx } from './utils/audioFx';
import { apiFetch } from './api/client';

let _oidcCallbackHandled = false;

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedCluster, setSelectedCluster] = useState(null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [showIncidentsModal, setShowIncidentsModal] = useState(false);
  const [showCostRadarModal, setShowCostRadarModal] = useState(false);
  const [showScorecardModal, setShowScorecardModal] = useState(false);
  const [showSecurityModal, setShowSecurityModal] = useState(false);
  const [showUpgradeModal, setShowUpgradeModal] = useState(false);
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
    const saved = localStorage.getItem('zelqora_user');
    return saved ? JSON.parse(saved) : null;
  });
  const [token, setToken] = useState(() => localStorage.getItem('zelqora_token'));

  // Drag and Drop Widget Ordering State
  const [widgetOrder, setWidgetOrder] = useState(() => {
    const saved = localStorage.getItem('zelqora_widget_order');
    return saved ? JSON.parse(saved) : ['orbit_feed', 'matrix_map'];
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

  const {
    sirenActive,
    slackUrl,
    setSlackUrl,
    alertPersona,
    setAlertPersona,
    retentionDays,
    setRetentionDays,
    handleSoundTest,
    handlePurgeMetrics
  } = useAlerts(clusters, triggerToast);


  // Handle OIDC SSO callback redirect (/auth/oidc/callback?code=...&state=...)
  useEffect(() => {
    if (_oidcCallbackHandled || window.location.pathname !== '/auth/oidc/callback') return;
    _oidcCallbackHandled = true;
    const params = new URLSearchParams(window.location.search);
    const code = params.get('code');
    const state = params.get('state');
    const errParam = params.get('error_description') || params.get('error');
    window.history.replaceState({}, document.title, '/');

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
  }, []);

  // Global Keyboard Shortcuts
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (searchInputRef.current) {
          searchInputRef.current.focus();
        }
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault();
        setShowTerminalModal((prev) => !prev);
      }
      if (e.key === 'Escape') {
        setSelectedCluster(null);
        setShowAddModal(false);
        setShowIncidentsModal(false);
        setShowCostRadarModal(false);
        setShowScorecardModal(false);
        setShowSecurityModal(false);
        setShowUpgradeModal(false);
        setShowTerminalModal(false);
        setShowDocsModal(false);
        setShowPresentationModal(false);
        setShowGitOpsModal(false);
        setShowReportModal(false);
        setShowAuthModal(false);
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

  const filteredClusters = clusters.filter(c => 
    c.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    c.provider.toLowerCase().includes(searchQuery.toLowerCase()) ||
    c.overall_status.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className={`app-layout ${sirenActive ? 'siren-active' : ''}`}>
      {/* Left Navigation Sidebar */}
      <Sidebar activeTab={activeTab} setActiveTab={(tab) => { soundFx.playClick(); navigateToTab(tab); }} />

      {/* Main View Area */}
      <main className="main-content">
        <Header 
          user={user}
          clustersCount={clusters.length}
          onRefresh={fetchClusters} 
          onBackToOverview={() => navigateToTab('overview')}
          onOpenAddModal={() => setShowAddModal(true)} 
          onOpenIncidentsModal={() => setShowIncidentsModal(true)}
          onOpenCostRadarModal={() => setShowCostRadarModal(true)}
          onOpenScorecardModal={() => setShowScorecardModal(true)}
          onOpenSecurityModal={() => setShowSecurityModal(true)}
          onOpenUpgradeModal={() => setShowUpgradeModal(true)}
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
          <div style={{
            position: 'fixed',
            top: '24px',
            right: '24px',
            background: alertToast.type === 'error' ? 'rgba(239, 68, 68, 0.95)' : 'rgba(15, 23, 42, 0.95)',
            border: `1px solid ${alertToast.type === 'error' ? '#EF4444' : 'var(--accent-purple)'}`,
            color: '#FFFFFF',
            padding: '14px 20px',
            borderRadius: '10px',
            boxShadow: '0 10px 30px rgba(239, 68, 68, 0.5)',
            zIndex: 2000,
            fontWeight: 600,
            display: 'flex',
            alignItems: 'center',
            gap: '10px'
          }}>
            <Activity size={18} color={alertToast.type === 'error' ? '#FFFFFF' : 'var(--accent-cyan)'} />
            {alertToast.msg}
          </div>
        )}

        {/* Top Summary Banner */}
        {(() => {
          const totalClustersCount = clusters.length;
          const criticalClustersCount = clusters.filter(c => c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2 || ((c.ready_nodes || 0) < (c.total_nodes || 0) && (c.total_nodes || 0) > 0)).length;
          const warningClustersCount = clusters.filter(c => (c.overall_status === 'Warning' || ((c.problematic_pods_count || 0) > 0 && (c.problematic_pods_count || 0) <= 2)) && c.overall_status !== 'Critical').length;
          const healthyClustersCount = clusters.filter(c => c.overall_status === 'Healthy' && (c.problematic_pods_count || 0) === 0 && (c.ready_nodes || 0) > 0).length;
          const fleetHealthPct = totalClustersCount === 0 ? 100 : Math.round((healthyClustersCount / totalClustersCount) * 100);

          return (
            <div className="stats-banner">
              <div className="stat-card" style={{ gridColumn: 'span 2', cursor: 'pointer' }} onClick={() => { soundFx.playClick(); navigateToTab('overview'); }}>
                <div className="stat-title">Fleet Universe</div>
                <div className="stat-value" style={{ color: '#FFFFFF', fontSize: '1.8rem' }}>
                  Real-time Health
                </div>
                <div className="stat-desc" style={{ color: 'var(--text-muted)' }}>
                  Monitoring {totalClustersCount} clusters across Azure AKS, AWS EKS, OpenShift & Private VNets
                </div>
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); navigateToTab('clusters'); }}>
                <div className="stat-title">Total Clusters</div>
                <div className="stat-value" style={{ color: 'var(--accent-cyan)' }}>{totalClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, #06B6D4, transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); navigateToTab('clusters'); }}>
                <div className="stat-title">Healthy</div>
                <div className="stat-value" style={{ color: '#10B981' }}>{healthyClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, #10B981, transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); navigateToTab('incidents'); }}>
                <div className="stat-title">Warning</div>
                <div className="stat-value" style={{ color: '#F59E0B' }}>{warningClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, #F59E0B, transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); navigateToTab('incidents'); }}>
                <div className="stat-title">Critical</div>
                <div className="stat-value" style={{ color: '#EF4444' }}>{criticalClustersCount}</div>
                <div style={{ height: '4px', background: 'linear-gradient(90deg, #EF4444, transparent)', borderRadius: '2px', marginTop: '6px' }} />
              </div>

              <div className="stat-card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setShowScorecardModal(true); }}>
                <div>
                  <div className="stat-title">Fleet Health</div>
                  <div className="stat-value" style={{ color: '#10B981', fontSize: '1.8rem' }}>{fleetHealthPct}%</div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{totalClustersCount === 0 ? 'Awaiting Cluster Connection' : 'Exceeding SLA Target'}</div>
                </div>
                <svg width="60" height="60" viewBox="0 0 36 36">
                  <path stroke="rgba(255,255,255,0.1)" strokeWidth="3.5" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
                  <path stroke="#10B981" strokeDasharray={`${fleetHealthPct}, 100`} strokeWidth="3.5" strokeLinecap="round" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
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
              setSearchQuery={setSearchQuery}
              setSelectedCluster={setSelectedCluster}
              setShowIncidentsModal={setShowIncidentsModal}
              triggerToast={triggerToast}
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
          const reportsElement = <ReportsPage clusters={clusters} setShowReportModal={setShowReportModal} />;
          const incidentsElement = (
            <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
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
              slackUrl={slackUrl}
              setSlackUrl={setSlackUrl}
              alertPersona={alertPersona}
              setAlertPersona={setAlertPersona}
              clusters={clusters}
              handleSoundTest={handleSoundTest}
              triggerToast={triggerToast}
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
          const approvalsElement = <ApprovalsPage clusters={clusters} triggerToast={triggerToast} />;
          const settingsElement = (
            <SettingsPage
              retentionDays={retentionDays}
              setRetentionDays={setRetentionDays}
              handlePurgeMetrics={handlePurgeMetrics}
              triggerToast={triggerToast}
            />
          );

          const tabElements = {
            overview: overviewElement,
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
            <Routes>
              <Route path="/" element={tabElements[activeTab] || overviewElement} />
              <Route path="/overview" element={overviewElement} />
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
          );
        })()}

      </main>

      {/* Conversational AI SRE Copilot Chat Window */}
      <AiChatWindow 
        clusters={clusters}
        triggerToast={triggerToast}
        onOpenTerminal={() => setShowTerminalModal(true)}
        onOpenReport={() => setShowReportModal(true)}
      />


      {/* Modals */}
      {selectedCluster && (
        <ClusterDetailModal 
          cluster={clusters.find(c => (c.cluster_id || c.id) === (selectedCluster.cluster_id || selectedCluster.id)) || selectedCluster} 
          onClose={() => setSelectedCluster(null)} 
          onDeleteCluster={handleDeleteCluster}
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
          clusterId={clusters[0]?.cluster_id || clusters[0]?.id}
          onClose={() => setShowScorecardModal(false)} 
        />
      )}

      {showSecurityModal && (
        <SecurityAuditModal 
          onClose={() => setShowSecurityModal(false)} 
        />
      )}

      {showUpgradeModal && (
        <UpgradeModal 
          onClose={() => setShowUpgradeModal(false)} 
          onUpgradeSuccess={(plan) => triggerToast(`🎉 Enterprise trial activated for ${plan.toUpperCase()} plan!`, "success")}
        />
      )}

      {showTerminalModal && (
        <TerminalModal 
          clusters={clusters}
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
          onOpenTerminal={() => {
            setShowPresentationModal(false);
            setShowTerminalModal(true);
          }}
          onOpenUpgrade={() => {
            setShowPresentationModal(false);
            setShowUpgradeModal(true);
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
        />
      )}

      {showReportModal && (
        <FleetReportModal 
          clusters={clusters}
          onClose={() => setShowReportModal(false)}
        />
      )}

      {showAuthModal && (
        <AuthModal 
          onClose={() => setShowAuthModal(false)} 
          onAuthSuccess={handleAuthSuccess}
        />
      )}
    </div>
  );
}
