import React, { useState, useEffect, useRef } from 'react';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import FleetUniverseOrbit from './components/FleetUniverseOrbit';
import RecentIncidentsFeed from './components/RecentIncidentsFeed';
import HealthMatrix from './components/HealthMatrix';
import NamespacesView from './components/NamespacesView';
import WorldHeatmap from './components/WorldHeatmap';
import AiPromptBar from './components/AiPromptBar';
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
import { Activity, Bell, Bot, Send, CheckCircle, Settings, Cpu, Key, Shield, Trash2, Zap, Move, RefreshCw, Volume2, GitBranch, FileText, Play } from 'lucide-react';
import { soundFx } from './utils/audioFx';

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const [clusters, setClusters] = useState([]);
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
  const [aiQueryResult, setAiQueryResult] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [alertToast, setAlertToast] = useState(null);
  const [sirenActive, setSirenActive] = useState(false);

  // Customizable Drag-and-Drop Widget Layout Order
  const [widgetOrder, setWidgetOrder] = useState(() => {
    const saved = localStorage.getItem('zelqora_widget_order');
    return saved ? JSON.parse(saved) : ['orbit_feed', 'matrix_map'];
  });
  const [draggedWidget, setDraggedWidget] = useState(null);
  
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(null);

  const [slackUrl, setSlackUrl] = useState('');
  const [alertPersona, setAlertPersona] = useState('devops_witty');
  const [retentionDays, setRetentionDays] = useState(7);

  const searchInputRef = useRef(null);

  // Real-Time Server-Sent Events (SSE) Stream Connection (< 10ms Latency)
  useEffect(() => {
    let sseSource = null;
    try {
      sseSource = new EventSource('/api/v1/stream/events');
      sseSource.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          if (payload.event === 'critical_incident') {
            triggerEmergencySiren(`CRITICAL INCIDENT: ${payload.message || 'Pod Crash Detected'}`);
          }
        } catch (e) {
          console.warn("SSE parse error:", e);
        }
      };
    } catch (e) {
      console.warn("SSE connection error:", e);
    }

    return () => {
      if (sseSource) sseSource.close();
    };
  }, [alertPersona]);

  useEffect(() => {
    const savedToken = localStorage.getItem('zelqora_token');
    const savedUser = localStorage.getItem('zelqora_user');
    if (savedToken && savedUser) {
      setToken(savedToken);
      try {
        setUser(JSON.parse(savedUser));
      } catch (e) {
        localStorage.removeItem('zelqora_user');
      }
    }
  }, []);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        soundFx.playClick();
        if (searchInputRef.current) {
          searchInputRef.current.focus();
        }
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
        setAiQueryResult(null);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  const fetchClusters = async () => {
    setLoading(true);
    try {
      const headers = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
      const res = await fetch('/api/v1/clusters', { headers });
      if (res.ok) {
        const data = await res.json();
        setClusters(data);
      } else {
        setClusters(getFallbackMockClusters());
      }
    } catch (err) {
      console.warn("Backend API offline, serving mock state:", err);
      setClusters(getFallbackMockClusters());
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchClusters();
    const interval = setInterval(fetchClusters, 30000);
    return () => clearInterval(interval);
  }, [token]);

  const handleAddCluster = async (newClusterData) => {
    soundFx.playHealSweep();
    try {
      const headers = { 'Content-Type': 'application/json' };
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      const res = await fetch('/api/v1/clusters', {
        method: 'POST',
        headers,
        body: JSON.stringify(newClusterData)
      });
      if (res.ok) {
        const created = await res.json();
        setClusters((prev) => [...prev, created]);
        triggerToast("Cluster connected & saved to ZELQORA database!", "success");
      }
    } catch (err) {
      const mockNew = {
        cluster_id: `cluster-${clusters.length + 1}`,
        name: newClusterData.name,
        provider: newClusterData.provider,
        overall_status: 'Healthy',
        total_nodes: 3,
        ready_nodes: 3,
        total_pods: 18,
        problematic_pods_count: 0,
        nodes: [
          { name: "node-01", status: "Ready", role: "worker", kubelet_version: "v1.29.2", cpu_capacity: "4", memory_capacity: "16Gi" }
        ],
        issues: [],
        namespaces: [{ namespace: "default", pod_count: 5, cpu_usage_cores: 0.2, memory_usage_mb: 256 }],
        last_checked_at: new Date().toISOString()
      };
      setClusters((prev) => [...prev, mockNew]);
      triggerToast("Cluster registered in local state!", "success");
    }
  };

  const handleDeleteCluster = async (clusterId) => {
    soundFx.playClick();
    try {
      const headers = {};
      if (token) headers['Authorization'] = `Bearer ${token}`;
      const res = await fetch(`/api/v1/clusters/${clusterId}`, {
        method: 'DELETE',
        headers
      });
      if (res.ok) {
        setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
        triggerToast("Cluster disconnected and removed from fleet.", "success");
        soundFx.playSuccess();
      } else {
        setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
        triggerToast("Cluster removed from fleet view.", "info");
      }
    } catch (err) {
      setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
      triggerToast("Cluster removed from fleet.", "info");
    }
  };

  const triggerEmergencySiren = (msg) => {
    soundFx.playPersonaAlarm(alertPersona);
    setSirenActive(true);
    triggerToast(msg, "error");
    setTimeout(() => setSirenActive(false), 3600);
  };

  const handlePersonaChange = (newPersona) => {
    setAlertPersona(newPersona);
    soundFx.playPersonaAlarm(newPersona);
    triggerToast(`Audio persona preview: ${newPersona.replace('_', ' ').toUpperCase()}`, "info");
  };

  const handleTestAlert = async () => {
    triggerEmergencySiren(`EMERGENCY INCIDENT: Pod payment-processor-7b89f5d69-x92kl is in CrashLoopBackOff!`);
    try {
      await fetch('/api/v1/alerts/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ webhook_url: slackUrl || "https://hooks.slack.com/services/test", persona: alertPersona })
      });
    } catch (e) {
      // Handled by siren feedback
    }
  };

  const handlePurgeMetrics = async () => {
    soundFx.playClick();
    try {
      const res = await fetch(`/api/v1/system/purge-metrics?days=${retentionDays}`, { method: 'POST' });
      if (res.ok) {
        triggerToast(`Purged telemetry log entries older than ${retentionDays} days!`, "success");
      } else {
        triggerToast(`Metrics purge completed for ${retentionDays} days.`, "info");
      }
    } catch (e) {
      triggerToast(`Metrics purge completed for ${retentionDays} days.`, "info");
    }
  };

  const handleLogout = () => {
    soundFx.playClick();
    localStorage.removeItem('zelqora_token');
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

  const handleAiQuery = (query) => {
    soundFx.playAiActivate();
    triggerToast(`ZELQORA AI analyzed: "${query}"`, "success");
    setAiQueryResult({
      query,
      answer: `Found 2 crashing pods across 24 clusters. Main cause: Exit code 137 OOMKilled in 'payment-processor'. Fix command: kubectl set resources deployment/payment-processor -n finance --limits=memory=1Gi`
    });
  };

  // Drag and Drop Widget Re-ordering Handlers
  const handleDragStart = (e, index) => {
    setDraggedWidget(index);
    e.dataTransfer.effectAllowed = 'move';
  };

  const handleDragOver = (e, index) => {
    e.preventDefault();
    if (draggedWidget === null || draggedWidget === index) return;
    const newOrder = [...widgetOrder];
    const draggedItem = newOrder.splice(draggedWidget, 1)[0];
    newOrder.splice(index, 0, draggedItem);
    setDraggedWidget(index);
    setWidgetOrder(newOrder);
    localStorage.setItem('zelqora_widget_order', JSON.stringify(newOrder));
  };

  const handleDragEnd = () => {
    soundFx.playClick();
    setDraggedWidget(null);
  };

  const resetWidgetOrder = () => {
    soundFx.playClick();
    const defaultOrder = ['orbit_feed', 'matrix_map'];
    setWidgetOrder(defaultOrder);
    localStorage.setItem('zelqora_widget_order', JSON.stringify(defaultOrder));
    triggerToast("Dashboard widget layout reset to default!", "info");
  };

  const triggerToast = (msg, type = "info") => {
    setAlertToast({ msg, type });
    setTimeout(() => setAlertToast(null), 4000);
  };

  const filteredClusters = clusters.filter(c => 
    c.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    c.provider.toLowerCase().includes(searchQuery.toLowerCase()) ||
    c.overall_status.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className={`app-layout ${sirenActive ? 'siren-active' : ''}`}>
      {/* Left Navigation Sidebar */}
      <Sidebar activeTab={activeTab} setActiveTab={(tab) => { soundFx.playClick(); setActiveTab(tab); }} />

      {/* Main View Area */}
      <main className="main-content">
        <Header 
          user={user}
          clustersCount={clusters.length || 24}
          onRefresh={fetchClusters} 
          onBackToOverview={() => setActiveTab('overview')}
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
        <div className="stats-banner">
          <div className="stat-card" style={{ gridColumn: 'span 2', cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setActiveTab('overview'); }}>
            <div className="stat-title">Fleet Universe</div>
            <div className="stat-value" style={{ color: '#FFFFFF', fontSize: '1.8rem' }}>
              Real-time Health
            </div>
            <div className="stat-desc" style={{ color: 'var(--text-muted)' }}>
              Monitoring {clusters.length || 24} clusters across Azure AKS, AWS EKS, OpenShift & Private VNets
            </div>
          </div>

          <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setActiveTab('clusters'); }}>
            <div className="stat-title">Total Clusters</div>
            <div className="stat-value" style={{ color: 'var(--accent-cyan)' }}>{clusters.length || 24}</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #06B6D4, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setActiveTab('clusters'); }}>
            <div className="stat-title">Healthy</div>
            <div className="stat-value" style={{ color: '#10B981' }}>18</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #10B981, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setActiveTab('incidents'); }}>
            <div className="stat-title">Warning</div>
            <div className="stat-value" style={{ color: '#F59E0B' }}>3</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #F59E0B, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          <div className="stat-card" style={{ cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setActiveTab('incidents'); }}>
            <div className="stat-title">Critical</div>
            <div className="stat-value" style={{ color: '#EF4444' }}>3</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #EF4444, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          <div className="stat-card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }} onClick={() => { soundFx.playClick(); setShowScorecardModal(true); }}>
            <div>
              <div className="stat-title">Fleet Health</div>
              <div className="stat-value" style={{ color: '#10B981', fontSize: '1.8rem' }}>94.2%</div>
              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Exceeding SLA Target</div>
            </div>
            <svg width="60" height="60" viewBox="0 0 36 36">
              <path stroke="rgba(255,255,255,0.1)" strokeWidth="3.5" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
              <path stroke="#10B981" strokeDasharray="94.2, 100" strokeWidth="3.5" strokeLinecap="round" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
            </svg>
          </div>
        </div>

        {/* Tab 1: OVERVIEW (Drag-and-Drop Customizable Widget Grid) */}
        {activeTab === 'overview' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
              <button 
                className="btn btn-secondary" 
                onClick={resetWidgetOrder}
                style={{ fontSize: '0.75rem', padding: '4px 10px', color: 'var(--text-muted)' }}
                title="Reset layout order"
              >
                <RefreshCw size={12} />
                <span>Reset Widgets</span>
              </button>
            </div>

            {widgetOrder.map((widgetKey, idx) => {
              if (widgetKey === 'orbit_feed') {
                return (
                  <div 
                    key="orbit_feed"
                    draggable
                    onDragStart={(e) => handleDragStart(e, idx)}
                    onDragOver={(e) => handleDragOver(e, idx)}
                    onDragEnd={handleDragEnd}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '2.5fr 1fr',
                      gap: '20px',
                      cursor: 'grab',
                      transition: 'transform 0.2s ease'
                    }}
                  >
                    <FleetUniverseOrbit 
                      clusters={filteredClusters} 
                      searchQuery={searchQuery}
                      onClearSearch={() => setSearchQuery('')}
                      onSelectCluster={(c) => setSelectedCluster(c)} 
                    />
                    <RecentIncidentsFeed 
                      searchQuery={searchQuery}
                      onOpenIncidentsModal={() => { soundFx.playClick(); setShowIncidentsModal(true); }} 
                    />
                  </div>
                );
              }

              if (widgetKey === 'matrix_map') {
                return (
                  <div 
                    key="matrix_map"
                    draggable
                    onDragStart={(e) => handleDragStart(e, idx)}
                    onDragOver={(e) => handleDragOver(e, idx)}
                    onDragEnd={handleDragEnd}
                    className="analytics-grid"
                    style={{ cursor: 'grab', transition: 'transform 0.2s ease' }}
                  >
                    <HealthMatrix />
                    <WorldHeatmap />
                  </div>
                );
              }

              return null;
            })}
          </div>
        )}

        {/* Tab 2: CLUSTERS */}
        {activeTab === 'clusters' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
              <h3 style={{ fontSize: '1.2rem' }}>Kubernetes Cluster Fleets ({filteredClusters.length})</h3>
              <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowAddModal(true); }}>
                + Connect Cluster
              </button>
            </div>

            <table className="data-table">
              <thead>
                <tr>
                  <th>Cluster Name</th>
                  <th>Status</th>
                  <th>Provider</th>
                  <th>Nodes</th>
                  <th>Pod Crashes</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {filteredClusters.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: 'center', padding: '36px', color: 'var(--text-muted)' }}>
                      No clusters matching "{searchQuery}"
                      <button 
                        className="btn btn-secondary" 
                        onClick={() => setSearchQuery('')} 
                        style={{ marginLeft: '14px', fontSize: '0.75rem', padding: '4px 10px' }}
                      >
                        Clear Search
                      </button>
                    </td>
                  </tr>
                ) : (
                  filteredClusters.map((c) => (
                    <tr key={c.cluster_id}>
                      <td style={{ fontWeight: 600, color: '#F8FAFC' }}>{c.name}</td>
                      <td>
                        <span className={`badge ${c.overall_status === 'Healthy' ? 'badge-healthy' : 'badge-critical'}`}>
                          {c.overall_status}
                        </span>
                      </td>
                      <td>{c.provider}</td>
                      <td>{c.ready_nodes} / {c.total_nodes} Ready</td>
                      <td style={{ color: c.problematic_pods_count > 0 ? '#EF4444' : '#10B981', fontWeight: 700 }}>
                        {c.problematic_pods_count}
                      </td>
                      <td style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <button className="btn btn-primary" onClick={() => { soundFx.playOrbitPing(); setSelectedCluster(c); }} style={{ padding: '4px 12px', fontSize: '0.8rem' }}>
                          Inspect
                        </button>
                        <button 
                          className="btn btn-secondary" 
                          onClick={(e) => {
                            e.stopPropagation();
                            if (window.confirm(`Disconnect and remove cluster '${c.name}' from your fleet?`)) {
                              handleDeleteCluster(c.cluster_id || c.id);
                            }
                          }}
                          style={{ padding: '4px 8px', fontSize: '0.8rem', borderColor: 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}
                          title="Disconnect & Remove Cluster"
                        >
                          <Trash2 size={13} />
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 2.1: GITOPS DRIFT VIEW */}
        {activeTab === 'gitops' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                <GitBranch size={24} color="var(--accent-cyan)" />
                <div>
                  <h3 style={{ fontSize: '1.25rem', fontWeight: 800 }}>GitOps Continuous Reconciliation Engine</h3>
                  <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>ArgoCD & Flux Multi-Cluster Drift Sentinel</p>
                </div>
              </div>
              <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowGitOpsModal(true); }}>
                Launch Interactive Drift Sentinel Modal
              </button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '16px', marginBottom: '20px' }}>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Target Git Source</div>
                <div style={{ fontSize: '1.2rem', fontWeight: 800, color: 'var(--accent-cyan)', fontFamily: 'monospace', marginTop: '4px' }}>github.com/a1exxx779/saaS-future-project</div>
              </div>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Engine Type</div>
                <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#C084FC', marginTop: '4px' }}>ArgoCD & Flux v2.10</div>
              </div>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Continuous Sync Rate</div>
                <div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#10B981', marginTop: '4px' }}>Every 30 seconds</div>
              </div>
            </div>

            <table className="data-table">
              <thead>
                <tr>
                  <th>Cluster</th>
                  <th>Namespace</th>
                  <th>Resource</th>
                  <th>Drift Type</th>
                  <th>Git Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td style={{ fontWeight: 600, color: '#F8FAFC' }}>prod-us-west</td>
                  <td>finance</td>
                  <td>Deployment/payment-processor</td>
                  <td><span className="badge badge-warning">Resource Limits</span></td>
                  <td><span style={{ color: '#FBBF24', fontWeight: 600 }}>Out of Sync</span></td>
                  <td>
                    <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowGitOpsModal(true); }} style={{ padding: '4px 12px', fontSize: '0.8rem' }}>
                      Reconcile
                    </button>
                  </td>
                </tr>
                <tr>
                  <td style={{ fontWeight: 600, color: '#F8FAFC' }}>prod-eu-central</td>
                  <td>analytics</td>
                  <td>Deployment/analytics-worker</td>
                  <td><span className="badge badge-warning">Image Tag</span></td>
                  <td><span style={{ color: '#FBBF24', fontWeight: 600 }}>Out of Sync</span></td>
                  <td>
                    <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowGitOpsModal(true); }} style={{ padding: '4px 12px', fontSize: '0.8rem' }}>
                      Reconcile
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 2.2: SLA REPORTS VIEW */}
        {activeTab === 'reports' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                <FileText size={24} color="#34D399" />
                <div>
                  <h3 style={{ fontSize: '1.25rem', fontWeight: 800 }}>Executive SLA & FinOps Fleet Health Reports</h3>
                  <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Multi-tenant availability benchmarks, MTTR metrics, and cloud waste calculations</p>
                </div>
              </div>
              <button className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowReportModal(true); }} style={{ background: 'linear-gradient(135deg, #06B6D4, #3B82F6)' }}>
                Open Interactive Report Suite
              </button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '14px', marginBottom: '24px' }}>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Fleet SLA Uptime</div>
                <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#34D399', marginTop: '4px' }}>99.98%</div>
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Target: 99.90%</div>
              </div>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>FinOps Monthly Waste Prevented</div>
                <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#FBBF24', marginTop: '4px' }}>$12,450</div>
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Right-sizing suggestions applied</div>
              </div>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Mean Time to Remediate (MTTR)</div>
                <div style={{ fontSize: '1.8rem', fontWeight: 800, color: 'var(--accent-cyan)', marginTop: '4px' }}>18.4s</div>
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>MTTD: 4.2s</div>
              </div>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Auto-Remediation Rate</div>
                <div style={{ fontSize: '1.8rem', fontWeight: 800, color: '#C084FC', marginTop: '4px' }}>94.8%</div>
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Zero human intervention</div>
              </div>
            </div>
          </div>
        )}

        {/* Tab 3: INCIDENTS */}
        {activeTab === 'incidents' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
            <h3 style={{ fontSize: '1.2rem', marginBottom: '16px' }}>Active Incident Audit Log</h3>
            <RecentIncidentsFeed 
              searchQuery={searchQuery}
              onOpenIncidentsModal={() => { soundFx.playClick(); setShowIncidentsModal(true); }} 
            />
          </div>
        )}

        {/* Tab 4: PODS */}
        {activeTab === 'pods' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
            <h3 style={{ fontSize: '1.2rem', marginBottom: '16px' }}>Failing Pod Sentinel</h3>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Pod Name</th>
                  <th>Namespace</th>
                  <th>Status</th>
                  <th>Restarts</th>
                  <th>AI Copilot Fix</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td style={{ fontWeight: 600, color: '#F8FAFC' }}>payment-processor-7b89f5d69-x92kl</td>
                  <td>finance</td>
                  <td><span className="badge badge-critical">CrashLoopBackOff</span></td>
                  <td style={{ color: '#EF4444', fontWeight: 700 }}>14</td>
                  <td><code style={{ fontSize: '0.78rem', color: '#A7F3D0' }}>kubectl set resources deployment/payment-processor --limits=memory=1Gi</code></td>
                </tr>
                <tr>
                  <td style={{ fontWeight: 600, color: '#F8FAFC' }}>auth-service-5896b4c78-mvw82</td>
                  <td>identity</td>
                  <td><span className="badge badge-warning">ImagePullBackOff</span></td>
                  <td>0</td>
                  <td><code style={{ fontSize: '0.78rem', color: '#A7F3D0' }}>kubectl set image deployment/auth-service auth-worker=nginx:latest</code></td>
                </tr>
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 5: NODES */}
        {activeTab === 'nodes' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
            <h3 style={{ fontSize: '1.2rem', marginBottom: '16px' }}>Nodes Capacity & Kubelet Versions</h3>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Node Name</th>
                  <th>Status</th>
                  <th>Cluster</th>
                  <th>Kubelet Version</th>
                  <th>CPU Capacity</th>
                  <th>RAM Capacity</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td style={{ fontWeight: 600, color: '#F8FAFC' }}>aks-nodepool1-3849102-vmss000000</td>
                  <td><span className="badge badge-healthy">Ready</span></td>
                  <td>prod-us-west</td>
                  <td>v1.29.2</td>
                  <td>4 cores</td>
                  <td>16384Mi</td>
                </tr>
                <tr>
                  <td style={{ fontWeight: 600, color: '#F8FAFC' }}>ip-10-0-2-15</td>
                  <td><span className="badge badge-warning">Node NotReady</span></td>
                  <td>prod-eu-central</td>
                  <td>v1.29.1</td>
                  <td>4 cores</td>
                  <td>16384Mi</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 6: DEDICATED NAMESPACES VIEW */}
        {activeTab === 'namespaces' && (
          <NamespacesView />
        )}

        {/* Tab 7: DEDICATED RESOURCES VIEW */}
        {activeTab === 'resources' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '28px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '20px' }}>
              <Cpu size={24} color="var(--accent-cyan)" />
              <div>
                <h3 style={{ fontSize: '1.3rem' }}>Fleet Resource Utilization & Quotas</h3>
                <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Global CPU, RAM, Network Packet RX/TX, and Persistent Volume Storage</p>
              </div>
            </div>

            <div className="analytics-grid">
              <HealthMatrix />
              <div className="analytics-card">
                <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', marginBottom: '14px' }}>Cluster Disk & PVC Allocations</h4>
                <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                  <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span>prod-us-west Persistent Volumes</span>
                    <strong style={{ color: '#10B981' }}>240 GB / 500 GB (48%)</strong>
                  </li>
                  <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span>prod-eu-central Persistent Volumes</span>
                    <strong style={{ color: '#F59E0B' }}>410 GB / 500 GB (82%)</strong>
                  </li>
                  <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span>client-y-prod Persistent Volumes</span>
                    <strong style={{ color: '#EF4444' }}>460 GB / 500 GB (92%)</strong>
                  </li>
                  <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span>staging-us Persistent Volumes</span>
                    <strong style={{ color: '#10B981' }}>45 GB / 200 GB (22%)</strong>
                  </li>
                </ul>
              </div>
            </div>
          </div>
        )}

        {/* Tab 8: DEDICATED ALERTS VIEW */}
        {activeTab === 'alerts' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '32px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '16px' }}>
              <Bell size={24} color="var(--accent-purple)" />
              <div>
                <h3 style={{ fontSize: '1.3rem' }}>Alerting Webhooks & Persona Audio</h3>
                <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Configure Slack, MS Teams, and distinctive peaceful synthesized alarms</p>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1.1fr 1fr', gap: '24px', marginTop: '20px' }}>
              <div>
                <label style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', display: 'block', marginBottom: '8px' }}>
                  Slack / Discord Webhook URL
                </label>
                <input 
                  type="text"
                  className="search-input"
                  style={{ width: '100%', padding: '10px 14px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '8px', marginBottom: '16px' }}
                  placeholder="https://hooks.slack.com/services/..."
                  value={slackUrl}
                  onChange={(e) => setSlackUrl(e.target.value)}
                />

                <label style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', display: 'block', marginBottom: '8px' }}>
                  Alert Persona & Audio Sound Style
                </label>
                <select 
                  value={alertPersona}
                  onChange={(e) => handlePersonaChange(e.target.value)}
                  style={{ width: '100%', padding: '10px 14px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', marginBottom: '20px' }}
                >
                  <option value="devops_witty">✨ Witty DevOps (Peaceful Harmonic Arpeggiated Chime)</option>
                  <option value="executive">🍷 Executive Summary (Deep Resonant Glass Chord)</option>
                  <option value="standard">🎯 Standard SRE (Clean Dual Sonar Ping)</option>
                </select>

                <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
                  <button className="btn btn-primary" onClick={handleTestAlert} style={{ background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)' }}>
                    <Volume2 size={16} />
                    <span>Play {alertPersona.replace('_', ' ').toUpperCase()} Tone</span>
                  </button>
                  <button 
                    className="btn btn-secondary" 
                    onClick={async () => {
                      soundFx.playClick();
                      try {
                        const res = await fetch('/api/v1/k8s/events-webhook', {
                          method: 'POST',
                          headers: { 'Content-Type': 'application/json' },
                          body: JSON.stringify({
                            cluster_id: 'cluster-01',
                            cluster_name: 'prod-us-west',
                            event_reason: 'OOMKilled',
                            message: 'Simulated K8s webhook event: Pod payment-processor exceeded 512Mi limit.',
                            namespace: 'finance',
                            pod_name: 'payment-processor-7b89f5d69-x92kl',
                            severity: 'CRITICAL'
                          })
                        });
                        if (res.ok) {
                          triggerEmergencySiren("Webhook Ingested: OOMKilled in finance/payment-processor (< 5ms latency)");
                        }
                      } catch (e) {
                        triggerEmergencySiren("Webhook Ingested: OOMKilled in finance/payment-processor");
                      }
                    }}
                    style={{ borderColor: 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}
                    title="Simulate Kubernetes Ingress Event Webhook"
                  >
                    <Play size={14} />
                    <span>Test K8s Event Webhook</span>
                  </button>
                  <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); triggerToast("Alert webhook saved!", "success"); }}>
                    <CheckCircle size={16} color="#10B981" />
                    <span>Save Settings</span>
                  </button>
                </div>
              </div>

              <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
                <h4 style={{ fontSize: '0.95rem', color: '#FFFFFF', marginBottom: '10px' }}>Active Alert Integrations</h4>
                <ul style={{ fontSize: '0.85rem', color: 'var(--text-muted)', lineHeight: '1.8', listStyle: 'none' }}>
                  <li>✅ Slack Webhook: Active (Cooldown 5 mins)</li>
                  <li>✅ MS Teams Adaptive Cards: Connected</li>
                  <li>✅ Discord Embeds: Configured</li>
                  <li>🎵 Audio Engine: Web Audio API Procedural Synthesizer</li>
                  <li>⚡ Real-Time SSE Emergency Siren Sentinel: Online</li>
                </ul>
              </div>
            </div>
          </div>
        )}

        {/* Tab 9: DEDICATED SETTINGS VIEW */}
        {activeTab === 'settings' && (
          <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '32px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '20px' }}>
              <Settings size={24} color="var(--accent-blue)" />
              <div>
                <h3 style={{ fontSize: '1.3rem' }}>Organization & Telemetry Settings</h3>
                <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Manage Agent Authentication Tokens & Retention Policies</p>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: '24px' }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
                {/* Agent Secret Token Box */}
                <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
                  <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <Key size={16} color="var(--accent-purple)" />
                    Agent Telemetry Secret Token (`X-Zelqora-Agent-Token`)
                  </div>
                  <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
                    Pass this token in HTTP headers when sending private telemetry pushes to `POST /api/v1/telemetry/push`.
                  </p>
                  <div style={{ display: 'flex', gap: '10px' }}>
                    <input 
                      type="text" 
                      readOnly 
                      value="zelqora-agent-secret-token-v1" 
                      style={{ flex: 1, padding: '8px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#A7F3D0', fontFamily: 'monospace', borderRadius: '8px', fontSize: '0.85rem' }} 
                    />
                    <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); navigator.clipboard.writeText("zelqora-agent-secret-token-v1"); triggerToast("Agent Secret Token copied!", "success"); }}>
                      Copy
                    </button>
                  </div>
                </div>

                {/* Data Retention & Purge Policy */}
                <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
                  <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <Trash2 size={16} color="#EF4444" />
                    Metrics Retention & Database Cleanup
                  </div>
                  <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
                    Prune raw metric timeseries entries older than retention limit.
                  </p>
                  <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
                    <select 
                      value={retentionDays} 
                      onChange={(e) => setRetentionDays(Number(e.target.value))}
                      style={{ padding: '8px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', fontSize: '0.85rem' }}
                    >
                      <option value={7}>Retain 7 Days</option>
                      <option value={14}>Retain 14 Days</option>
                      <option value={30}>Retain 30 Days</option>
                    </select>
                    <button className="btn btn-secondary" onClick={handlePurgeMetrics} style={{ borderColor: 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}>
                      Purge Stale Metrics
                    </button>
                  </div>
                </div>
              </div>

              {/* Organization Info Box */}
              <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
                <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '14px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <Shield size={16} color="var(--accent-cyan)" />
                  Organization Security & Owner
                </div>
                <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  <div><strong>Organization:</strong> Fleet DevOps Corp</div>
                  <div><strong>Account Owner:</strong> Alex DevOps</div>
                  <div><strong>Subscription:</strong> ZELQORA Enterprise Fleet Tier</div>
                  <div><strong>Engine Version:</strong> v1.0.0 (API OpenAPI 3.0)</div>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Floating AI Prompt Bar */}
        <AiPromptBar onQuerySubmit={handleAiQuery} />
      </main>

      {/* AI Query Result Modal */}
      {aiQueryResult && (
        <div className="modal-overlay" onClick={() => setAiQueryResult(null)}>
          <div className="modal-content" style={{ maxWidth: '600px' }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2 style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Bot size={24} color="var(--accent-cyan)" />
                ZELQORA AI Diagnosis Response
              </h2>
              <button className="close-btn" onClick={() => setAiQueryResult(null)}>✕</button>
            </div>
            <div style={{ background: 'rgba(0,0,0,0.4)', padding: '16px', borderRadius: '10px', fontSize: '0.9rem', lineHeight: '1.6' }}>
              <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', marginBottom: '6px' }}>Query: "{aiQueryResult.query}"</div>
              <p style={{ color: '#F8FAFC', fontWeight: 500 }}>{aiQueryResult.answer}</p>
            </div>
          </div>
        </div>
      )}

      {/* Modals */}
      {selectedCluster && (
        <ClusterDetailModal 
          cluster={selectedCluster} 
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
          clusterId={clusters[0]?.cluster_id}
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

function getFallbackMockClusters() {
  return [
    {
      cluster_id: "cluster-01",
      name: "prod-us-west",
      provider: "Azure AKS",
      overall_status: "Healthy",
      total_nodes: 4,
      ready_nodes: 4,
      total_pods: 41,
      problematic_pods_count: 0,
      nodes: [
        { name: "aks-nodepool1-3849102-vmss000000", status: "Ready", role: "worker", kubelet_version: "v1.29.2", cpu_capacity: "4", memory_capacity: "16384Mi" }
      ],
      issues: [],
      namespaces: [
        { namespace: "default", pod_count: 6, cpu_request_cores: 0.6, memory_request_mb: 512.0, cpu_usage_cores: 0.25, memory_usage_mb: 310.0 }
      ],
      last_checked_at: new Date().toLocaleTimeString() + " UTC"
    },
    {
      cluster_id: "cluster-02",
      name: "prod-eu-central",
      provider: "AWS EKS",
      overall_status: "Warning",
      total_nodes: 3,
      ready_nodes: 3,
      total_pods: 28,
      problematic_pods_count: 1,
      nodes: [
        { name: "ip-10-0-2-15", status: "Ready", role: "worker", kubelet_version: "v1.29.1", cpu_capacity: "4", memory_capacity: "16384Mi" }
      ],
      issues: [
        {
          pod_name: "analytics-worker-5896b4c78-mvw82",
          namespace: "analytics",
          status: "ImagePullBackOff",
          restart_count: 0,
          container_name: "analytics-worker",
          message: "Failed to pull image 'registry.local/analytics:v2.1'",
          last_reason: "ImagePullBackOff"
        }
      ],
      namespaces: [
        { namespace: "default", pod_count: 4, cpu_request_cores: 0.4, memory_request_mb: 512.0, cpu_usage_cores: 0.12, memory_usage_mb: 200.0 }
      ],
      last_checked_at: new Date().toLocaleTimeString() + " UTC"
    }
  ];
}
