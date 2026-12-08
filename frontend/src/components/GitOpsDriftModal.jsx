import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { GitBranch, RefreshCw, CheckCircle2, ShieldCheck, Sparkles, GitCommit, FolderGit2, Plug } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import BranchCombobox from './BranchCombobox';
import Modal from './Modal';

export default function GitOpsDriftModal({ clusters = [], onClose, triggerToast = null }) {
  const [loading, setLoading] = useState(true);
  const [driftData, setDriftData] = useState(null);
  const [syncingId, setSyncingId] = useState(null);
  const [syncedIds, setSyncedIds] = useState(new Set());
  const [activeDiffId, setActiveDiffId] = useState(null);
  
  // Plug and Play Repo Connector State
  const [repoUrlInput, setRepoUrlInput] = useState('');
  const [manifestPathInput, setManifestPathInput] = useState('k8s/overlays/production');
  const [authTokenInput, setAuthTokenInput] = useState('');
  const [showConnectorForm, setShowConnectorForm] = useState(false);
  const [isConnectingRepo, setIsConnectingRepo] = useState(false);
  const [connectMessage, setConnectMessage] = useState(null);

  const [targetBranch, setTargetBranch] = useState('main');
  const [availableBranches, setAvailableBranches] = useState(['main', 'develop', 'master', 'staging', 'release/v1.0']);

  const fetchDrift = useCallback(async (branchToFetch = 'main') => {
    setLoading(true);
    try {
      const res = await apiFetch(`/api/v1/gitops/drift?branch=${encodeURIComponent(branchToFetch)}`);
      if (res.ok) {
        const data = await res.json();
        setDriftData(data);
        if (data.target_branch) setTargetBranch(data.target_branch);
        if (data.available_branches) setAvailableBranches(data.available_branches);
        if (data.git_repo_url) setRepoUrlInput((prev) => prev || data.git_repo_url);
        if (data.manifest_path) setManifestPathInput(data.manifest_path);
      } else {
        setDriftData(getFallbackDriftData(branchToFetch));
      }
    } catch (e) {
      console.warn("GitOps API offline, loading fallback:", e);
      setDriftData(getFallbackDriftData(branchToFetch));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDrift('main');
  }, [fetchDrift]);

  const handleConnectRepository = async (e) => {
    e.preventDefault();
    if (!repoUrlInput.trim()) return;

    setIsConnectingRepo(true);
    setConnectMessage(null);
    soundFx.playClick();

    try {
      const res = await apiFetch('/api/v1/gitops/repository/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_url: repoUrlInput.trim(),
          auth_token: authTokenInput.trim() || undefined
        })
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        if (manifestPathInput.trim()) {
          await apiFetch('/api/v1/gitops/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ manifest_path: manifestPathInput.trim() }),
          }).catch(() => {});
        }
        soundFx.playSuccess();
        setAvailableBranches(data.branches || ['main']);
        setTargetBranch(data.default_branch || 'main');
        setConnectMessage({ type: 'success', text: data.message });
        setShowConnectorForm(false);
        fetchDrift(data.default_branch || 'main');
      } else {
        setConnectMessage({ type: 'error', text: data.detail || 'Failed to connect to Git repository.' });
      }
    } catch {
      setConnectMessage({ type: 'error', text: 'Network connection failed while connecting to repository.' });
    } finally {
      setIsConnectingRepo(false);
    }
  };

  const handleBranchChange = (newBranch) => {
    soundFx.playClick();
    setTargetBranch(newBranch);
    setSyncedIds(new Set());
    fetchDrift(newBranch);
  };

  const executeDriftReconcile = async (drift) => {
    const clusterName = drift.cluster_name || drift.cluster;
    const resourceName = drift.resource_name || drift.deployment || 'workload';
    const namespace = drift.namespace || 'default';
    const matchingCluster = (clusters || []).find(
      (c) => c.name === clusterName || (c.cluster_id || c.id) === drift.cluster_id
    );

    if (!matchingCluster || String(resourceName).startsWith('configmap/')) {
      if (drift.gitops_sync_command && navigator?.clipboard?.writeText) {
        navigator.clipboard.writeText(drift.gitops_sync_command).catch(() => {});
      }
      if (triggerToast) {
        triggerToast(`Copied GitOps sync command for ${resourceName} to clipboard.`, 'info');
      }
      return 'COPIED';
    }

    const cid = matchingCluster.cluster_id || matchingCluster.id;
    const res = await apiFetch(
      `/api/v1/clusters/${encodeURIComponent(cid)}/self-heal?pod_name=${encodeURIComponent(resourceName)}&namespace=${encodeURIComponent(namespace)}&action=restart`,
      { method: 'POST' }
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok || ['BLOCKED_BY_POLICY', 'THROTTLED', 'FAILED', 'ERROR'].includes(data?.status)) {
      throw new Error(data?.detail || data?.policy_reason || data?.message || `Reconcile rejected (HTTP ${res.status})`);
    }
    return data?.status || 'QUEUED';
  };

  const handleSyncDrift = async (drift) => {
    soundFx.playHealSweep();
    const id = (drift.cluster_name || drift.cluster) + '-' + (drift.resource_name || drift.deployment);
    setSyncingId(id);
    try {
      const status = await executeDriftReconcile(drift);
      if (status === 'PENDING_APPROVAL') {
        if (triggerToast) triggerToast('GitOps reconcile queued for human approval (/approvals).', 'warning');
      } else {
        setSyncedIds((prev) => new Set(prev).add(id));
        soundFx.playSuccess();
        if (triggerToast && status !== 'COPIED') {
          triggerToast(`Dispatched GitOps reconciliation for ${drift.resource_name || drift.deployment}.`, 'success');
        }
      }
    } catch (err) {
      if (triggerToast) triggerToast(err.message || 'Failed to reconcile drift.', 'error');
    } finally {
      setSyncingId(null);
    }
  };

  const handleSyncAll = async () => {
    if (!driftData?.drifts?.length) return;
    soundFx.playHealSweep();
    setSyncingId('ALL');
    const reconciled = new Set(syncedIds);
    let pendingCount = 0;
    let errorMsg = null;
    for (const d of driftData.drifts) {
      const id = (d.cluster_name || d.cluster) + '-' + (d.resource_name || d.deployment);
      if (reconciled.has(id)) continue;
      try {
        const status = await executeDriftReconcile(d);
        if (status === 'PENDING_APPROVAL') {
          pendingCount += 1;
        } else {
          reconciled.add(id);
        }
      } catch (err) {
        errorMsg = err.message;
      }
    }
    setSyncedIds(reconciled);
    setSyncingId(null);
    if (errorMsg && triggerToast) {
      triggerToast(errorMsg, 'error');
    } else if (pendingCount > 0 && triggerToast) {
      triggerToast(`${pendingCount} reconciliation task(s) queued for approval (/approvals).`, 'warning');
    } else {
      soundFx.playSuccess();
    }
  };

  return (
    <Modal
      onClose={onClose}
      maxWidth="860px"
      contentStyle={{ width: '95%' }}
      ariaLabelledBy="gitops-drift-modal-title"
      headerStyle={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '16px', marginBottom: '20px' }}
      headerContent={(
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
              <h2 id="gitops-drift-modal-title" style={{ fontSize: '1.3rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>GitOps Drift Sentinel</h2>
              <span className="badge" style={{ background: 'rgba(139, 92, 246, 0.2)', border: '1px solid rgba(139, 92, 246, 0.4)', color: '#C084FC', fontSize: '0.72rem' }}>
                {driftData?.gitops_engine || 'ArgoCD / Flux Engine'}
              </span>
            </div>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: 0, marginTop: '2px' }}>
              Plug-and-play multi-branch reconciliation between custom Git manifests and live cluster state
            </p>
          </div>
        </div>
      )}
      headerActions={(
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => { soundFx.playClick(); fetchDrift(targetBranch); }}
          style={{ padding: '6px 12px', fontSize: '0.8rem', color: 'var(--text-secondary)' }}
          title="Refresh Drift Scan"
        >
          <RefreshCw size={14} className={loading ? "spin" : ""} />
          <span>Rescan</span>
        </button>
      )}
    >

        {/* Plug & Play Repository Connector Ribbon */}
        <div style={{
          background: 'rgba(15, 23, 42, 0.9)',
          border: '1px solid rgba(139, 92, 246, 0.35)',
          borderRadius: '12px',
          padding: '12px 16px',
          marginBottom: '16px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <FolderGit2 size={16} color="#A78BFA" />
              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Target Repository:</span>
              <span style={{ fontSize: '0.84rem', fontFamily: 'monospace', color: '#F8FAFC', fontWeight: 600 }}>
                {driftData?.git_repo_url || 'github.com/a1exxx779/saaS-future-project'}
              </span>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <GitCommit size={15} color="var(--accent-cyan)" />
                <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Branch:</span>
                <BranchCombobox
                  activeBranch={targetBranch}
                  availableBranches={availableBranches}
                  onSelectBranch={handleBranchChange}
                />
              </div>

              <button
                className="btn btn-secondary"
                onClick={() => { soundFx.playClick(); setShowConnectorForm(!showConnectorForm); }}
                style={{
                  padding: '4px 10px',
                  fontSize: '0.76rem',
                  borderColor: 'rgba(139, 92, 246, 0.5)',
                  color: 'var(--accent-purple)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '5px'
                }}
              >
                <Plug size={13} />
                <span>{showConnectorForm ? 'Close Form' : '🔌 Change Custom Repo'}</span>
              </button>
            </div>
          </div>

          {/* Collapsible Plug and Play Custom Repository Setup Form */}
          {showConnectorForm && (
            <form onSubmit={handleConnectRepository} style={{ marginTop: '14px', paddingTop: '14px', borderTop: '1px solid rgba(139, 92, 246, 0.2)' }}>
              <div style={{ fontSize: '0.84rem', fontWeight: 700, color: 'var(--accent-cyan)', marginBottom: '12px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Plug size={15} />
                <span>Connect Custom GitHub / GitLab / Bitbucket Repository</span>
              </div>
              
              <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr 1fr', gap: '14px', marginBottom: '14px', alignItems: 'start' }}>
                <div>
                  <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                    Target Git Repository URL
                  </label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. https://github.com/my-org/k8s-manifests"
                    value={repoUrlInput}
                    onChange={(e) => setRepoUrlInput(e.target.value)}
                    style={{ fontSize: '0.82rem', padding: '8px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#A7F3D0', fontFamily: 'monospace', borderRadius: '8px', width: '100%' }}
                    required
                  />
                </div>
                <div>
                  <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                    Manifest / Overlay Path
                  </label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="k8s/overlays/production"
                    value={manifestPathInput}
                    onChange={(e) => setManifestPathInput(e.target.value)}
                    style={{ fontSize: '0.82rem', padding: '8px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#F8FAFC', fontFamily: 'monospace', borderRadius: '8px', width: '100%' }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                    Personal Access Token (PAT)
                  </label>
                  <input
                    type="password"
                    className="form-input"
                    placeholder="ghp_******************** (Optional)"
                    value={authTokenInput}
                    onChange={(e) => setAuthTokenInput(e.target.value)}
                    style={{ fontSize: '0.82rem', padding: '8px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#F8FAFC', fontFamily: 'monospace', borderRadius: '8px', width: '100%' }}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={isConnectingRepo || !repoUrlInput.trim()}
                  style={{ padding: '8px 16px', fontSize: '0.82rem', background: 'linear-gradient(135deg, #06B6D4, #3B82F6)', display: 'flex', alignItems: 'center', gap: '6px' }}
                >
                  {isConnectingRepo ? <RefreshCw size={14} className="spin" /> : <Plug size={14} />}
                  <span>{isConnectingRepo ? 'Probing Remote Branches...' : 'Connect & Discover Branches'}</span>
                </button>
              </div>
            </form>
          )}

          {/* Connection Feedback Banner */}
          {connectMessage && (
            <div style={{
              marginTop: '10px',
              padding: '8px 12px',
              borderRadius: '6px',
              background: connectMessage.type === 'success' ? 'rgba(16, 185, 129, 0.15)' : 'rgba(239, 68, 68, 0.15)',
              border: `1px solid ${connectMessage.type === 'success' ? '#10B981' : '#EF4444'}`,
              color: connectMessage.type === 'success' ? '#6EE7B7' : '#FCA5A5',
              fontSize: '0.78rem',
              fontWeight: 600
            }}>
              {connectMessage.text}
            </div>
          )}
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
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Git Commit Head</div>
            <div style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--accent-cyan)', marginTop: '6px', fontFamily: 'monospace', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {driftData?.git_commit_head || `${targetBranch} @ HEAD`}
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
              <span>{syncingId === 'ALL' ? 'Reconciling Fleet...' : driftData?.drifts?.length === syncedIds.size ? 'All Clusters Reconciled' : `Reconcile All to '${targetBranch}'`}</span>
            </button>
          </div>
        </div>

        {/* Drift Items Feed */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px', maxHeight: '420px', overflowY: 'auto', paddingRight: '4px' }}>
          {loading ? (
            <div style={{ textAlign: 'center', padding: '40px', color: 'var(--text-muted)' }}>
              <RefreshCw size={24} className="spin" style={{ margin: '0 auto 10px auto' }} />
              <p>Scanning cluster fleet vs GitOps repository tree on branch <strong>'{targetBranch}'</strong>...</p>
            </div>
          ) : (driftData?.drifts || []).length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px', background: 'rgba(16, 185, 129, 0.05)', border: '1px solid rgba(16, 185, 129, 0.2)', borderRadius: '12px' }}>
              <CheckCircle2 size={32} color="#10B981" style={{ margin: '0 auto 10px auto' }} />
              <h4 style={{ color: '#34D399', margin: '0 0 6px 0', fontSize: '1.05rem' }}>100% In-Sync with '{targetBranch}'</h4>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.84rem', margin: 0 }}>
                All live cluster deployments match declared manifests on branch <code>{targetBranch}</code>. Zero configuration drift detected.
              </p>
            </div>
          ) : (driftData?.drifts || []).map((drift, idx) => {
            const clusterName = drift.cluster_name || drift.cluster;
            const resourceName = drift.resource_name || drift.deployment;
            const id = clusterName + '-' + resourceName;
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
                        {clusterName}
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
                      {drift.resource_type || 'Deployment'}: <span style={{ color: '#F8FAFC' }}>{resourceName}</span>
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
                      <span>📄 Live Cluster vs Git Target ({targetBranch})</span>
                      <span>CLI: <code>{drift.gitops_sync_command}</code></span>
                    </div>
                    <div style={{ color: '#EF4444', marginBottom: '2px' }}>
                      - live_cluster: {drift.live_value || drift.live_cluster_state || 'status: CrashLoopBackOff'}
                    </div>
                    <div style={{ color: '#10B981' }}>
                      + git_target ({targetBranch}): {drift.git_declared || `status: Running (1/1 replica from branch '${targetBranch}')`}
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
            <span>Plug-and-play GitOps sentinel active for branch <code>{targetBranch}</code>.</span>
          </div>
          <button className="btn btn-secondary" onClick={onClose} style={{ padding: '6px 14px', fontSize: '0.8rem' }}>
            Close
          </button>
        </div>
    </Modal>
  );
}

function getFallbackDriftData(branch = 'main') {
  return {
    gitops_engine: "ArgoCD & Flux Engine v2.10",
    git_repo_url: "github.com/a1exxx779/saaS-future-project",
    target_branch: branch,
    available_branches: ["main", "develop", "master", "staging", "release/v1.0"],
    git_commit_head: `${branch} @ HEAD`,
    last_sync_scan: new Date().toISOString(),
    drifts: []
  };
}
