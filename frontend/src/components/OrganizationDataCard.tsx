import { useCallback, useEffect, useId, useState } from 'react';
import type { ChangeEvent, FormEvent } from 'react';
import { Download, Trash2, Upload } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { OrgDeletionTerms } from '../types/api';
import { AGENT_NAMESPACE, AGENT_RELEASE_NAME } from '../utils/agentInstall';
import PagePanel, { LoadProblem } from './PagePanel';

type Notify = (message: string, kind: 'success' | 'error' | 'info' | 'warning') => void;

export interface OrganizationDataCardProps {
  orgId: string;
  notify: Notify;
  /** After an import, so the cluster list shows what came back. */
  onImported?: () => void;
  /** After the deletion: the account is gone, so this browser forgets the session. */
  onDeleted: () => void;
}

// What an import reads. The rest of an export (audit log, members…) is only for keeping, and could make the request too large.
const IMPORTED = ['clusters', 'policies', 'incidents', 'remediation_actions', 'learned_memories'] as const;

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

async function failure(res: Response): Promise<string> {
  const data = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof data?.detail === 'string' ? data.detail : `the server answered HTTP ${res.status}`;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

// Phones type a curly apostrophe, and the page shows several spaces as one: neither makes it another name. The server
// compares the same way.
const plain = (name: string) => name.normalize('NFC').replace(/[\u2018\u2019]/g, "'").split(/\s+/).filter(Boolean).join(' ');

function DeleteForm({ terms, onCancel, onDeleted }: { terms: OrgDeletionTerms; onCancel: () => void; onDeleted: () => void }) {
  const ids = useId();
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const res = await apiFetch('/api/v1/org/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, password: password || null, code: code || null }),
      });
      if (!res.ok) throw new Error(await failure(res));
      onDeleted();
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} aria-labelledby={`${ids}-title`}>
      <h3 id={`${ids}-title`}>Delete {terms.name}?</h3>
      <ul className="zq-org-consequences">
        <li>
          {count(terms.clusters, 'cluster', 'clusters')} with all incidents, fixes and history, every setting and the audit log are
          deleted now.
        </li>
        <li>
          {terms.users === 1 ? 'Your account is' : `All ${terms.users} accounts are`} deleted too, and signed out.
        </li>
        <li>This can&apos;t be undone. Download the data first if you may need it.</li>
        {terms.clusters > 0 && (
          <li>
            Nothing changes inside your clusters. Uninstall the agent from each one: <code>helm uninstall {AGENT_RELEASE_NAME} -n {AGENT_NAMESPACE}</code>
          </li>
        )}
      </ul>
      <div className="zq-saml-form">
        <div className="form-group">
          <label className="form-label" htmlFor={`${ids}-name`}>Type the organization&apos;s name: {terms.name}</label>
          <input id={`${ids}-name`} className="form-input" autoComplete="off" maxLength={300} value={name} onChange={(e) => setName(e.target.value)} required />
        </div>
        {terms.needs_password && (
          <div className="form-group">
            <label className="form-label" htmlFor={`${ids}-password`}>Your password</label>
            <input id={`${ids}-password`} type="password" className="form-input" autoComplete="current-password" maxLength={200}
              value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
        )}
        {terms.needs_code && (
          <div className="form-group">
            <label className="form-label" htmlFor={`${ids}-code`}>Code from your authenticator app</label>
            <input id={`${ids}-code`} className="form-input" autoComplete="one-time-code" maxLength={100} value={code} onChange={(e) => setCode(e.target.value)} required />
          </div>
        )}
      </div>
      {error && <div className="zq-auth-error" role="alert">{error}</div>}
      <div className="zq-row-wrap">
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
        <button type="submit" className="btn zq-btn-delete" disabled={busy || plain(name) !== plain(terms.name)}>
          <Trash2 size={15} aria-hidden="true" /> {busy ? 'Deleting…' : 'Delete everything'}
        </button>
      </div>
    </form>
  );
}

/** Taking the organization's data out, putting it back, and deleting the organization (admins only). */
export default function OrganizationDataCard({ orgId, notify, onImported, onDeleted }: OrganizationDataCardProps) {
  const [terms, setTerms] = useState<OrgDeletionTerms | null>(null);
  const [termsError, setTermsError] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    try {
      const res = await apiFetch('/api/v1/org/deletion');
      if (!res.ok) throw new Error(await failure(res));
      const data = (await res.json()) as OrgDeletionTerms;
      if (typeof data.name !== 'string') throw new Error('unexpected answer from the server');
      setTerms(data);
      setTermsError('');
      return true;
    } catch (err) {
      setTermsError(message(err));
      return false;
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const download = async () => {
    setBusy('export');
    try {
      const res = await apiFetch('/api/v1/org/export');
      if (!res.ok) throw new Error(await failure(res));
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = `zelqora-${orgId}.json`;
      a.click();
      URL.revokeObjectURL(url);
      notify('Your organization’s data was downloaded.', 'success');
    } catch (err) {
      notify(`Couldn't download the data: ${message(err)}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const importFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const input = e.target;
    const file = input.files?.[0];
    if (!file) return;
    setBusy('import');
    try {
      const bundle = JSON.parse(await file.text()) as Record<string, unknown>;
      if (!IMPORTED.some((key) => Array.isArray(bundle?.[key]))) throw new SyntaxError();
      const res = await apiFetch('/api/v1/org/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.fromEntries(IMPORTED.map((key) => [key, bundle?.[key] ?? []]))),
      });
      if (!res.ok) throw new Error(await failure(res));
      const { restored_counts: restored } = (await res.json()) as { restored_counts?: { clusters?: number; incidents?: number } };
      onImported?.();
      notify(`Imported ${count(restored?.clusters ?? 0, 'cluster', 'clusters')} and ${count(restored?.incidents ?? 0, 'incident', 'incidents')}.`, 'success');
    } catch (err) {
      notify(`Couldn't import the file: ${err instanceof SyntaxError ? "it isn't a ZELQORA export" : message(err)}`, 'error');
    } finally {
      input.value = '';
      setBusy('');
    }
  };

  // Read again: the counts may have changed, and a sign-in that was recent may not be any more.
  const openForm = async () => setDeleting(await load());

  return (
    <PagePanel
      title="Your organization’s data"
      note="Downloads what ZELQORA keeps about your organization as one file, or brings such a file back." who="Only admins can do this."
    >
      <details className="zq-inc-more">
        <summary>What is in the file, and what comes back</summary>
        <ul className="zq-roles">
          <li>In it: your clusters, incidents and their timelines, fixes, runbooks, alert destinations, members and the whole audit log, as JSON.</li>
          <li>Not in it: passwords, tokens, keys, single sign-on settings and the CPU and memory history.</li>
          <li>Importing brings back clusters, their rules for fixes, incidents, fixes and what ZELQORA learned from them.</li>
        </ul>
      </details>
      <div className="zq-row-wrap">
        <button type="button" className="btn btn-secondary" onClick={download} disabled={busy !== ''}>
          <Download size={15} aria-hidden="true" /> {busy === 'export' ? 'Preparing…' : 'Download all data'}
        </button>
        <label className="btn btn-secondary zq-file-btn" aria-disabled={busy !== ''}>
          <Upload size={15} aria-hidden="true" /> {busy === 'import' ? 'Importing…' : 'Import a file'}
          <input type="file" accept=".json,application/json" onChange={importFile} disabled={busy !== ''} />
        </label>
      </div>

      <div className="zq-org-delete">
        {deleting && terms && !terms.problem && !terms.needs_new_sign_in ? (
          <DeleteForm terms={terms} onCancel={() => setDeleting(false)} onDeleted={onDeleted} />
        ) : (
          <>
            <h3>Delete this organization</h3>
            {termsError && <LoadProblem what="whether it can be deleted" error={termsError} onRetry={load} />}
            {terms?.problem && <p className="zq-section-note">{terms.problem}</p>}
            {terms && !terms.problem && terms.needs_new_sign_in && (
              <p className="zq-section-note">
                To confirm that it&apos;s you, sign out, sign in again through single sign-on, and come back here within{' '}
                {terms.sign_in_minutes} minutes.
              </p>
            )}
            {terms && !terms.problem && !terms.needs_new_sign_in && (
              <>
                <p className="zq-section-note">Deletes {terms.name} with all its data and accounts, at once and for good.</p>
                <button type="button" className="btn zq-btn-delete" onClick={openForm}>
                  <Trash2 size={15} aria-hidden="true" /> Delete organization…
                </button>
              </>
            )}
          </>
        )}
      </div>
    </PagePanel>
  );
}
