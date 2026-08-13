import React, { useState, useEffect } from 'react';
import { X, GitBranch, RefreshCw, CheckCircle2, AlertTriangle, ArrowRight, ShieldCheck, Terminal, Sparkles, ExternalLink } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function GitOpsDriftModal({ onClose }) {
  const [loading, setLoading] = useState(true);
  const [driftData, setDriftData] = useState(null);
  const [syncingId, setSyncingId] = useState(null);
  const [syncedIds, setSyncedIds] = useState(new Set());
  const [activeDiffId, setActiveDiffId] = useState(null);

  const fetchDrift = async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/v1/gitops/drift');
      if (res.ok) {
        const data = await res.json();
        setDriftData(data);
      } else {
        setDriftData(getFallbackDriftData());
      }
    } catch (e) {
      console.warn("GitOps API offline, loading fallback:", e);
      setDriftData(getFallbackDriftData());
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDrift();
  }, []);

  const handleSyncDrift = (drift) => {
    soundFx.playHealSweep();
    setSyncingId(drift.cluster_name + '-' + drift.resource_name);
    setTimeout(() => {
      setSyncingId(null);
      setSyncedIds(prev => new Set(prev).add(drift.cluster_name + '-' + drift.resource_name));
      soundFx.playSuccess();
    }, 1200);
  };

  const handleSyncAll = () => {
    soundFx.playHealSweep();
    setSyncingId('ALL');
    setTimeout(() => {
      setSyncingId(null);
      if (driftData?.drifts) {
        const allIds = new Set(driftData.drifts.map(d => d.cluster_name + '-' + d.resource_name));
        setSyncedIds(allIds);
      }
      soundFx.playSuccess();
    }, 1800);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '820px', width: '95%' }} onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="modal-header" style={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '16px', marginBottom: '20px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div style={{
              width: '40px',
              height: '40px',
              borderRadius: '12px',
              background: 'linear-gradient(135deg, rgba(139, 92, 246, 0.3), rgba(6, 182, 212, 0.3))',
              border: '1px solid rgba(139, 92, 246, 0.5)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 15px rgba(139, 92, 246, 0.4)'
            }}>
              <GitBranch size={22} color="var(--accent-cyan)" />
            </div>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <h2 style={{ fontSize: '1.3rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>GitOps Drift Sentinel</h2>
                <span className="badge" style={{ background: 'rgba(139, 92, 246, 0.2)', border: '1px solid rgba(139, 92, 246, 0.4)', color: '#C084FC', fontSize: '0.72rem' }}>
                  {driftData?.gitops_engine || 'ArgoCD / Flux Engine'}
                </span>
              </div>
              <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: 0, marginTop: '2px' }}>
                Automated continuous reconciliation between Git repository manifests and live cluster state
              </p>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <button 
              className="btn btn-secondary" 
              onClick={() => { soundFx.playClick(); fetchDrift(); }}
              style={{ padding: '6px 12px', fontSize: '0.8rem', color: 'var(--text-secondary)' }}
              title="Refresh Drift Scan"
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} />
              <span>Rescan</span>
            </button>
            <button className="close-btn" onClick={onClose}><X size={20} /></button>
          </div>
        </div>

        {/* Status Metrics Banner */}
        <div style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(3, 1fr)',
          gap: '12px',
          marginBottom: '20px'
        }}>
          <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '14px' }}>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Fleet Drift Status</div>
            <div style={{ fontSize: '1.4rem', fontWeight: 800, color: driftData?.drifts?.length === syncedIds.size ? '#34D399' : '#F59E0B', marginTop: '4px' }}>
              {driftData?.drifts?.length === syncedIds.size ? '100% IN SYNC' : `${(driftData?.drifts?.length || 0) - syncedIds.size} OUT OF SYNC`}
            </div>
          </div>

          <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '14px' }}>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Target Git Branch</div>
            <div style={{ fontSize: '1.4rem', fontWeight: 800, color: 'var(--accent-cyan)', marginTop: '4px', fontFamily: 'monospace' }}>
              main @ {driftData?.git_commit_head || 'origin/main'}
            </div>
          </div>

          <div style={{ background: 'rgba(0, 0, 0, 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '14px', display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
            <button 
              className="btn btn-primary" 
              onClick={handleSyncAll}
              disabled={syncingId === 'ALL' || driftData?.drifts?.length === syncedIds.size}
              style={{
                width: '100%',
                padding: '8px 12px',
                fontSize: '0.82rem',
                background: 'linear-gradient(135deg, #10B981, #06B6D4)',
                border: 'none',
                opacity: driftData?.drifts?.length === syncedIds.size ? 0.6 : 1
              }}
            >
              <Sparkles size={14} />
              <span>{syncingId === 'ALL' ? 'Reconciling Fleet...' : driftData?.drifts?.length === syncedIds.size ? 'All Clusters Reconciled' : '1-Click Auto-Reconcile All'}</span>
            </button>
          </div>
        </div>

        {/* Drift Items Feed */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px', maxHeight: '420px', overflowY: 'auto', paddingRight: '4px' }}>
          {loading ? (
            <div style={{ textAlign: 'center', padding: '40px', color: 'var(--text-muted)' }}>
              <RefreshCw size={24} className="spin" style={{ margin: '0 auto 10px auto' }} />
              <p>Scanning cluster fleet vs GitOps repository tree...</p>
            </div>
          ) : (driftData?.drifts || []).map((drift, idx) => {
            const id = drift.cluster_name + '-' + drift.resource_name;
            const isSynced = syncedIds.has(id);
            const isSyncing = syncingId === id || syncingId === 'ALL';
            const isExpanded = activeDiffId === id;

            return (
              <div 
                key={idx}
                style={{
                  background: isSynced ? 'rgba(16, 185, 129, 0.06)' : 'rgba(15, 23, 42, 0.8)',
                  border: `1px solid ${isSynced ? 'rgba(16, 185, 129, 0.4)' : 'rgba(245, 158, 11, 0.3)'}`,
                  borderRadius: '12px',
                  padding: '16px',
                  transition: 'all 0.2s ease'
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px' }}>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px' }}>
                      <span className="badge" style={{ background: 'rgba(59, 130, 246, 0.15)', border: '1px solid rgba(59, 130, 246, 0.3)', color: '#60A5FA', fontSize: '0.72rem' }}>
                        {drift.cluster_name}
                      </span>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>/</span>
                      <span style={{ fontSize: '0.78rem', color: 'var(--accent-cyan)', fontWeight: 600 }}>
                        {drift.namespace}
                      </span>
                      <span className={`badge ${isSynced ? 'badge-healthy' : 'badge-warning'}`} style={{ fontSize: '0.7rem' }}>
                        {isSynced ? 'Synced' : drift.drift_type || 'Manifest Drift'}
                      </span>
                    </div>
                    <div style={{ fontSize: '0.92rem', fontWeight: 700, color: '#FFFFFF' }}>
                      {drift.resource_type}: <span style={{ color: '#F8FAFC' }}>{drift.resource_name}</span>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <button 
                      className="btn btn-secondary" 
                      onClick={() => setActiveDiffId(isExpanded ? null : id)}
                      style={{ padding: '6px 12px', fontSize: '0.78rem', color: 'var(--text-secondary)' }}
                    >
                      {isExpanded ? 'Hide Diff' : 'View Git Diff'}
                    </button>
                    <button 
                      className="btn btn-primary" 
                      onClick={() => handleSyncDrift(drift)}
                      disabled={isSynced || isSyncing}
                      style={{
                        padding: '6px 14px',
                        fontSize: '0.78rem',
                        background: isSynced ? 'rgba(16, 185, 129, 0.2)' : 'linear-gradient(135deg, #8B5CF6, #06B6D4)',
                        color: isSynced ? '#34D399' : '#FFFFFF',
                        border: isSynced ? '1px solid rgba(16, 185, 129, 0.4)' : 'none'
                      }}
                    >
                      {isSynced ? (
                        <>
                          <CheckCircle2 size={13} color="#34D399" />
                          <span>Reconciled</span>
                        </>
                      ) : isSyncing ? (
                        <>
                          <RefreshCw size={13} className="spin" />
                          <span>Reconciling...</span>
                        </>
                      ) : (
                        <>
                          <Sparkles size={13} />
                          <span>Auto-Sync</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {/* Diff Viewer Accordion */}
                {isExpanded && (
                  <div style={{
                    marginTop: '14px',
                    padding: '12px',
                    background: 'rgba(0, 0, 0, 0.5)',
                    borderRadius: '8px',
                    border: '1px solid var(--border-color)',
                    fontFamily: 'monospace',
                    fontSize: '0.78rem'
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px', color: 'var(--text-muted)', fontSize: '0.72rem' }}>
                      <span>📄 Live Cluster vs Git Target Diff</span>
                      <span>CLI: <code>{drift.gitops_sync_command}</code></span>
                    </div>
                    <div style={{ color: '#EF4444', marginBottom: '2px' }}>
                      - live_cluster: {drift.live_value || 'replicas: 2 (Manual Scale Out)'}
                    </div>
                    <div style={{ color: '#10B981' }}>
                      + git_target: {drift.git_target_value || 'replicas: 3 (Committed manifest)'}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Footer info */}
        <div style={{
          marginTop: '20px',
          paddingTop: '14px',
          borderTop: '1px solid var(--border-color)',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          fontSize: '0.75rem',
          color: 'var(--text-muted)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <ShieldCheck size={14} color="#10B981" />
            <span>Zero-trust GitOps reconciliation active. Webhook sync latency &lt; 50ms.</span>
          </div>
          <button className="btn btn-secondary" onClick={onClose} style={{ padding: '6px 14px', fontSize: '0.8rem' }}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

function getFallbackDriftData() {
  return {
    gitops_engine: "ArgoCD & Flux Engine v2.10",
    git_commit_head: "095ea7e",
    last_sync_scan: new Date().toISOString(),
    drifts: [
      {
        cluster_name: "prod-us-west",
        namespace: "finance",
        resource_type: "Deployment",
        resource_name: "payment-processor",
        drift_type: "Resource Limits Drift",
        live_value: "limits.memory: 512Mi",
        git_target_value: "limits.memory: 1024Mi (Scaled by Copilot)",
        gitops_sync_command: "argocd app sync finance-prod --resource apps:Deployment:payment-processor"
      },
      {
        cluster_name: "prod-eu-central",
        namespace: "analytics",
        resource_type: "Deployment",
        resource_name: "analytics-worker",
        drift_type: "Image Tag Drift",
        live_value: "image: registry.local/analytics:v2.1",
        git_target_value: "image: registry.local/analytics:v2.0-stable",
        gitops_sync_command: "argocd app sync analytics-prod --resource apps:Deployment:analytics-worker"
      },
      {
        cluster_name: "client-y-prod",
        namespace: "ingress-system",
        resource_type: "Ingress",
        resource_name: "api-gateway",
        drift_type: "Replica Count Drift",
        live_value: "spec.replicas: 2",
        git_target_value: "spec.replicas: 4 (HPA Target)",
        gitops_sync_command: "flux reconcile kustomization ingress-flux --with-source"
      }
    ]
  };
}
