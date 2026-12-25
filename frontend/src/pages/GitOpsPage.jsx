import React, { useState, useEffect, useCallback, useRef } from 'react';
import { apiFetch } from '../api/client';
import { GitCommit, RefreshCw, FolderGit2, CheckCircle2, Settings, Layers, Plug, Trash2 } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import BranchCombobox from '../components/BranchCombobox';
import DriftList from '../components/DriftList';
import RepositoryForm from '../components/RepositoryForm';
import { manifestSource } from '../utils/gitopsDrift';

const errorText = (data, fallback) => (typeof data?.detail === 'string' ? data.detail : fallback);

/**
 * @param {{
 *   user?: { role?: string } | null,
 *   triggerToast?: import('../hooks/useToast').TriggerToast,
 * }} props
 */
export default function GitOpsPage({ user = null, triggerToast }) {
  // Only an admin can save the repository, its branch and its path. Others can still compare with another branch.
  const isAdmin = (user?.role || '').toLowerCase() === 'admin';
  const [activeBranch, setActiveBranch] = useState('main');
  const [repoUrl, setRepoUrl] = useState('');
  const [manifestPath, setManifestPath] = useState('k8s/overlays/production');
  const [savingPath, setSavingPath] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [repoError, setRepoError] = useState('');
  const [showRepoForm, setShowRepoForm] = useState(false);
  const [availableBranches, setAvailableBranches] = useState([]);
  const [liveStatus, setLiveStatus] = useState(null);
  const [driftMeta, setDriftMeta] = useState(null);
  const [loadingLive, setLoadingLive] = useState(true);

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

  // Reading Git can take seconds. Only the newest request's answer is shown, so a late one can't bring back a removed
  // repository or the branch before.
  const newestLoad = useRef(0);
  const loadLiveControllers = useCallback(async (branchOverride = null) => {
    const load = ++newestLoad.current;
    setLoadingLive(true);
    try {
      const driftUrl = branchOverride
        ? `/api/v1/gitops/drift?branch=${encodeURIComponent(branchOverride)}`
        : '/api/v1/gitops/drift';
      const [liveRes, driftRes] = await Promise.all([
        apiFetch('/api/v1/gitops/controllers/live'),
        apiFetch(driftUrl),
      ]);
      const live = liveRes.ok ? await liveRes.json() : null;
      const drift = driftRes.ok ? await driftRes.json() : null;
      if (load !== newestLoad.current) return;
      if (live) setLiveStatus(live);
      setDriftMeta(drift);
      if (drift) setRepoUrl(drift.git_repo_url || '');
      if (drift?.git_repo_url) {
        setActiveBranch(drift.target_branch);
        setManifestPath(drift.manifest_path);
        setAvailableBranches(drift.available_branches || []);
      }
    } catch (err) {
      if (load === newestLoad.current) setDriftMeta(null);
      console.warn('GitOps live controller fetch error:', err);
    } finally {
      if (load === newestLoad.current) setLoadingLive(false);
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

  const handleConnected = (branch, message, pathError) => {
    soundFx.playSuccess();
    setShowRepoForm(false);
    setRepoError(pathError || '');
    triggerToast?.(message, 'success');
    loadLiveControllers(branch);
  };

  /** Saves part of the repository's settings. Says why on the page when it wasn't saved. */
  const saveRepoSettings = async (settings) => {
    setRepoError('');
    try {
      const res = await apiFetch('/api/v1/gitops/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settings),
      });
      if (res.ok) return true;
      setRepoError(errorText(await res.json().catch(() => null), "The change couldn't be saved. Try again."));
    } catch {
      setRepoError("The change couldn't be saved. Check your connection and try again.");
    }
    return false;
  };

  const handleSwitchBranch = async (branch) => {
    soundFx.playClick();
    const previous = activeBranch;
    setActiveBranch(branch);
    if (isAdmin && !(await saveRepoSettings({ target_branch: branch }))) {
      setActiveBranch(previous);
      return;
    }
    loadLiveControllers(branch);
  };

  const handleRemoveRepository = async () => {
    soundFx.playClick();
    if (!window.confirm(`Remove ${repoUrl} from ZELQORA?\n\nIts saved access token is deleted too. Nothing changes in the repository or in your clusters.`)) return;
    setRemoving(true);
    setRepoError('');
    try {
      const res = await apiFetch('/api/v1/gitops/repository', { method: 'DELETE' });
      if (res.ok) {
        setRepoUrl('');
        await loadLiveControllers();
      } else {
        setRepoError(errorText(await res.json().catch(() => null), "The repository couldn't be removed. Try again."));
      }
    } catch {
      setRepoError("The repository couldn't be removed. Check your connection and try again.");
    } finally {
      setRemoving(false);
    }
  };

  const handleSaveManifestPath = async (e) => {
    e.preventDefault();
    soundFx.playClick();
    setSavingPath(true);
    if (await saveRepoSettings({ manifest_path: manifestPath.trim() })) loadLiveControllers(activeBranch);
    setSavingPath(false);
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
        setCfgFeedback({ ok: false, msg: data.detail || 'The settings couldn’t be saved.' });
      } else {
        if (data.masked_argocd_token) setArgocdToken(data.masked_argocd_token);
        if (data.masked_flux_token) setFluxToken(data.masked_flux_token);
        setCfgFeedback({ ok: true, msg: 'Argo CD and Flux settings saved.' });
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
        setCfgFeedback({ ok: true, msg: 'The connection works.' });
      } else {
        const errText = data.argocd?.error || data.flux?.error || data.detail || 'The connection doesn’t work.';
        setCfgFeedback({ ok: false, msg: errText });
      }
    } catch (err) {
      setCfgFeedback({ ok: false, msg: err.message });
    }
  };

  const notConnected = driftMeta?.git_status === 'NOT_CONNECTED';
  const openRepoForm = () => {
    soundFx.playClick();
    setShowRepoForm(true);
  };

  const argocdApps = liveStatus?.argocd_live?.applications || [];
  const fluxResources = liveStatus?.flux_live?.resources || [];

  return (
    <div className="zq-page-card">
      <div className="zq-between zq-section-head">
        <div>
          <h3 className="zq-page-title">GitOps drift</h3>
          <p className="zq-section-note">
            Where the images and numbers of copies that run differ from the manifests in Git, and the state of Argo CD and Flux
          </p>
        </div>
        <div className="zq-row-wrap">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setShowControllerConfig((prev) => !prev)}
          >
            <Settings size={15} /> Argo CD and Flux
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => loadLiveControllers(activeBranch)} disabled={loadingLive}>
            <RefreshCw size={15} /> {loadingLive ? 'Comparing…' : 'Refresh'}
          </button>
          {isAdmin && notConnected && !showRepoForm && (
            <button type="button" className="btn btn-primary" onClick={openRepoForm}>
              <Plug size={15} /> Connect a repository
            </button>
          )}
        </div>
      </div>

      {isAdmin && showRepoForm && (
        <RepositoryForm repoUrl={repoUrl} manifestPath={manifestPath} onConnected={handleConnected} onCancel={() => setShowRepoForm(false)} />
      )}

      {/* Expandable Argo CD / Flux API Configuration Panel */}
      {showControllerConfig && (
        <form
          onSubmit={handleSaveControllers}
          style={{
            background: 'rgba(var(--rgb-slate-900), 0.85)',
            border: '1px solid rgba(var(--rgb-cyan-500), 0.35)',
            borderRadius: 'var(--radius-lg)',
            padding: '16px',
            marginBottom: '20px',
          }}
          className="zq-cols"
        >
          <div style={{ gridColumn: '1 / -1', fontWeight: 700, fontSize: 'var(--text-base)', color: 'var(--color-cyan-400)' }}>
            Connect Argo CD and Flux (tokens are stored encrypted)
          </div>
          <div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)', marginBottom: '6px' }}>
              <input type="checkbox" checked={argocdEnabled} onChange={(e) => setArgocdEnabled(e.target.checked)} />
              <span>Read from Argo CD</span>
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
              placeholder="Argo CD token"
              value={argocdToken}
              onChange={(e) => setArgocdToken(e.target.value)}
            />
          </div>
          <div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)', marginBottom: '6px' }}>
              <input type="checkbox" checked={fluxEnabled} onChange={(e) => setFluxEnabled(e.target.checked)} />
              <span>Read from Flux</span>
            </label>
            <input
              type="url"
              className="form-input"
              placeholder="https://flux-api.example.com"
              value={fluxUrl}
              onChange={(e) => setFluxUrl(e.target.value)}
              style={{ marginBottom: '8px' }}
            />
            <div className="zq-cols zq-cols--wide-first">
              <input
                type="password"
                className="form-input"
                placeholder="Flux token"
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
          <div style={{ gridColumn: '1 / -1', display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            <button type="submit" className="btn btn-primary" disabled={savingCfg}>
              {savingCfg ? 'Saving…' : 'Save'}
            </button>
            <button type="button" className="btn btn-secondary" onClick={handleTestControllers}>
              Test connection
            </button>
            {cfgFeedback && (
              <span style={{ fontSize: 'var(--text-xs)', color: cfgFeedback.ok ? 'var(--color-emerald-400)' : 'var(--color-red-300)' }}>
                {cfgFeedback.msg}
              </span>
            )}
          </div>
        </form>
      )}

      {/* Target Branch Switcher Ribbon: only for a connected repository */}
      {repoUrl && <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '12px',
          background: 'rgba(var(--rgb-slate-900), 0.8)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
          borderRadius: 'var(--radius-lg)',
          padding: '12px 16px',
          marginBottom: '20px',
        }}
      >
        <div className="zq-gitops-field">
          <span className="zq-gitops-label"><FolderGit2 size={16} color="var(--accent-purple)" /> Repository:</span>
          <code className="zq-gitops-repo">{repoUrl}</code>
          {isAdmin && <span className="zq-gitops-actions">
            <button type="button" className="btn btn-secondary zq-gitops-action" onClick={openRepoForm}>
              <Plug size={13} /> Change repository
            </button>
            <button type="button" className="btn btn-secondary zq-gitops-action" onClick={handleRemoveRepository} disabled={removing}>
              <Trash2 size={13} /> {removing ? 'Removing…' : 'Remove'}
            </button>
          </span>}
        </div>

        <form onSubmit={handleSaveManifestPath} className="zq-gitops-field">
          <span className="zq-gitops-label">Folder:</span>
          <input
            type="text"
            className="form-input zq-gitops-path"
            aria-label="GitOps manifest path"
            value={manifestPath}
            onChange={(e) => setManifestPath(e.target.value)}
            placeholder="k8s/overlays/production"
            readOnly={!isAdmin}
          />
          {isAdmin && <button
            type="submit"
            className="btn btn-secondary"
            disabled={savingPath}
            style={{ padding: '5px 10px', fontSize: 'var(--text-2xs)' }}
          >
            {savingPath ? 'Saving…' : 'Save folder'}
          </button>}
        </form>

        <div className="zq-gitops-field zq-gitops-field--end">
          <span className="zq-gitops-label"><GitCommit size={15} color="var(--color-emerald-400)" /> Branch:</span>
          <BranchCombobox
            activeBranch={activeBranch}
            availableBranches={availableBranches}
            onSelectBranch={handleSwitchBranch}
          />
        </div>
        {repoError && <p role="alert" className="zq-gitops-error">{repoError}</p>}
      </div>}

      {/* Summary Metrics */}
      <div className="zq-tiles zq-tiles--wide">
        <div className="zq-tile">
          <div className="zq-tile-title">Manifests in Git</div>
          <div className="zq-tile-value zq-tile-value--text">
            {loadingLive && !driftMeta ? 'Loading…' : manifestSource(driftMeta)}
          </div>
        </div>
        <div className="zq-tile">
          <div className="zq-tile-title">Argo CD</div>
          <div className="zq-tile-value zq-tile-value--text">
            {liveStatus?.argocd_live?.connected
              ? `${argocdApps.length} apps, ${liveStatus.argocd_live.out_of_sync_count} out of sync`
              : 'Not connected'}
          </div>
        </div>
        <div className="zq-tile">
          <div className="zq-tile-title">Flux</div>
          <div className="zq-tile-value zq-tile-value--text">
            {liveStatus?.flux_live?.connected
              ? `${fluxResources.length} resources, ${liveStatus.flux_live.failed_count} failed`
              : 'Not connected'}
          </div>
        </div>
      </div>

      {/* Live Argo CD & Flux Tables when connected */}
      {(argocdApps.length > 0 || fluxResources.length > 0) && (
        <div className="zq-tiles zq-tiles--tables">
          {argocdApps.length > 0 && (
            <div style={{ background: 'rgba(var(--rgb-black), 0.25)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '10px', fontWeight: 700, fontSize: 'var(--text-base)' }}>
                <Layers size={16} color="var(--color-purple-400)" /> Argo CD Applications
              </div>
              <table className="data-table zq-stack-table">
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
                      <td className="zq-cell-name">{app.name}</td>
                      <td data-label="Sync">
                        <span style={{ color: app.sync_status === 'Synced' ? 'var(--color-emerald-400)' : 'var(--color-amber-400)', fontWeight: 600 }}>
                          {app.sync_status}
                        </span>
                      </td>
                      <td data-label="Health">{app.health_status}</td>
                      <td data-label="Revision"><code>{String(app.target_revision || '').slice(0, 10)}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {fluxResources.length > 0 && (
            <div style={{ background: 'rgba(var(--rgb-black), 0.25)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-lg)', padding: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '10px', fontWeight: 700, fontSize: 'var(--text-base)' }}>
                <CheckCircle2 size={16} color="var(--color-emerald-400)" /> Flux Kustomizations & HelmReleases
              </div>
              <table className="data-table zq-stack-table">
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
                      <td className="zq-cell-name">{r.name}</td>
                      <td data-label="Kind">{r.kind}</td>
                      <td data-label="Status">
                        <span style={{ color: r.ready ? 'var(--color-emerald-400)' : 'var(--color-red-300)', fontWeight: 600 }}>
                          {r.ready ? 'Ready' : 'Failed'}
                        </span>
                      </td>
                      <td data-label="Revision"><code>{String(r.revision || '').slice(0, 14)}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <DriftList drift={driftMeta} loading={loadingLive} triggerToast={triggerToast} />
    </div>
  );
}
