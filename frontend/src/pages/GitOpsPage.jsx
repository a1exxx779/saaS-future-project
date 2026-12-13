import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { GitBranch, GitCommit, RefreshCw, FolderGit2, CheckCircle2, Settings, AlertTriangle, Layers } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import BranchCombobox from '../components/BranchCombobox';

export default function GitOpsPage({ clusters, setShowGitOpsModal }) {
  const [activeBranch, setActiveBranch] = useState('main');
  const [repoUrl, setRepoUrl] = useState('github.com/a1exxx779/saaS-future-project');
  const [manifestPath, setManifestPath] = useState('k8s/overlays/production');
  const [savingPath, setSavingPath] = useState(false);
  const [availableBranches, setAvailableBranches] = useState(['main', 'develop', 'master', 'staging', 'release/v1.0']);
  const [liveStatus, setLiveStatus] = useState(null);
  const [driftMeta, setDriftMeta] = useState(null);
  const [loadingLive, setLoadingLive] = useState(false);

  // Controller API Config Drawer
  const [showControllerConfig, setShowControllerConfig] = useState(false);
  const [argocdEnabled, setArgocdEnabled] = useState(false);
  const [argocdUrl, setArgocdUrl] = useState('');
  const [argocdToken, setArgocdToken] = useState('');
  const [fluxEnabled, setFluxEnabled] = useState(false);
  const [fluxUrl, setFluxUrl] = useState('');
  const [fluxToken, setFluxToken] = useState('');
  const [fluxNs, setFluxNs] = useState('flux-system');
  const [savingCfg, setSavingCfg] = useState(false);
  const [cfgFeedback, setCfgFeedback] = useState(null);

  const loadLiveControllers = useCallback(async (branchOverride = null) => {
    setLoadingLive(true);
    try {
      const driftUrl = branchOverride
        ? `/api/v1/gitops/drift?branch=${encodeURIComponent(branchOverride)}`
        : '/api/v1/gitops/drift';
      const [liveRes, driftRes] = await Promise.all([
        apiFetch('/api/v1/gitops/controllers/live'),
        apiFetch(driftUrl),
      ]);
      if (liveRes.ok) {
        setLiveStatus(await liveRes.json());
      }
      if (driftRes.ok) {
        setDriftMeta(await driftRes.json());
      }
    } catch (err) {
      console.warn('GitOps live controller fetch error:', err);
    } finally {
      setLoadingLive(false);
    }
  }, []);

  useEffect(() => {
    apiFetch('/api/v1/gitops/config')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data) return;
        if (data.target_branch) setActiveBranch(data.target_branch);
        if (data.repo_url) setRepoUrl(data.repo_url);
        if (data.manifest_path) setManifestPath(data.manifest_path);
        if (data.available_branches) setAvailableBranches(data.available_branches);
      })
      .catch((err) => console.warn('GitOps config fetch error:', err));

    apiFetch('/api/v1/gitops/controllers/config')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data) return;
        setArgocdEnabled(Boolean(data.argocd_enabled));
        setArgocdUrl(data.argocd_url || '');
        setArgocdToken(data.masked_argocd_token || '');
        setFluxEnabled(Boolean(data.flux_enabled));
        setFluxUrl(data.flux_url || '');
        setFluxToken(data.masked_flux_token || '');
        setFluxNs(data.flux_namespace || 'flux-system');
      })
      .catch(() => {});

    loadLiveControllers();
  }, [loadLiveControllers]);

  const handleSwitchBranch = async (branch) => {
    soundFx.playClick();
    setActiveBranch(branch);
    try {
      await apiFetch('/api/v1/gitops/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target_branch: branch }),
      });
    } catch (e) {
      console.warn(e);
    }
    loadLiveControllers(branch);
  };

  const handleSaveManifestPath = async (e) => {
    e.preventDefault();
    soundFx.playClick();
    setSavingPath(true);
    try {
      const res = await apiFetch('/api/v1/gitops/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ manifest_path: manifestPath.trim() }),
      });
      if (res.ok) {
        loadLiveControllers(activeBranch);
      }
    } catch (err) {
      console.warn(err);
    } finally {
      setSavingPath(false);
    }
  };

  const handleSaveControllers = async (e) => {
    e.preventDefault();
    setSavingCfg(true);
    setCfgFeedback(null);
    try {
      const res = await apiFetch('/api/v1/gitops/controllers/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          argocd_enabled: argocdEnabled,
          argocd_url: argocdUrl.trim(),
          argocd_token: argocdToken.includes('...') || argocdToken.includes('••') ? null : argocdToken,
          flux_enabled: fluxEnabled,
          flux_url: fluxUrl.trim(),
          flux_token: fluxToken.includes('...') || fluxToken.includes('••') ? null : fluxToken,
          flux_namespace: fluxNs.trim() || 'flux-system',
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setCfgFeedback({ ok: false, msg: data.detail || 'Failed to save controller config.' });
      } else {
        if (data.masked_argocd_token) setArgocdToken(data.masked_argocd_token);
        if (data.masked_flux_token) setFluxToken(data.masked_flux_token);
        setCfgFeedback({ ok: true, msg: 'Argo CD & Flux controller API configuration saved.' });
        loadLiveControllers();
      }
    } catch (err) {
      setCfgFeedback({ ok: false, msg: err.message });
    } finally {
      setSavingCfg(false);
    }
  };

  const handleTestControllers = async () => {
    setCfgFeedback(null);
    try {
      const res = await apiFetch('/api/v1/gitops/controllers/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          argocd_url: argocdUrl.trim() || null,
          argocd_token: argocdToken || null,
          flux_url: fluxUrl.trim() || null,
          flux_token: fluxToken || null,
          flux_namespace: fluxNs.trim() || 'flux-system',
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success) {
        setCfgFeedback({ ok: true, msg: 'Connected successfully to GitOps controller API.' });
      } else {
        const errText = data.argocd?.error || data.flux?.error || data.detail || 'Controller verification failed.';
        setCfgFeedback({ ok: false, msg: errText });
      }
    } catch (err) {
      setCfgFeedback({ ok: false, msg: err.message });
    }
  };

  const drifts =
    driftMeta?.drifts && driftMeta.drifts.length > 0
      ? driftMeta.drifts
      : clusters.flatMap((c) => (c.issues || []).map((i) => ({ ...i, cluster_name: c.name })));

  const argocdApps = liveStatus?.argocd_live?.applications || [];
  const fluxResources = liveStatus?.flux_live?.resources || [];

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px', flexWrap: 'wrap', gap: '12px' }}>
        <div className="zq-row-md">
          <GitBranch size={24} color="var(--accent-cyan)" />
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800 }}>GitOps Continuous Reconciliation Engine</h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
              Argo CD & Flux v2 Controller APIs + Rendered Kustomize / Helm Drift Sentinel
            </p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setShowControllerConfig((prev) => !prev)}
          >
            <Settings size={15} /> Controller APIs
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => loadLiveControllers(activeBranch)} disabled={loadingLive}>
            <RefreshCw size={15} /> {loadingLive ? 'Syncing...' : 'Refresh'}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              soundFx.playClick();
              setShowGitOpsModal(true);
            }}
          >
            Launch Interactive Drift Sentinel Modal
          </button>
        </div>
      </div>

      {/* Expandable Argo CD / Flux API Configuration Panel */}
      {showControllerConfig && (
        <form
          onSubmit={handleSaveControllers}
          style={{
            background: 'rgba(var(--rgb-slate-900), 0.85)',
            border: '1px solid rgba(var(--rgb-cyan-500), 0.35)',
            borderRadius: '12px',
            padding: '16px',
            marginBottom: '20px',
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: '12px',
          }}
        >
          <div style={{ gridColumn: 'span 2', fontWeight: 700, fontSize: '0.92rem', color: 'var(--color-cyan-400)' }}>
            Argo CD & Flux v2 Live Controller API Configuration (Tokens encrypted at rest)
          </div>
          <div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.82rem', marginBottom: '6px' }}>
              <input type="checkbox" checked={argocdEnabled} onChange={(e) => setArgocdEnabled(e.target.checked)} />
              <span>Enable Argo CD REST API</span>
            </label>
            <input
              type="url"
              className="form-input"
              placeholder="https://argocd.example.com"
              value={argocdUrl}
              onChange={(e) => setArgocdUrl(e.target.value)}
              style={{ marginBottom: '8px' }}
            />
            <input
              type="password"
              className="form-input"
              placeholder="Argo CD Bearer Token"
              value={argocdToken}
              onChange={(e) => setArgocdToken(e.target.value)}
            />
          </div>
          <div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.82rem', marginBottom: '6px' }}>
              <input type="checkbox" checked={fluxEnabled} onChange={(e) => setFluxEnabled(e.target.checked)} />
              <span>Enable Flux v2 API</span>
            </label>
            <input
              type="url"
              className="form-input"
              placeholder="https://flux-api.example.com"
              value={fluxUrl}
              onChange={(e) => setFluxUrl(e.target.value)}
              style={{ marginBottom: '8px' }}
            />
            <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: '8px' }}>
              <input
                type="password"
                className="form-input"
                placeholder="Flux Bearer Token"
                value={fluxToken}
                onChange={(e) => setFluxToken(e.target.value)}
              />
              <input
                type="text"
                className="form-input"
                placeholder="flux-system"
                value={fluxNs}
                onChange={(e) => setFluxNs(e.target.value)}
              />
            </div>
          </div>
          <div style={{ gridColumn: 'span 2', display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            <button type="submit" className="btn btn-primary" disabled={savingCfg}>
              {savingCfg ? 'Saving...' : 'Save Controller Config'}
            </button>
            <button type="button" className="btn btn-secondary" onClick={handleTestControllers}>
              Test Connection
            </button>
            {cfgFeedback && (
              <span style={{ fontSize: '0.82rem', color: cfgFeedback.ok ? 'var(--color-emerald-400)' : 'var(--color-red-300)' }}>
                {cfgFeedback.msg}
              </span>
            )}
          </div>
        </form>
      )}

      {/* Target Branch Switcher Ribbon */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '12px',
          background: 'rgba(var(--rgb-slate-900), 0.8)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
          borderRadius: '12px',
          padding: '12px 16px',
          marginBottom: '20px',
        }}
      >
        <div className="zq-row">
          <FolderGit2 size={16} color="var(--accent-purple)" />
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Target Repository:</span>
          <code style={{ fontSize: '0.82rem', color: 'var(--accent-cyan)' }}>{repoUrl}</code>
        </div>

        <form onSubmit={handleSaveManifestPath} className="zq-row">
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Manifest Path:</span>
          <input
            type="text"
            className="form-input"
            aria-label="GitOps manifest path"
            value={manifestPath}
            onChange={(e) => setManifestPath(e.target.value)}
            placeholder="k8s/overlays/production"
            style={{ width: '210px', padding: '5px 10px', fontSize: '0.8rem', fontFamily: 'var(--font-mono)' }}
          />
          <button
            type="submit"
            className="btn btn-secondary"
            disabled={savingPath}
            style={{ padding: '5px 10px', fontSize: '0.76rem' }}
          >
            {savingPath ? 'Saving...' : 'Apply Path'}
          </button>
        </form>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <GitCommit size={15} color="var(--color-emerald-400)" />
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Target Branch:</span>
          <BranchCombobox
            activeBranch={activeBranch}
            availableBranches={availableBranches}
            onSelectBranch={handleSwitchBranch}
          />
        </div>
      </div>

      {/* Summary Metrics */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '16px', marginBottom: '20px' }}>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Manifest Render Source</div>
          <div style={{ fontSize: '1.05rem', fontWeight: 800, color: 'var(--accent-cyan)', fontFamily: 'monospace', marginTop: '4px' }}>
            {driftMeta?.git_manifest_source || 'TELEMETRY_AND_REVISION_HISTORY'}
          </div>
        </div>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Argo CD Live Apps</div>
          <div style={{ fontSize: '1.15rem', fontWeight: 800, color: 'var(--color-purple-400)', marginTop: '4px' }}>
            {liveStatus?.argocd_live?.connected
              ? `${argocdApps.length} Apps (${liveStatus.argocd_live.out_of_sync_count} OutOfSync)`
              : 'Not Connected'}
          </div>
        </div>
        <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Flux v2 Resources</div>
          <div style={{ fontSize: '1.15rem', fontWeight: 800, color: 'var(--color-emerald-500)', marginTop: '4px' }}>
            {liveStatus?.flux_live?.connected
              ? `${fluxResources.length} Active (${liveStatus.flux_live.failed_count} Failed)`
              : 'Not Connected'}
          </div>
        </div>
      </div>

      {/* Live Argo CD & Flux Tables when connected */}
      {(argocdApps.length > 0 || fluxResources.length > 0) && (
        <div style={{ display: 'grid', gridTemplateColumns: argocdApps.length > 0 && fluxResources.length > 0 ? '1fr 1fr' : '1fr', gap: '16px', marginBottom: '20px' }}>
          {argocdApps.length > 0 && (
            <div style={{ background: 'rgba(var(--rgb-black), 0.25)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '10px', fontWeight: 700, fontSize: '0.9rem' }}>
                <Layers size={16} color="var(--color-purple-400)" /> Argo CD Applications
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Application</th>
                    <th>Sync</th>
                    <th>Health</th>
                    <th>Revision</th>
                  </tr>
                </thead>
                <tbody>
                  {argocdApps.map((app) => (
                    <tr key={app.name}>
                      <td style={{ fontWeight: 600 }}>{app.name}</td>
                      <td>
                        <span style={{ color: app.sync_status === 'Synced' ? 'var(--color-emerald-400)' : 'var(--color-amber-400)', fontWeight: 600 }}>
                          {app.sync_status}
                        </span>
                      </td>
                      <td>{app.health_status}</td>
                      <td><code>{String(app.target_revision || '').slice(0, 10)}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {fluxResources.length > 0 && (
            <div style={{ background: 'rgba(var(--rgb-black), 0.25)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '10px', fontWeight: 700, fontSize: '0.9rem' }}>
                <CheckCircle2 size={16} color="var(--color-emerald-400)" /> Flux Kustomizations & HelmReleases
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Resource</th>
                    <th>Kind</th>
                    <th>Status</th>
                    <th>Revision</th>
                  </tr>
                </thead>
                <tbody>
                  {fluxResources.map((r) => (
                    <tr key={`${r.kind}-${r.name}`}>
                      <td style={{ fontWeight: 600 }}>{r.name}</td>
                      <td>{r.kind}</td>
                      <td>
                        <span style={{ color: r.ready ? 'var(--color-emerald-400)' : 'var(--color-red-300)', fontWeight: 600 }}>
                          {r.ready ? 'Ready' : 'Failed'}
                        </span>
                      </td>
                      <td><code>{String(r.revision || '').slice(0, 14)}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Drift Table */}
      <table className="data-table">
        <thead>
          <tr>
            <th>Cluster</th>
            <th>Namespace</th>
            <th>Resource</th>
            <th>Drift Type</th>
            <th>Declared vs Live ({activeBranch})</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {drifts.length === 0 ? (
            <tr>
              <td colSpan="6" style={{ textAlign: 'center', padding: '30px', color: 'var(--text-muted)' }}>
                Zero configuration drift detected. Fleet GitOps state is 100% synchronized with branch <code>'{activeBranch}'</code>.
              </td>
            </tr>
          ) : (
            drifts.map((drift, idx) => (
              <tr key={idx}>
                <td style={{ fontWeight: 600, color: 'var(--color-slate-50)' }}>{drift.cluster_name || drift.clusterName}</td>
                <td>{drift.namespace}</td>
                <td>{drift.resource_name || drift.pod_name}</td>
                <td>
                  <span className="badge badge-warning" style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                    <AlertTriangle size={12} /> {drift.drift_type || drift.status}
                  </span>
                </td>
                <td style={{ fontSize: '0.8rem' }}>
                  {drift.git_declared ? `${drift.git_declared} -> ${drift.live_cluster_state}` : `Drift Detected vs '${activeBranch}'`}
                </td>
                <td>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      soundFx.playClick();
                      setShowGitOpsModal(true);
                    }}
                    style={{ padding: '4px 12px', fontSize: '0.8rem' }}
                  >
                    Reconcile
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
