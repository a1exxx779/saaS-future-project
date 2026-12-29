import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { FolderGit2, GitCommit, Plug, RefreshCw, Settings, Trash2 } from 'lucide-react';
import { apiFetch } from '../api/client';
import BranchCombobox from '../components/BranchCombobox';
import ControllerForm from '../components/ControllerForm';
import { ArgoTable, FluxTable } from '../components/ControllerTables';
import DriftList from '../components/DriftList';
import PullRequestSwitch from '../components/PullRequestSwitch';
import RepositoryForm from '../components/RepositoryForm';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { controllerState, driftSummary, manifestSource } from '../utils/gitopsDrift';
import type { Controllers, GitDrift } from '../utils/gitopsDrift';
import { count } from '../utils/words';

const errorText = (data: { detail?: unknown } | null, fallback: string) => (typeof data?.detail === 'string' ? data.detail : fallback);

export interface GitOpsPageProps {
  clusters: FleetCluster[];
  setSelectedCluster: (cluster: FleetCluster) => void;
  user?: { role?: string } | null;
  triggerToast?: TriggerToast;
}

/** Where running workloads differ from the manifests in Git, and what Argo CD and Flux say. */
export default function GitOpsPage({ clusters, setSelectedCluster, user = null, triggerToast }: GitOpsPageProps) {
  // Only an admin can save the repository, its branch and its path. Others can still compare with another branch.
  const isAdmin = (user?.role || '').toLowerCase() === 'admin';
  const [activeBranch, setActiveBranch] = useState('main');
  const [repoUrl, setRepoUrl] = useState('');
  const [manifestPath, setManifestPath] = useState('k8s/overlays/production');
  const [savingPath, setSavingPath] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [repoError, setRepoError] = useState('');
  const [showRepoForm, setShowRepoForm] = useState(false);
  const [availableBranches, setAvailableBranches] = useState<string[]>([]);
  const [pullRequests, setPullRequests] = useState(false);
  const [liveStatus, setLiveStatus] = useState<Controllers | null>(null);
  const [driftMeta, setDriftMeta] = useState<GitDrift | null>(null);
  const [loadingLive, setLoadingLive] = useState(true);
  const [showControllers, setShowControllers] = useState(false);

  // Reading Git can take seconds. Only the newest request's answer is shown, so a late one can't bring back a removed
  // repository or the branch before.
  const newestLoad = useRef(0);
  const loadLiveControllers = useCallback(async (branchOverride?: string) => {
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
      const live: Controllers | null = liveRes.ok ? await liveRes.json() : null;
      const drift: GitDrift | null = driftRes.ok ? await driftRes.json() : null;
      if (load !== newestLoad.current) return;
      setLiveStatus(live);
      setDriftMeta(drift);
      if (drift) setRepoUrl(drift.git_repo_url || '');
      if (drift?.git_repo_url) {
        setActiveBranch(drift.target_branch || 'main');
        setManifestPath(drift.manifest_path || '');
        setAvailableBranches(drift.available_branches || []);
      }
    } catch {
      // The page says that neither could be loaded.
      if (load === newestLoad.current) {
        setDriftMeta(null);
        setLiveStatus(null);
      }
    } finally {
      if (load === newestLoad.current) setLoadingLive(false);
    }
  }, []);

  const loadConfig = useCallback(() => {
    apiFetch('/api/v1/gitops/config')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data) return;
        setPullRequests(Boolean(data.pull_requests));
        if (data.target_branch) setActiveBranch(data.target_branch);
        if (data.repo_url) setRepoUrl(data.repo_url);
        if (typeof data.manifest_path === 'string') setManifestPath(data.manifest_path); // empty: the top folder
        if (data.available_branches) setAvailableBranches(data.available_branches);
      })
      .catch(() => {}); // the comparison below has the same settings, or says that it couldn't be loaded
  }, []);

  useEffect(() => {
    loadConfig();
    loadLiveControllers();
  }, [loadConfig, loadLiveControllers]);

  const handleConnected = (branch: string, message: string, pathError?: string) => {
    soundFx.playSuccess();
    setShowRepoForm(false);
    setRepoError(pathError || '');
    triggerToast?.(message, 'success');
    loadConfig(); // another repository starts without pull requests
    loadLiveControllers(branch);
  };

  /** Saves part of the repository's settings. Says why on the page when it wasn't saved. */
  const saveRepoSettings = async (settings: { target_branch?: string; manifest_path?: string }) => {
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

  const handleSwitchBranch = async (branch: string) => {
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

  const handleSaveManifestPath = async (e: FormEvent) => {
    e.preventDefault();
    soundFx.playClick();
    setSavingPath(true);
    if (await saveRepoSettings({ manifest_path: manifestPath.trim() })) loadLiveControllers(activeBranch);
    setSavingPath(false);
  };

  const notConnected = driftMeta?.git_status === 'NOT_CONNECTED';
  const openRepoForm = () => {
    soundFx.playClick();
    setShowRepoForm(true);
  };

  const argo = liveStatus?.argocd_live;
  const flux = liveStatus?.flux_live;
  const applications = argo?.applications || [];
  const resources = flux?.resources || [];
  const drifts = driftMeta?.drifts || [];
  const unread = driftMeta?.git_unread || [];
  const unreadCount = driftMeta?.git_unread_count || unread.length;
  const summary = driftSummary(driftMeta);
  const tiles = [
    { title: 'Manifests in Git', value: manifestSource(driftMeta), known: driftMeta !== null },
    {
      title: 'Argo CD', known: liveStatus !== null, note: argo?.error,
      value: controllerState(liveStatus, argo, `${count(applications.length, 'application', 'applications')}, ${argo?.out_of_sync_count || 0} not matching Git`),
    },
    {
      title: 'Flux', known: liveStatus !== null, note: flux?.error,
      value: controllerState(liveStatus, flux, `${count(resources.length, 'resource', 'resources')}, ${flux?.failed_count || 0} not ready`),
    },
  ];

  return (
    <div className="zq-stack-lg">
      <section className="zq-page-card" aria-labelledby="gitops-title">
        <div className="zq-between zq-section-head">
          <div>
            <h2 id="gitops-title" className="zq-page-title">GitOps drift</h2>
            <p className="zq-section-note">
              Where the images and numbers of copies that run differ from the manifests in Git, and the state of Argo CD and Flux
            </p>
          </div>
          <div className="zq-row-wrap">
            {isAdmin && (
              <button type="button" className="btn btn-secondary" aria-expanded={showControllers} onClick={() => setShowControllers(!showControllers)}>
                <Settings size={15} aria-hidden="true" /> Argo CD and Flux
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={() => loadLiveControllers(activeBranch)} disabled={loadingLive}>
              <RefreshCw size={15} aria-hidden="true" /> {loadingLive ? 'Comparing…' : 'Refresh'}
            </button>
            {isAdmin && notConnected && !showRepoForm && (
              <button type="button" className="btn btn-primary" onClick={openRepoForm}>
                <Plug size={15} aria-hidden="true" /> Connect a repository
              </button>
            )}
          </div>
        </div>

        {isAdmin && showRepoForm && (
          <RepositoryForm repoUrl={repoUrl} manifestPath={repoUrl ? manifestPath : ''} onConnected={handleConnected} onCancel={() => setShowRepoForm(false)} />
        )}
        {isAdmin && showControllers && <ControllerForm onSaved={() => loadLiveControllers(activeBranch)} />}

        {repoUrl && (
          <div className="zq-gitops-bar">
            <div className="zq-gitops-field">
              <span className="zq-gitops-label"><FolderGit2 size={16} aria-hidden="true" /> Repository:</span>
              <code className="zq-gitops-repo">{repoUrl}</code>
              {isAdmin && (
                <span className="zq-gitops-actions">
                  <button type="button" className="btn btn-secondary zq-gitops-action" onClick={openRepoForm}>
                    <Plug size={13} aria-hidden="true" /> Change repository
                  </button>
                  <button type="button" className="btn btn-secondary zq-gitops-action" onClick={handleRemoveRepository} disabled={removing}>
                    <Trash2 size={13} aria-hidden="true" /> {removing ? 'Removing…' : 'Remove'}
                  </button>
                </span>
              )}
            </div>

            <form onSubmit={handleSaveManifestPath} className="zq-gitops-field">
              <span className="zq-gitops-label">Folder:</span>
              <input
                type="text"
                className="form-input zq-gitops-path"
                aria-label="GitOps manifest path"
                value={manifestPath}
                onChange={(e) => setManifestPath(e.target.value)}
                placeholder="The top folder"
                readOnly={!isAdmin}
              />
              {isAdmin && (
                <button type="submit" className="btn btn-secondary zq-gitops-action" disabled={savingPath}>{savingPath ? 'Saving…' : 'Save folder'}</button>
              )}
            </form>

            <div className="zq-gitops-field zq-gitops-field--end">
              <span className="zq-gitops-label"><GitCommit size={15} aria-hidden="true" /> Branch:</span>
              <BranchCombobox activeBranch={activeBranch} availableBranches={availableBranches} onSelectBranch={handleSwitchBranch} />
            </div>
            {repoError && <p role="alert" className="zq-gitops-error">{repoError}</p>}
          </div>
        )}

        {repoUrl && isAdmin && <PullRequestSwitch key={repoUrl} on={pullRequests} onChanged={setPullRequests} />}
        {repoUrl && !isAdmin && pullRequests && (
          <p className="zq-section-note zq-git-switch">Operators can send fixes to this repository as pull requests, from the Approvals page.</p>
        )}

        <div className="zq-gitops-summary" role="status">
          <div className={`zq-gitops-title zq-gitops-title--${loadingLive ? 'unknown' : summary.tone}`}>{loadingLive ? 'Comparing with Git…' : summary.title}</div>
          {!loadingLive && <p className="zq-gitops-detail">{summary.detail}</p>}
        </div>
        {!loadingLive && unread.length > 0 && (
          <details className="zq-method zq-gitops-unread">
            <summary>{count(unreadCount, 'part of the repository', 'parts of the repository')} couldn’t be read</summary>
            <ul>
              {unread.map((part) => <li key={part}>{part}</li>)}
              {unreadCount > unread.length && <li>and {unreadCount - unread.length} more</li>}
            </ul>
          </details>
        )}

        <div className="zq-tiles zq-tiles--wide zq-tiles--last">
          {tiles.map(({ title, value, known, note }) => (
            <div key={title} className="zq-tile">
              <div className="zq-tile-title">{title}</div>
              <div className="zq-tile-value zq-tile-value--text">{loadingLive && !known ? 'Loading…' : value}</div>
              {note && <div className="zq-tile-note">{note}</div>}
            </div>
          ))}
        </div>
      </section>

      {drifts.length > 0 && <DriftList drifts={drifts} clusters={clusters} setSelectedCluster={setSelectedCluster} triggerToast={triggerToast} />}
      {applications.length > 0 && <ArgoTable applications={applications} />}
      {resources.length > 0 && <FluxTable resources={resources} />}
    </div>
  );
}
