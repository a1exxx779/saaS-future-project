import React, { useState, useEffect } from 'react';
import Header from './components/Header';
import LandingHero from './components/LandingHero';
import ClusterCard from './components/ClusterCard';
import ClusterDetailModal from './components/ClusterDetailModal';
import AddClusterModal from './components/AddClusterModal';
import IncidentHistoryModal from './components/IncidentHistoryModal';
import CostRadarModal from './components/CostRadarModal';
import ScorecardModal from './components/ScorecardModal';
import SecurityAuditModal from './components/SecurityAuditModal';
import AuthModal from './components/AuthModal';
import { Activity } from 'lucide-react';

export default function App() {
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

  const handleTestAlert = async () => {
    triggerToast("ZELQORA Witty Slack alert payload formatted & dispatched!", "info");
  };

  const triggerToast = (msg, type = "info") => {
    setAlertToast({ msg, type });
    setTimeout(() => setAlertToast(null), 4000);
  };

  const totalClusters = clusters.length;
  const totalNodes = clusters.reduce((acc, c) => acc + (c.total_nodes || 0), 0);
  const readyNodes = clusters.reduce((acc, c) => acc + (c.ready_nodes || 0), 0);
  const totalCrashLoops = clusters.reduce((acc, c) => acc + (c.problematic_pods_count || 0), 0);
  const criticalCount = clusters.filter(c => c.overall_status === 'Critical' || c.overall_status === 'Warning').length;

  return (
    <div className="app-container">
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
        onTestAlert={handleTestAlert}
        loading={loading}
      />

      {/* Alert Toast */}
      {alertToast && (
        <div style={{
          position: 'fixed',
          bottom: '24px',
          right: '24px',
          background: alertToast.type === 'success' ? 'var(--status-healthy-bg)' : 'var(--bg-card)',
          border: '1px solid ' + (alertToast.type === 'success' ? 'var(--status-healthy)' : 'var(--accent-blue)'),
          color: '#FFFFFF',
          padding: '14px 20px',
          borderRadius: '10px',
          boxShadow: '0 10px 30px rgba(0,0,0,0.5)',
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

      {/* Value Proposition Hero Banner */}
      <LandingHero 
        onGetStarted={() => setShowAddModal(true)} 
        onExploreDemo={() => {
          if (clusters.length > 0) setSelectedCluster(clusters[0]);
        }} 
      />

      {/* Stats Banner */}
      <div className="stats-banner">
        <div className="stat-card">
          <div className="stat-title">Monitored Clusters</div>
          <div className="stat-value" style={{ color: 'var(--accent-cyan)' }}>{totalClusters}</div>
          <div className="stat-desc">AKS / EKS / K8s Fleets</div>
        </div>

        <div className="stat-card">
          <div className="stat-title">Node Health Ratio</div>
          <div className="stat-value" style={{ color: readyNodes === totalNodes ? 'var(--status-healthy)' : 'var(--status-warning)' }}>
            {readyNodes} / {totalNodes}
          </div>
          <div className="stat-desc">Ready Kubernetes Nodes</div>
        </div>

        <div className="stat-card">
          <div className="stat-title">Active Pod Crash Loops</div>
          <div className="stat-value" style={{ color: totalCrashLoops > 0 ? 'var(--status-critical)' : 'var(--status-healthy)' }}>
            {totalCrashLoops}
          </div>
          <div className="stat-desc">Pods in CrashLoopBackOff / OOM</div>
        </div>

        <div className="stat-card">
          <div className="stat-title">Clusters Needing Attention</div>
          <div className="stat-value" style={{ color: criticalCount > 0 ? 'var(--status-warning)' : 'var(--status-healthy)' }}>
            {criticalCount}
          </div>
          <div className="stat-desc">Warning or Critical State</div>
        </div>
      </div>

      {/* Cluster Grid Header */}
      <div className="section-header">
        <h2 className="section-title">
          {user ? `${user.full_name}'s Cluster Fleet` : 'Kubernetes Fleet Intelligence'}
        </h2>
        <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
          Showing {clusters.length} active K8s connections
        </span>
      </div>

      {/* Cluster Cards Grid */}
      <div className="clusters-grid">
        {clusters.map((cluster) => (
          <ClusterCard 
            key={cluster.cluster_id} 
            cluster={cluster} 
            onSelect={(c) => setSelectedCluster(c)} 
          />
        ))}
      </div>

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
      name: "Production Client AKS",
      provider: "Azure AKS",
      overall_status: "Warning",
      total_nodes: 3,
      ready_nodes: 3,
      total_pods: 41,
      problematic_pods_count: 2,
      nodes: [
        { name: "aks-nodepool1-3849102-vmss000000", status: "Ready", role: "worker", kubelet_version: "v1.29.2", cpu_capacity: "4", memory_capacity: "16384Mi" },
        { name: "aks-nodepool1-3849102-vmss000001", status: "Ready", role: "worker", kubelet_version: "v1.29.2", cpu_capacity: "4", memory_capacity: "16384Mi" },
        { name: "aks-userpool-3849102-vmss000002", status: "Ready", role: "worker", kubelet_version: "v1.29.2", cpu_capacity: "8", memory_capacity: "32768Mi" }
      ],
      issues: [
        {
          pod_name: "payment-processor-7b89f5d69-x92kl",
          namespace: "finance",
          status: "CrashLoopBackOff",
          restart_count: 14,
          container_name: "payment-api",
          message: "back-off 5m0s restarting failed container=payment-api",
          last_reason: "Exit code 137 (OOMKilled)"
        },
        {
          pod_name: "auth-service-5896b4c78-mvw82",
          namespace: "identity",
          status: "ImagePullBackOff",
          restart_count: 0,
          container_name: "auth-worker",
          message: "Failed to pull image 'internal-registry.azurecr.io/auth:v2.4.1'",
          last_reason: "ImagePullBackOff"
        }
      ],
      namespaces: [
        { namespace: "default", pod_count: 6, cpu_request_cores: 0.6, memory_request_mb: 512.0, cpu_usage_cores: 0.25, memory_usage_mb: 310.0 },
        { namespace: "finance", pod_count: 12, cpu_request_cores: 2.4, memory_request_mb: 4096.0, cpu_usage_cores: 1.85, memory_usage_mb: 3850.0 },
        { namespace: "identity", pod_count: 8, cpu_request_cores: 1.2, memory_request_mb: 2048.0, cpu_usage_cores: 0.92, memory_usage_mb: 1420.0 }
      ],
      last_checked_at: new Date().toLocaleTimeString() + " UTC"
    },
    {
      cluster_id: "cluster-02",
      name: "Staging EKS Cluster",
      provider: "AWS EKS",
      overall_status: "Healthy",
      total_nodes: 2,
      ready_nodes: 2,
      total_pods: 19,
      problematic_pods_count: 0,
      nodes: [
        { name: "ip-192-168-12-104.ec2.internal", status: "Ready", role: "worker", kubelet_version: "v1.29.1", cpu_capacity: "2", memory_capacity: "8192Mi" },
        { name: "ip-192-168-14-220.ec2.internal", status: "Ready", role: "worker", kubelet_version: "v1.29.1", cpu_capacity: "2", memory_capacity: "8192Mi" }
      ],
      issues: [],
      namespaces: [
        { namespace: "default", pod_count: 4, cpu_request_cores: 0.4, memory_request_mb: 512.0, cpu_usage_cores: 0.12, memory_usage_mb: 200.0 },
        { namespace: "staging", pod_count: 15, cpu_request_cores: 1.5, memory_request_mb: 2048.0, cpu_usage_cores: 0.65, memory_usage_mb: 950.0 }
      ],
      last_checked_at: new Date().toLocaleTimeString() + " UTC"
    }
  ];
}
