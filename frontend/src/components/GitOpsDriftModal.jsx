import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { GitBranch, RefreshCw, CheckCircle2, Copy, ShieldCheck, GitCommit, FolderGit2, Plug } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import BranchCombobox from './BranchCombobox';
import Modal from './Modal';
import { GITOPS_CONNECTED_EVENT, driftId, driftLabel, driftSummary } from '../utils/gitopsDrift';

/**
 * @param {{
 *   onClose: () => void,
 *   triggerToast?: ((...args: any[]) => any) | null,
 *   changeRepository?: boolean,
 * }} props `changeRepository` opens it with the form for another repository.
 */
export default function GitOpsDriftModal({ onClose, triggerToast = null, changeRepository = false }) {
  const [loading, setLoading] = useState(true);
  const [driftData, setDriftData] = useState(null);
  const [copiedIds, setCopiedIds] = useState(new Set());
  const [activeDiffId, setActiveDiffId] = useState(null);
  
  // Plug and Play Repo Connector State
  const [repoUrlInput, setRepoUrlInput] = useState('');
  const [manifestPathInput, setManifestPathInput] = useState('k8s/overlays/production');
  const [authTokenInput, setAuthTokenInput] = useState('');
  const [showConnectorForm, setShowConnectorForm] = useState(changeRepository);
  const [isConnectingRepo, setIsConnectingRepo] = useState(false);
  const [connectMessage, setConnectMessage] = useState(null);

  const [targetBranch, setTargetBranch] = useState('main');
  const [availableBranches, setAvailableBranches] = useState([]);

  // Without a branch: the one chosen for the connected repository.
  const fetchDrift = useCallback(async (branchToFetch = null) => {
    setLoading(true);
    try {
      const res = await apiFetch(`/api/v1/gitops/drift${branchToFetch ? `?branch=${encodeURIComponent(branchToFetch)}` : ''}`);
      if (res.ok) {
        const data = await res.json();
        setDriftData(data);
        if (data.target_branch) setTargetBranch(data.target_branch);
        if (data.available_branches) setAvailableBranches(data.available_branches);
        if (data.git_repo_url) setRepoUrlInput((prev) => prev || data.git_repo_url);
        if (data.manifest_path) setManifestPathInput(data.manifest_path);
        if (data.git_status === 'NOT_CONNECTED') setShowConnectorForm(true);
      } else {
        setDriftData(null);
      }
    } catch (e) {
      console.warn('GitOps comparison failed to load:', e);
      setDriftData(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDrift();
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
        window.dispatchEvent(new Event(GITOPS_CONNECTED_EVENT));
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
    setCopiedIds(new Set());
    fetchDrift(newBranch);
  };

  // ZELQORA doesn't apply Git manifests: it copies the command that brings the workload back to the Git version.
  // Copying changes nothing in the cluster, so a copied difference is still listed as one.
  const copyCommands = async (drifts) => {
    const withCommand = drifts.filter((d) => d.gitops_sync_command);
    soundFx.playClick();
    try {
      await navigator.clipboard.writeText(withCommand.map((d) => d.gitops_sync_command).join('\n'));
    } catch {
      triggerToast?.("The browser didn't allow copying. Open the difference to select its command.", 'error');
      return;
    }
    setCopiedIds((prev) => new Set([...prev, ...withCommand.map(driftId)]));
    triggerToast?.(
      withCommand.length === 1
        ? `Copied the command that brings ${withCommand[0].resource_name} back to Git. Run it against the cluster.`
        : `Copied ${withCommand.length} commands. Run them against the clusters to match Git.`,
      'info'
    );
  };

  const drifts = driftData?.drifts || [];
  const summary = driftSummary(driftData);
  const repoUrl = driftData?.git_repo_url;

  return (
    <Modal
      onClose={onClose}
      maxWidth="860px"
      contentStyle={{ width: '95%' }}
      ariaLabelledBy="gitops-drift-modal-title"
      headerStyle={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '16px', marginBottom: '20px' }}
      headerContent={(
        <div className="zq-row-md">
          <div style={{
            width: '40px',
            height: '40px',
            borderRadius: 'var(--radius-lg)',
            background: 'rgba(var(--rgb-violet-500), 0.3)',
            border: '1px solid rgba(var(--rgb-violet-500), 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
            <GitBranch size={22} color="var(--accent-cyan)" />
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <h2 id="gitops-drift-modal-title" style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>GitOps drift</h2>
            </div>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', margin: 0, marginTop: '2px' }}>
              Compares the images and numbers of copies that run with the manifests in Git
            </p>
          </div>
        </div>
      )}
      headerActions={(
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => { soundFx.playClick(); setCopiedIds(new Set()); fetchDrift(repoUrl ? targetBranch : null); }}
          style={{ padding: '6px 12px', fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}
          title="Compare again"
        >
          <RefreshCw size={14} className={loading ? "spin" : ""} />
          <span>Compare again</span>
        </button>
      )}
    >

        {/* Plug & Play Repository Connector Ribbon */}
        <div style={{
          background: 'rgba(var(--rgb-slate-900), 0.9)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.35)',
          borderRadius: 'var(--radius-lg)',
          padding: '12px 16px',
          marginBottom: '16px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <FolderGit2 size={16} color="var(--color-violet-400)" />
              <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Target Repository:</span>
              <span style={{ fontSize: 'var(--text-sm)', fontFamily: 'var(--font-mono)', color: 'var(--color-slate-50)', fontWeight: 600 }}>
                {repoUrl || (loading ? 'Loading…' : 'Not connected')}
              </span>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              {repoUrl && <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <GitCommit size={15} color="var(--accent-cyan)" />
                <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Branch:</span>
                <BranchCombobox
                  activeBranch={targetBranch}
                  availableBranches={availableBranches}
                  onSelectBranch={handleBranchChange}
                />
              </div>}

              <button
                className="btn btn-secondary"
                onClick={() => { soundFx.playClick(); setShowConnectorForm(!showConnectorForm); }}
                style={{
                  padding: '4px 10px',
                  fontSize: 'var(--text-2xs)',
                  borderColor: 'rgba(var(--rgb-violet-500), 0.5)',
                  color: 'var(--accent-purple-text)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '5px'
                }}
              >
                <Plug size={13} />
                <span>{showConnectorForm ? 'Close Form' : repoUrl ? 'Change repository' : 'Connect a repository'}</span>
              </button>
            </div>
          </div>

          {/* Collapsible Plug and Play Custom Repository Setup Form */}
          {showConnectorForm && (
            <form onSubmit={handleConnectRepository} style={{ marginTop: '14px', paddingTop: '14px', borderTop: '1px solid rgba(var(--rgb-violet-500), 0.2)' }}>
              <div style={{ fontSize: 'var(--text-sm)', fontWeight: 700, color: 'var(--accent-cyan)', marginBottom: '12px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Plug size={15} />
                <span>Connect a GitHub repository, or link directly to one YAML file</span>
              </div>
              
              <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr 1fr', gap: '14px', marginBottom: '14px', alignItems: 'start' }}>
                <div>
                  <label style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                    Target Git Repository URL
                  </label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="e.g. https://github.com/my-org/k8s-manifests"
                    value={repoUrlInput}
                    onChange={(e) => setRepoUrlInput(e.target.value)}
                    style={{ fontSize: 'var(--text-xs)', padding: '8px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-emerald-200)', fontFamily: 'var(--font-mono)', borderRadius: 'var(--radius-sm)', width: '100%' }}
                    required
                  />
                </div>
                <div>
                  <label style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                    Manifest / Overlay Path
                  </label>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="k8s/overlays/production"
                    value={manifestPathInput}
                    onChange={(e) => setManifestPathInput(e.target.value)}
                    style={{ fontSize: 'var(--text-xs)', padding: '8px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', fontFamily: 'var(--font-mono)', borderRadius: 'var(--radius-sm)', width: '100%' }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                    Personal Access Token (PAT)
                  </label>
                  <input
                    type="password"
                    className="form-input"
                    placeholder="ghp_******************** (Optional)"
                    value={authTokenInput}
                    onChange={(e) => setAuthTokenInput(e.target.value)}
                    style={{ fontSize: 'var(--text-xs)', padding: '8px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', fontFamily: 'var(--font-mono)', borderRadius: 'var(--radius-sm)', width: '100%' }}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={isConnectingRepo || !repoUrlInput.trim()}
                  style={{ padding: '8px 16px', fontSize: 'var(--text-xs)', display: 'flex', alignItems: 'center', gap: '6px' }}
                >
                  {isConnectingRepo ? <RefreshCw size={14} className="spin" /> : <Plug size={14} />}
                  <span>{isConnectingRepo ? 'Reading its branches…' : 'Connect'}</span>
                </button>
              </div>
            </form>
          )}

          {/* Connection Feedback Banner */}
          {connectMessage && (
            <div style={{
              marginTop: '10px',
              padding: '8px 12px',
              borderRadius: 'var(--radius-sm)',
              background: connectMessage.type === 'success' ? 'rgba(var(--rgb-emerald-500), 0.15)' : 'rgba(var(--rgb-red-500), 0.15)',
              border: `1px solid ${connectMessage.type === 'success' ? 'var(--color-emerald-500)' : 'var(--color-red-500)'}`,
              color: connectMessage.type === 'success' ? 'var(--color-emerald-300)' : 'var(--color-red-300)',
              fontSize: 'var(--text-xs)',
              fontWeight: 600
            }}>
              {connectMessage.text}
            </div>
          )}
        </div>

        {/* What the comparison found */}
        <div className="zq-between zq-gitops-summary" role="status">
          <div>
            <div className={`zq-gitops-title zq-gitops-title--${loading ? 'unknown' : summary.tone}`}>
              {loading ? 'Comparing with Git…' : summary.title}
            </div>
            {!loading && <p className="zq-gitops-detail">{summary.detail}</p>}
          </div>
          {!loading && drifts.length > 1 && (
            <button type="button" className="btn btn-primary" onClick={() => copyCommands(drifts)}>
              <Copy size={14} /> Copy all commands
            </button>
          )}
        </div>

        {/* Drift Items Feed */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px', maxHeight: '420px', overflowY: 'auto', paddingRight: '4px' }}>
          {!loading && drifts.map((drift) => {
            const clusterName = drift.cluster_name;
            const resourceName = drift.resource_name;
            const id = driftId(drift);
            const isCopied = copiedIds.has(id);
            const isExpanded = activeDiffId === id;

            return (
              <div 
                key={id}
                style={{
                  background: 'rgba(var(--rgb-slate-900), 0.8)',
                  border: '1px solid rgba(var(--rgb-amber-500), 0.3)',
                  borderRadius: 'var(--radius-lg)',
                  padding: '16px',
                  transition: 'all 0.2s ease'
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px' }}>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px' }}>
                      <span className="badge" style={{ background: 'rgba(var(--rgb-cyan-500), 0.15)', border: '1px solid rgba(var(--rgb-cyan-500), 0.3)', color: 'var(--color-cyan-400)', fontSize: 'var(--text-2xs)' }}>
                        {clusterName}
                      </span>
                      <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>/</span>
                      <span style={{ fontSize: 'var(--text-xs)', color: 'var(--accent-cyan)', fontWeight: 600 }}>
                        {drift.namespace}
                      </span>
                      <span className="badge badge-warning" style={{ fontSize: 'var(--text-2xs)' }}>
                        {driftLabel(drift.drift_type)}
                      </span>
                    </div>
                    <div style={{ fontSize: 'var(--text-base)', fontWeight: 700, color: 'var(--color-white)' }}>
                      {drift.resource_type || 'Deployment'}: <span style={{ color: 'var(--color-slate-50)' }}>{resourceName}</span>
                    </div>
                  </div>

                  <div className="zq-row">
                    <button 
                      className="btn btn-secondary" 
                      onClick={() => setActiveDiffId(isExpanded ? null : id)}
                      style={{ padding: '6px 12px', fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}
                    >
                      {isExpanded ? 'Hide difference' : 'Show difference'}
                    </button>
                    <button 
                      className="btn btn-primary" 
                      onClick={() => copyCommands([drift])}
                      disabled={!drift.gitops_sync_command}
                      style={{ padding: '6px 14px', fontSize: 'var(--text-xs)' }}
                    >
                      {isCopied ? <CheckCircle2 size={13} /> : <Copy size={13} />}
                      <span>{isCopied ? 'Copied' : 'Copy command'}</span>
                    </button>
                  </div>
                </div>

                {/* Diff Viewer Accordion */}
                {isExpanded && (
                  <div style={{
                    marginTop: '14px',
                    padding: '12px',
                    background: 'rgba(var(--rgb-black), 0.5)',
                    borderRadius: 'var(--radius-sm)',
                    border: '1px solid var(--border-color)',
                    fontFamily: 'var(--font-mono)',
                    fontSize: 'var(--text-xs)'
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px', color: 'var(--text-muted)', fontSize: 'var(--text-2xs)' }}>
                      <span>Running workload and Git ({targetBranch})</span>
                      <span>CLI: <code>{drift.gitops_sync_command}</code></span>
                    </div>
                    <div style={{ color: 'var(--color-red-500)', marginBottom: '2px' }}>
                      - running: {drift.live_cluster_state}
                    </div>
                    <div style={{ color: 'var(--color-emerald-500)' }}>
                      + Git: {drift.git_declared}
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
          fontSize: 'var(--text-2xs)',
          color: 'var(--text-muted)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <ShieldCheck size={14} color="var(--color-emerald-500)" />
            <span>ZELQORA only reads your repository. It never changes it.</span>
          </div>
          <button className="btn btn-secondary" onClick={onClose} style={{ padding: '6px 14px', fontSize: 'var(--text-xs)' }}>
            Close
          </button>
        </div>
    </Modal>
  );
}
