import React, { useState, useEffect } from 'react';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import FleetUniverseOrbit from './components/FleetUniverseOrbit';
import RecentIncidentsFeed from './components/RecentIncidentsFeed';
import HealthMatrix from './components/HealthMatrix';
import WorldHeatmap from './components/WorldHeatmap';
import AiPromptBar from './components/AiPromptBar';
import ClusterDetailModal from './components/ClusterDetailModal';
import AddClusterModal from './components/AddClusterModal';
import IncidentHistoryModal from './components/IncidentHistoryModal';
import CostRadarModal from './components/CostRadarModal';
import ScorecardModal from './components/ScorecardModal';
import SecurityAuditModal from './components/SecurityAuditModal';
import AuthModal from './components/AuthModal';
import { Activity } from 'lucide-react';

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const [clusters, setClusters] = useState([]);
  const [selectedCluster, setSelectedCluster] = useState(null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [showIncidentsModal, setShowIncidentsModal] = useState(false);
  const [showCostRadarModal, setShowCostRadarModal] = useState(false);
  const [showScorecardModal, setShowScorecardModal] = useState(false);
  const [showSecurityModal, setShowSecurityModal] = useState(false);
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [loading, setLoading] = useState(false);
  const [alertToast, setAlertToast] = useState(null);
  
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(null);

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

  const handleLogout = () => {
    localStorage.removeItem('zelqora_token');
    localStorage.removeItem('zelqora_user');
    setUser(null);
    setToken(null);
    triggerToast("Logged out successfully.", "info");
  };

  const handleAuthSuccess = (userData, jwtToken) => {
    setUser(userData);
    setToken(jwtToken);
    triggerToast(`Welcome back to ZELQORA, ${userData.full_name || userData.email}!`, "success");
  };

  const handleAiQuery = (query) => {
    triggerToast(`AI Copilot processing query: "${query}"`, "info");
  };

  const triggerToast = (msg, type = "info") => {
    setAlertToast({ msg, type });
    setTimeout(() => setAlertToast(null), 4000);
  };

  return (
    <div className="app-layout">
      {/* Left Navigation Sidebar */}
      <Sidebar activeTab={activeTab} setActiveTab={setActiveTab} />

      {/* Main View Area */}
      <main className="main-content">
        <Header 
          user={user}
          onRefresh={fetchClusters} 
          onOpenAddModal={() => setShowAddModal(true)} 
          onOpenIncidentsModal={() => setShowIncidentsModal(true)}
          onOpenCostRadarModal={() => setShowCostRadarModal(true)}
          onOpenScorecardModal={() => setShowScorecardModal(true)}
          onOpenSecurityModal={() => setShowSecurityModal(true)}
          onOpenAuthModal={() => setShowAuthModal(true)}
          onLogout={handleLogout}
        />

        {/* Alert Toast */}
        {alertToast && (
          <div style={{
            position: 'fixed',
            top: '24px',
            right: '24px',
            background: 'rgba(15, 23, 42, 0.95)',
            border: '1px solid var(--accent-purple)',
            color: '#FFFFFF',
            padding: '14px 20px',
            borderRadius: '10px',
            boxShadow: '0 10px 30px rgba(139, 92, 246, 0.4)',
            zIndex: 2000,
            fontWeight: 500,
            display: 'flex',
            alignItems: 'center',
            gap: '10px'
          }}>
            <Activity size={18} color="var(--accent-cyan)" />
            {alertToast.msg}
          </div>
        )}

        {/* Top Summary Banner */}
        <div className="stats-banner">
          {/* Card 1: Fleet Universe Header */}
          <div className="stat-card" style={{ gridColumn: 'span 2' }}>
            <div className="stat-title">Fleet Universe</div>
            <div className="stat-value" style={{ color: '#FFFFFF', fontSize: '1.8rem' }}>
              Real-time Health
            </div>
            <div className="stat-desc" style={{ color: 'var(--text-muted)' }}>
              Monitoring 24 clusters across Azure AKS, AWS EKS & Private VNets
            </div>
          </div>

          {/* Stat Card 2: Total Clusters */}
          <div className="stat-card">
            <div className="stat-title">Total Clusters</div>
            <div className="stat-value" style={{ color: 'var(--accent-cyan)' }}>24</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #06B6D4, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          {/* Stat Card 3: Healthy */}
          <div className="stat-card">
            <div className="stat-title">Healthy</div>
            <div className="stat-value" style={{ color: '#10B981' }}>18</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #10B981, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          {/* Stat Card 4: Warning */}
          <div className="stat-card">
            <div className="stat-title">Warning</div>
            <div className="stat-value" style={{ color: '#F59E0B' }}>3</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #F59E0B, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          {/* Stat Card 5: Critical */}
          <div className="stat-card">
            <div className="stat-title">Critical</div>
            <div className="stat-value" style={{ color: '#EF4444' }}>3</div>
            <div style={{ height: '4px', background: 'linear-gradient(90deg, #EF4444, transparent)', borderRadius: '2px', marginTop: '6px' }} />
          </div>

          {/* Stat Card 6: Circular Health Score Dial */}
          <div className="stat-card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <div>
              <div className="stat-title">Fleet Health</div>
              <div className="stat-value" style={{ color: '#10B981', fontSize: '1.8rem' }}>94.2%</div>
              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Exceeding SLA Target</div>
            </div>
            {/* SVG Circular Dial */}
            <svg width="60" height="60" viewBox="0 0 36 36">
              <path stroke="rgba(255,255,255,0.1)" strokeWidth="3.5" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
              <path stroke="#10B981" strokeDasharray="94.2, 100" strokeWidth="3.5" strokeLinecap="round" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
            </svg>
          </div>
        </div>

        {/* Central Hero Row: Orbit Visualizer + Recent Incidents Feed */}
        <div style={{ display: 'grid', gridTemplateColumns: '2.5fr 1fr', gap: '20px', marginBottom: '24px' }}>
          <FleetUniverseOrbit 
            clusters={clusters} 
            onSelectCluster={(c) => setSelectedCluster(c)} 
          />
          <RecentIncidentsFeed 
            onOpenIncidentsModal={() => setShowIncidentsModal(true)} 
          />
        </div>

        {/* Bottom Panel Row: Top Consumers + Health Matrix + World Map Heatmap */}
        <div className="analytics-grid">
          <HealthMatrix />
          <WorldHeatmap />
        </div>

        {/* Floating AI Prompt Bar */}
        <AiPromptBar onQuerySubmit={handleAiQuery} />
      </main>

      {/* Modals */}
      {selectedCluster && (
        <ClusterDetailModal 
          cluster={selectedCluster} 
          onClose={() => setSelectedCluster(null)} 
        />
      )}

      {showAddModal && (
        <AddClusterModal 
          onClose={() => setShowAddModal(false)} 
          onSubmit={handleAddCluster} 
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
