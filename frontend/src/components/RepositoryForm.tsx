import { useState } from 'react';
import type { FormEvent } from 'react';
import { Plug } from 'lucide-react';
import { apiFetch } from '../api/client';
import { soundFx } from '../utils/audioFx';

export interface RepositoryFormProps {
  /** The connected repository, if any: the form starts with it. */
  repoUrl: string;
  manifestPath: string;
  /** Called with the server's message, or with why the path wasn't saved. The repository is connected either way. */
  onConnected: (branch: string, message: string, pathError?: string) => void;
  onCancel: () => void;
}

const post = (url: string, body: object) =>
  apiFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const detailOf = (data: { detail?: unknown } | null, fallback: string) => (typeof data?.detail === 'string' ? data.detail : fallback);

/** Connects the Git repository (or one YAML file) that the running workloads are compared with. */
export default function RepositoryForm({ repoUrl, manifestPath, onConnected, onCancel }: RepositoryFormProps) {
  const [url, setUrl] = useState(repoUrl);
  const [path, setPath] = useState(manifestPath);
  const [token, setToken] = useState('');
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState('');

  const connect = async (e: FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    soundFx.playClick();
    setConnecting(true);
    setError('');
    try {
      const res = await post('/api/v1/gitops/repository/connect', { repo_url: url.trim(), auth_token: token.trim() || undefined });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.ok) {
        setError(detailOf(data, 'The repository couldn’t be connected. Try again.'));
        return;
      }
      let pathError = '';
      // The address of a folder's page names the folder too. One that was typed here counts more.
      const folder = path === manifestPath && typeof data.manifest_path === 'string' ? data.manifest_path : path.trim();
      const saved = await post('/api/v1/gitops/config', { manifest_path: folder }).catch(() => null);
      if (!saved?.ok) {
        pathError = `The repository is connected, but its folder wasn’t saved: ${detailOf(await saved?.json().catch(() => null), 'try again below')}`;
      }
      onConnected(data.default_branch || 'main', data.message || 'The repository is connected.', pathError);
    } catch {
      setError('The repository couldn’t be connected. Check your connection and try again.');
    } finally {
      setConnecting(false);
    }
  };

  return (
    <form onSubmit={connect} className="zq-inline-form" aria-label="Git repository">
      <p className="zq-section-note">
        A repository on GitHub, GitLab, Bitbucket, Azure DevOps or another Git server on the internet, or a link to one YAML file. The folder
        can hold a Kustomize overlay, a Helm chart or plain YAML files; leave it empty for the top folder. For a Helm chart with a values file for
        this environment, enter that file, such as charts/web/values-prod.yaml. You can also paste the address of the folder’s page from your
        browser. ZELQORA only reads the repository, unless you also allow fixes as pull requests.
      </p>
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Repository address</span>
          <input
            type="text"
            className="form-input"
            placeholder="https://github.com/my-org/k8s-manifests"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            required
          />
        </label>
        <label className="zq-field">
          <span>Folder with the manifests</span>
          <input type="text" className="form-input" placeholder="k8s/overlays/production" value={path} onChange={(e) => setPath(e.target.value)} />
        </label>
        <label className="zq-field">
          <span>Access token (for a private repository, or for pull requests)</span>
          <input type="password" className="form-input" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
        </label>
      </div>
      {error && <p role="alert" className="zq-form-error">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={connecting || !url.trim()}>
          <Plug size={14} aria-hidden="true" /> {connecting ? 'Connecting…' : 'Connect'}
        </button>
        <button type="button" className="btn btn-secondary" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
