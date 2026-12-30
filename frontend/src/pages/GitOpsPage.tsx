import { useCallback, useEffect, useRef, useState } from 'react';
import { Plug, RefreshCw, Settings } from 'lucide-react';
import { apiFetch } from '../api/client';
import ControllerForm from '../components/ControllerForm';
import { ArgoTable, FluxTable } from '../components/ControllerTables';
import DriftList from '../components/DriftList';
import RepositoryCard from '../components/RepositoryCard';
import RepositoryForm from '../components/RepositoryForm';
import { LinesShape } from '../components/Placeholder';
import type { FleetCluster } from '../hooks/useClusters';
import { useGitRepositories } from '../hooks/useGitRepositories';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { placeNames } from '../utils/gitRepositories';
import { controllerState, driftSummary } from '../utils/gitopsDrift';
import type { Controllers } from '../utils/gitopsDrift';
import { count } from '../utils/words';

export interface GitOpsPageProps {
  clusters: FleetCluster[];
  setSelectedCluster: (cluster: FleetCluster) => void;
  user?: { role?: string } | null;
  triggerToast?: TriggerToast;
}

/** Where running workloads differ from the manifests in Git, and what Argo CD and Flux say. */
export default function GitOpsPage({ clusters, setSelectedCluster, user = null, triggerToast }: GitOpsPageProps) {
  const isAdmin = (user?.role || '').toLowerCase() === 'admin';
  const { repositories, limit, loading, comparing, comparisons, reload, compare, add, replace, remove } = useGitRepositories();
  const [connecting, setConnecting] = useState(false);
  const [showControllers, setShowControllers] = useState(false);
  const [liveStatus, setLiveStatus] = useState<Controllers | null>(null);
  const [loadingLive, setLoadingLive] = useState(true);
  const connectButton = useRef<HTMLButtonElement>(null);

  const newestLoad = useRef(0);
  const loadControllers = useCallback(async () => {
    const load = ++newestLoad.current;
    setLoadingLive(true);
    let live: Controllers | null = null;
    try {
      const res = await apiFetch('/api/v1/gitops/controllers/live');
      if (res.ok) live = await res.json();
    } catch {
      // The page says that it couldn't be loaded.
    }
    if (load !== newestLoad.current) return;
    setLiveStatus(live);
    setLoadingLive(false);
  }, []);
  useEffect(() => { loadControllers(); }, [loadControllers]);

  const closeConnect = () => {
    setConnecting(false);
    connectButton.current?.focus();
  };

  const busy = comparing || loadingLive;
  const names = placeNames(repositories || []);
  const several = (repositories?.length || 0) > 1;
  const full = (repositories?.length || 0) >= limit;
  const none = driftSummary(repositories ? { git_status: 'NOT_CONNECTED' } : null);
  const drifts = (repositories || []).flatMap((repository) => (comparisons[repository.id]?.drift?.drifts || []).map((drift) => ({
    ...drift, repository_id: repository.id, ...(several && { repository: names[repository.id] }),
  })));
  const argo = liveStatus?.argocd_live;
  const flux = liveStatus?.flux_live;
  const applications = argo?.applications || [];
  const resources = flux?.resources || [];
  const tiles = [
    {
      title: 'Argo CD', note: argo?.error,
      value: controllerState(liveStatus, argo, `${count(applications.length, 'application', 'applications')}, ${argo?.out_of_sync_count || 0} not matching Git`),
    },
    {
      title: 'Flux', note: flux?.error,
      value: controllerState(liveStatus, flux, `${count(resources.length, 'resource', 'resources')}, ${flux?.failed_count || 0} not ready`),
    },
  ];

  return (
    <div className="zq-stack-lg">
      <section className="zq-page-card" aria-labelledby="gitops-title">
        <div className="zq-between zq-section-head">
          <div className="zq-panel-title">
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
            <button type="button" className="btn btn-secondary" onClick={() => { reload(); loadControllers(); }} disabled={busy}>
              <RefreshCw size={15} aria-hidden="true" /> {busy ? 'Comparing…' : 'Refresh'}
            </button>
            {isAdmin && (repositories || loading) && !full && (
              <button
                ref={connectButton} type="button" className={`btn ${repositories?.length ? 'btn-secondary' : 'btn-primary'}`} aria-expanded={connecting} disabled={!repositories}
                onClick={() => { soundFx.playClick(); setConnecting(!connecting); }}
              >
                <Plug size={15} aria-hidden="true" /> {repositories?.length ? 'Connect another repository' : 'Connect a repository'}
              </button>
            )}
          </div>
        </div>

        {isAdmin && connecting && !full && (
          <RepositoryForm
            original={null} clusters={clusters} another={Boolean(repositories?.length)} onCancel={closeConnect}
            onSaved={(repository, message) => {
              soundFx.playSuccess();
              triggerToast?.(message, 'success');
              add(repository);
              closeConnect();
            }}
          />
        )}
        {isAdmin && full && <p className="zq-section-note zq-repo-error">{limit} repositories are connected, which is the most there can be.</p>}
        {isAdmin && showControllers && <ControllerForm onSaved={loadControllers} />}

        {!repositories?.length && (
          <div className="zq-gitops-summary" role="status">
            <div className="zq-gitops-title zq-gitops-title--unknown">{loading ? 'Comparing with Git…' : none.title}</div>
            {loading ? <LinesShape /> : <p className="zq-gitops-detail">{none.detail}</p>}
          </div>
        )}

        <div className="zq-tiles zq-tiles--wide zq-tiles--last">
          {tiles.map(({ title, value, note }) => (
            <div key={title} className="zq-tile">
              <div className="zq-tile-title">{title}</div>
              <div className="zq-tile-value zq-tile-value--text">{loadingLive && !liveStatus ? 'Loading…' : value}</div>
              {note && <div className="zq-tile-note">{note}</div>}
            </div>
          ))}
        </div>
      </section>

      {repositories?.map((repository) => (
        <RepositoryCard
          key={repository.id} repository={repository} place={names[repository.id]} comparison={comparisons[repository.id]} clusters={clusters}
          isAdmin={isAdmin} triggerToast={triggerToast}
          onCompare={(branch) => compare(repository, branch)} onChanged={replace}
          onRemoved={() => { remove(repository.id); connectButton.current?.focus(); }}
        />
      ))}

      {drifts.length > 0 && <DriftList drifts={drifts} clusters={clusters} setSelectedCluster={setSelectedCluster} triggerToast={triggerToast} />}
      {applications.length > 0 && <ArgoTable applications={applications} />}
      {resources.length > 0 && <FluxTable resources={resources} />}
    </div>
  );
}
