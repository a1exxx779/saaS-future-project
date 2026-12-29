import { useId, useRef, useState } from 'react';
import { FolderGit2, Settings, Trash2 } from 'lucide-react';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import type { Comparison } from '../hooks/useGitRepositories';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { folderName, hasClusters, repositoryName, repositoryUrl } from '../utils/gitRepositories';
import type { GitRepository } from '../utils/gitRepositories';
import { driftSummary, manifestSource, NO_CLUSTERS } from '../utils/gitopsDrift';
import { messageOf } from '../utils/incidents';
import { count } from '../utils/words';
import BranchCombobox from './BranchCombobox';
import RepositoryForm from './RepositoryForm';

export interface RepositoryCardProps {
  repository: GitRepository;
  /** Its name, unlike that of any other card. */
  place: string;
  comparison?: Comparison;
  clusters: FleetCluster[];
  /** Only an admin changes a repository. Others can still compare it on another branch. */
  isAdmin: boolean;
  onCompare: (branch: string) => void;
  /** `again`: the comparison depends on what changed. */
  onChanged: (repository: GitRepository, again: boolean) => void;
  onRemoved: () => void;
  triggerToast?: TriggerToast;
}

const NAMED = 3;

/** The clusters a repository is for, in words. */
function clusterText(repository: GitRepository, clusters: FleetCluster[]): string {
  const ids = repository.cluster_ids;
  if (repository.all_clusters) return 'All clusters';
  if (ids.length === 0) return 'None any more';
  const names = ids.map((id) => clusters.find((c) => c.cluster_id === id)?.name);
  if (names.some((name) => !name)) return count(ids.length, 'cluster', 'clusters');
  return ids.length <= NAMED + 1 ? names.join(', ') : `${names.slice(0, NAMED).join(', ')} and ${ids.length - NAMED} more`;
}

/** A connected Git repository: what it is for, how its comparison went, and its settings. */
export default function RepositoryCard({ repository, place, comparison, clusters, isAdmin, onCompare, onChanged, onRemoved, triggerToast }: RepositoryCardProps) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState(''); // a branch being saved, or one that somebody who isn't an admin compares with
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState('');
  const settings = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  const { repo_url: url, manifest_path: folder } = repository;
  const { drift = null, loading = true } = comparison || {};
  const summary = hasClusters(repository) ? driftSummary(drift, !repository.all_clusters) : NO_CLUSTERS;
  const unread = drift?.git_unread || [];
  const unreadCount = drift?.git_unread_count || unread.length;

  const closeSettings = () => {
    setOpen(false);
    settings.current?.focus();
  };

  const switchBranch = async (branch: string) => {
    setError('');
    setPicked(branch);
    if (!isAdmin) {
      onCompare(branch);
      return;
    }
    try {
      onChanged(await request<GitRepository>(repositoryUrl(repository.id), "The change couldn't be saved. Try again.", 'PATCH', { target_branch: branch }), true);
    } catch (err) {
      setError(messageOf(err));
    }
    setPicked('');
  };

  const remove = async () => {
    soundFx.playClick();
    if (!window.confirm(`Remove ${place} from ZELQORA?\n\nIts saved access token is deleted too. Nothing changes in the repository or in your clusters.`)) return;
    setRemoving(true);
    setError('');
    try {
      await request(repositoryUrl(repository.id), "The repository couldn't be removed. Try again.", 'DELETE');
      onRemoved();
    } catch (err) {
      setError(messageOf(err));
      setRemoving(false);
    }
  };

  return (
    <section className="zq-page-card" aria-labelledby={titleId}>
      <div className="zq-between zq-section-head">
        <div className="zq-panel-title">
          <h2 id={titleId} className="zq-page-title zq-repo-title">
            <FolderGit2 size={18} aria-hidden="true" />
            <span>{repositoryName(url)} <span className="zq-repo-folder">{folderName(folder)}</span></span>
          </h2>
          <p className="zq-section-note">{url}</p>
        </div>
        {isAdmin && (
          <div className="zq-row-wrap">
            <button
              ref={settings} type="button" className="btn btn-secondary" aria-expanded={open} aria-label={`Settings of ${place}`}
              onClick={() => { soundFx.playClick(); setOpen(!open); }}
            >
              <Settings size={15} aria-hidden="true" /> Settings
            </button>
            <button type="button" className="btn btn-secondary" aria-label={`${removing ? 'Removing…' : 'Remove'} ${place}`} onClick={remove} disabled={removing}>
              <Trash2 size={15} aria-hidden="true" /> {removing ? 'Removing…' : 'Remove'}
            </button>
          </div>
        )}
      </div>

      {isAdmin && open && (
        <RepositoryForm
          original={repository} clusters={clusters} onCancel={closeSettings}
          onSaved={(saved, message, again) => {
            soundFx.playSuccess();
            triggerToast?.(message, 'success');
            onChanged(saved, again);
            closeSettings();
          }}
        />
      )}
      {error && <p role="alert" className="zq-form-error zq-repo-error">{error}</p>}

      <dl className="zq-repo-facts">
        <div>
          <dt>Branch</dt>
          <dd><BranchCombobox activeBranch={picked || repository.target_branch} availableBranches={repository.available_branches} onSelectBranch={switchBranch} /></dd>
        </div>
        <div><dt>Compared with</dt><dd>{clusterText(repository, clusters)}</dd></div>
        <div><dt>Manifests</dt><dd>{loading && !drift ? 'Loading…' : hasClusters(repository) ? manifestSource(drift) : 'Not read'}</dd></div>
        <div><dt>Fixes as pull requests</dt><dd>{repository.pull_requests ? 'On' : 'Off'}</dd></div>
      </dl>

      <div className="zq-gitops-summary" role="status">
        <span className="zq-visually-hidden">{place}: </span>
        <div className={`zq-gitops-title zq-gitops-title--${loading ? 'unknown' : summary.tone}`}>{loading ? 'Comparing with Git…' : summary.title}</div>
        {!loading && <p className="zq-gitops-detail">{summary.detail}</p>}
      </div>
      {!loading && unread.length > 0 && (
        <details className="zq-method zq-gitops-unread">
          <summary>{count(unreadCount, 'part of the repository', 'parts of the repository')} couldn’t be read</summary>
          <ul>
            {unread.map((part) => <li key={part}>{part}</li>)}
            {unreadCount > unread.length && <li>and {unreadCount - unread.length} more</li>}
          </ul>
        </details>
      )}
    </section>
  );
}
