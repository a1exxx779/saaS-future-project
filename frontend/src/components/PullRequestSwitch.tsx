import { useId, useState } from 'react';
import { apiFetch } from '../api/client';

export interface PullRequestSwitchProps {
  on: boolean;
  onChanged: (on: boolean) => void;
}

/** Whether operators may send fixes to the connected repository. The server asks the Git server first if the token may write. */
export default function PullRequestSwitch({ on, onChanged }: PullRequestSwitchProps) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const ids = useId();

  const change = async (wanted: boolean) => {
    if (saving) return;
    setSaving(true);
    setError('');
    try {
      const res = await apiFetch('/api/v1/gitops/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pull_requests: wanted }),
      });
      const data = await res.json().catch(() => null);
      if (res.ok) onChanged(Boolean(data?.pull_requests));
      else setError(typeof data?.detail === 'string' ? data.detail : "This couldn't be saved. Try again.");
    } catch {
      setError("This couldn't be saved. Check your connection and try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="zq-git-switch">
      <label className={`zq-option${on ? ' zq-option--on' : ''}`}>
        <span>
          <span className="zq-option-title">Fixes as pull requests</span>
          <span className="zq-option-note" id={`${ids}-note`}>
            {saving ? 'Asking the Git server…' : (
              <>
                Operators can send a rollback, or a fix for memory, CPU or a volume’s size, to this repository, so that Argo CD or Flux keeps it.
                ZELQORA shows the change first, pushes it as a new branch and never merges. The access token must be allowed to write: “Contents” and “Pull requests”
                (read and write) on GitHub, <code>write_repository</code> on GitLab.
              </>
            )}
          </span>
        </span>
        <input
          type="checkbox" aria-label="Fixes as pull requests" aria-describedby={`${ids}-note`} checked={on}
          aria-disabled={saving} onChange={(e) => change(e.target.checked)}
        />
      </label>
      {error && <p role="alert" className="zq-form-error">{error}</p>}
    </div>
  );
}
