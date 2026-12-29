import { useEffect, useId, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Plug } from 'lucide-react';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import { soundFx } from '../utils/audioFx';
import { REPOSITORIES, repositoryUrl } from '../utils/gitRepositories';
import type { GitRepository } from '../utils/gitRepositories';
import { messageOf } from '../utils/incidents';
import ClusterChoice from './ClusterChoice';

export interface RepositoryFormProps {
  /** The one to change; null to connect one. */
  original: GitRepository | null;
  clusters: FleetCluster[];
  /** Whether one is connected already. */
  another?: boolean;
  /** `again`: something changed that its comparison depends on. */
  onSaved: (repository: GitRepository, message: string, again: boolean) => void;
  onCancel: () => void;
}

const sameItems = (a: string[], b: string[]) => a.length === b.length && a.every((item) => b.includes(item));

/** Connects a Git repository (or one YAML file) that running workloads are compared with, or changes its settings. */
export default function RepositoryForm({ original, clusters, another = false, onSaved, onCancel }: RepositoryFormProps) {
  const [url, setUrl] = useState('');
  const [v, setV] = useState({
    folder: original?.manifest_path ?? '', token: '', all_clusters: original?.all_clusters ?? true, cluster_ids: original?.cluster_ids ?? [],
    pull_requests: original?.pull_requests ?? false,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const first = useRef<HTMLInputElement>(null);
  const noteId = useId();
  useEffect(() => first.current?.focus(), []);
  const set = (changes: Partial<typeof v>) => setV((prev) => ({ ...prev, ...changes }));

  /** Only what is different: asking for pull requests again would ask the Git server again, too. */
  const changesOf = (repository: GitRepository) => ({
    ...(v.folder.trim() !== repository.manifest_path && { manifest_path: v.folder.trim() }),
    ...(v.token.trim() && { auth_token: v.token.trim() }),
    ...((v.all_clusters !== repository.all_clusters || (!v.all_clusters && !sameItems(v.cluster_ids, repository.cluster_ids)))
      && { all_clusters: v.all_clusters, cluster_ids: v.all_clusters ? [] : v.cluster_ids }),
    ...(v.pull_requests !== repository.pull_requests && { pull_requests: v.pull_requests }),
  });

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const problem = !v.all_clusters && v.cluster_ids.length === 0 ? 'Choose at least one cluster, or all clusters.' : '';
    setError(problem);
    if (problem) return;
    soundFx.playClick();
    const changes = original ? changesOf(original) : {};
    if (original && Object.keys(changes).length === 0) {
      onCancel();
      return;
    }
    setSaving(true);
    try {
      if (original) {
        const saved = await request<GitRepository>(repositoryUrl(original.id), "The change couldn't be saved. Try again.", 'PATCH', changes);
        onSaved(saved, 'The settings are saved.', Object.keys(changes).some((name) => name !== 'pull_requests'));
      } else {
        const answer = await request<{ repository: GitRepository; message: string }>(REPOSITORIES, "The repository couldn't be connected. Try again.", 'POST', {
          repo_url: url.trim(),
          auth_token: v.token.trim() || undefined,
          manifest_path: v.folder.trim() || undefined, // without one, the folder that the address names
          all_clusters: v.all_clusters,
          cluster_ids: v.all_clusters ? [] : v.cluster_ids,
        });
        onSaved(answer.repository, answer.message, true);
      }
    } catch (err) {
      setError(messageOf(err));
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} className="zq-inline-form" aria-label={original ? 'Repository settings' : 'Git repository'}>
      {!original && (
        <p className="zq-section-note">
          A repository on GitHub, GitLab, Bitbucket, Azure DevOps or another Git server on the internet, or a link to one YAML file. You can also
          paste the address of a folder’s page from your browser. ZELQORA only reads the repository, unless you allow fixes as pull requests in its
          settings later.{another && ' To add another folder of a connected repository, enter its address again: its saved access token is used.'}
        </p>
      )}
      <div className="zq-tiles zq-tiles--fields">
        {!original && (
          <label className="zq-field">
            <span>Repository address</span>
            <input
              ref={first} type="text" className="form-input" placeholder="https://github.com/my-org/k8s-manifests" value={url}
              onChange={(e) => setUrl(e.target.value)} required
            />
          </label>
        )}
        <label className="zq-field">
          <span>Folder with the manifests</span>
          <input
            ref={original ? first : undefined} type="text" className="form-input" placeholder={original ? 'The top folder' : 'k8s/overlays/production'}
            aria-describedby={noteId} value={v.folder} onChange={(e) => set({ folder: e.target.value })}
          />
        </label>
        <label className="zq-field">
          <span>{original?.auth_token_configured ? 'New access token' : 'Access token (for a private repository, or for pull requests)'}</span>
          <input
            type="password" className="form-input" autoComplete="off" value={v.token} onChange={(e) => set({ token: e.target.value })}
            placeholder={original?.auth_token_configured ? 'Leave empty to keep the saved one' : ''}
          />
        </label>
      </div>
      <p className="zq-section-note" id={noteId}>
        The folder can hold a Kustomize overlay, a Helm chart or plain YAML files; leave it empty for the top folder. For a Helm chart with a values
        file for this environment, enter that file, such as charts/web/values-prod.yaml.
      </p>
      <ClusterChoice all={v.all_clusters} ids={v.cluster_ids} clusters={clusters} onChange={set} />
      {original && (
        <fieldset className="zq-fieldset">
          <legend>Fixes</legend>
          <label className="zq-check">
            <input
              type="checkbox" checked={v.pull_requests} aria-describedby={`${noteId}-pr`}
              onChange={(e) => set({ pull_requests: e.target.checked })}
            />
            <span>Fixes as pull requests</span>
          </label>
          <p className="zq-section-note" id={`${noteId}-pr`}>
            Operators can send a rollback, or a fix for memory, CPU or a volume’s size, to this repository, so that Argo CD or Flux keeps it. ZELQORA
            shows the change first, pushes it as a new branch and never merges. The access token must be allowed to write: “Contents” and “Pull
            requests” (read and write) on GitHub, <code>write_repository</code> on GitLab.
          </p>
        </fieldset>
      )}
      {error && <p role="alert" className="zq-form-error">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={saving || (!original && !url.trim())}>
          {original ? (saving ? 'Saving…' : 'Save changes') : <><Plug size={14} aria-hidden="true" /> {saving ? 'Connecting…' : 'Connect'}</>}
        </button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={saving}>Cancel</button>
      </div>
    </form>
  );
}
