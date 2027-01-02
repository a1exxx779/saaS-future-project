import { useEffect, useId, useState } from 'react';
import { ExternalLink, GitPullRequest } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { FixDecisions } from '../hooks/useFixDecisions';
import type { Fix, PullRequestChange, PullRequestDiffLine, PullRequestPreview } from '../types/api';
import { placeName } from '../utils/gitRepositories';
import { hostOf } from '../utils/words';
import Modal from './Modal';

const SIGNS: Record<PullRequestDiffLine['kind'], string> = { added: '+', removed: '−', same: ' ', place: '' };
const SPOKEN: Partial<Record<PullRequestDiffLine['kind'], string>> = { added: 'Added: ', removed: 'Removed: ' };

function FileChange({ file }: { file: PullRequestPreview['files'][number] }) {
  return (
    <section className="zq-diff" aria-label={file.path}>
      <p className="zq-diff-path">{file.path}{file.created && <span className="badge badge-decision">New file</span>}</p>
      {/* Reachable with the keyboard, because it scrolls. */}
      <pre className="zq-diff-lines" role="region" aria-label={`The change in ${file.path}`} tabIndex={0}>
        {file.lines.map((line, i) => (
          <span key={`${i}-${line.kind}`} className={`zq-diff-line zq-diff-line--${line.kind}`}>
            <span className="zq-diff-sign" aria-hidden="true">{SIGNS[line.kind]}</span>
            {SPOKEN[line.kind] && <span className="zq-visually-hidden">{SPOKEN[line.kind]}</span>}
            {line.text}{'\n'}
          </span>
        ))}
      </pre>
    </section>
  );
}

/** Where the app is in more than one connected repository: somebody chooses. Those that can't get the fix say why. */
function OtherPlaces({ preview, chosen, onChoose, disabled }: { preview: PullRequestPreview; chosen: string; onChoose: (id: string) => void; disabled: boolean }) {
  const name = useId();
  const { elsewhere = [], not_read: notRead = [] } = preview;
  const possible = [preview, ...elsewhere].filter((place): place is PullRequestChange => 'files' in place);
  const refused = elsewhere.flatMap((place) => ('problem' in place ? [{ where: placeName(place.repository, place.folder), why: place.problem }] : []));
  return (
    <>
      {possible.length > 1 && (
        <fieldset className="zq-fieldset">
          <legend>{possible.length} places in Git have this app. Where should the fix go?</legend>
          {possible.map((place) => (
            <label key={place.repository_id} className="zq-check">
              <input
                type="radio" name={name} checked={place.repository_id === chosen} disabled={disabled} onChange={() => onChoose(place.repository_id)}
              />
              <span>{placeName(place.repository, place.folder)}, branch {place.base}</span>
            </label>
          ))}
        </fieldset>
      )}
      {refused.map(({ where, why }) => <p key={where} className="zq-git-check">{where} has this app too, but can’t get this fix: {why}</p>)}
      {notRead.map(({ repository, problem }) => (
        <p key={repository} className="zq-git-check">It isn’t known whether {repository} has this app too: {problem}</p>
      ))}
    </>
  );
}

interface DialogProps {
  fix: Pick<Fix, 'action_id'>;
  decisions: FixDecisions;
  onClose: () => void;
}

/** Shows the exact change and the text of the pull request, and opens it once somebody says so. */
function SendToGitDialog({ fix, decisions, onClose }: DialogProps) {
  const [preview, setPreview] = useState<PullRequestPreview | null>(null);
  const [chosen, setChosen] = useState('');
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const [toOpen, setToOpen] = useState('');
  const { sendToGit, refresh } = decisions;
  const id = fix.action_id;
  const others = (preview?.elsewhere || []).filter((place): place is PullRequestChange => 'files' in place);
  const shown = others.find((place) => place.repository_id === chosen) || preview;

  useEffect(() => {
    let current = true;
    (async () => {
      try {
        const res = await apiFetch(`/api/v1/remediations/${encodeURIComponent(id)}/pull-request`);
        const data = await res.json().catch(() => null);
        if (!current) return;
        if (res.ok && Array.isArray(data?.files)) {
          setPreview(data);
          setChosen(data.repository_id);
        }
        else setError(typeof data?.detail === 'string' ? data.detail : `The server answered ${res.status}. Try again.`);
      } catch {
        if (current) setError("The server can't be reached. Try again.");
      }
    })();
    return () => { current = false; };
  }, [id]);

  const send = async () => {
    if (!shown || sending) return;
    setSending(true);
    setError('');
    const { link, problem } = await sendToGit(id, shown);
    setSending(false);
    if (!link) {
      setError(problem);
    } else if (link.opened) {
      onClose();
      refresh();
    } else {
      setToOpen(link.url);
    }
  };

  const close = () => {
    if (sending) return;
    onClose();
    if (toOpen) refresh();
  };

  return (
    <Modal title="Send this fix to Git" onClose={close} maxWidth={760} closeOnBackdrop={false}>
      <div className="zq-git-dialog">
        {!shown && !error && <p role="status">Looking for the app in Git…</p>}
        {toOpen ? (
          <>
            <p role="status">The branch <code>{shown?.branch}</code> is in your repository. Its pull request isn’t open yet: open it there, so that somebody can review and merge it.</p>
            <div className="zq-inc-actions">
              <a className="btn btn-primary" href={toOpen} target="_blank" rel="noopener noreferrer">
                <ExternalLink size={15} aria-hidden="true" /> Open it on {hostOf(toOpen)}
              </a>
              <button type="button" className="btn btn-secondary" onClick={close}>Close</button>
            </div>
          </>
        ) : preview && shown && (
          <>
            <OtherPlaces preview={preview} chosen={chosen} onChoose={(place) => { setChosen(place); setError(''); }} disabled={sending} />
            <p>
              ZELQORA puts this change on a new branch of <code>{shown.repository}</code>. It never merges it: somebody reviews the pull request
              and merges it into <code>{shown.base}</code>.
            </p>
            {shown.check_cluster && (
              <p className="zq-git-check">Your organization may have other clusters. Check that this repository is the one for <strong>{shown.check_cluster}</strong>.</p>
            )}
            <h3>{shown.title}</h3>
            {shown.files.map((file) => <FileChange key={file.path} file={file} />)}
            <details className="zq-inc-more">
              <summary>What the pull request says</summary>
              <pre className="zq-inc-log" role="region" aria-label="What the pull request says" tabIndex={0}>{shown.body}</pre>
            </details>
          </>
        )}
        {error && <p className="zq-inc-refusal" role="alert">{error}</p>}
        {!toOpen && (
          <div className="zq-inc-actions">
            {shown && (
              <button type="button" className="btn btn-primary" onClick={send} disabled={sending}>
                <GitPullRequest size={15} aria-hidden="true" />{' '}
                {sending ? 'Sending…' : shown.opened_by_hand ? 'Push the branch' : 'Open the pull request'}
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={close} disabled={sending}>Cancel</button>
          </div>
        )}
      </div>
    </Modal>
  );
}

export interface SendToGitProps {
  fix: Pick<Fix, 'action_id' | 'status' | 'can_open_pull_request'>;
  decisions: FixDecisions;
  describedBy?: string;
}

/** The button that sends a fix to a connected repository; nothing where that isn't possible. */
export default function SendToGit({ fix, decisions, describedBy }: SendToGitProps) {
  const [open, setOpen] = useState(false);
  const why = useId();
  if (!fix.can_open_pull_request) return null;
  const waits = fix.status === 'PENDING_APPROVAL';
  return (
    <>
      <button
        type="button" className="btn btn-secondary" onClick={() => setOpen(true)}
        aria-describedby={[describedBy, !waits && why].filter(Boolean).join(' ') || undefined}
      >
        <GitPullRequest size={15} aria-hidden="true" /> {waits ? 'Send to Git instead' : 'Send to Git too'}
      </button>
      {fix.status === 'REGRESSED' ? (
        <span id={why} className="zq-section-note">If Argo CD or Flux undid it, the fix only stays once it is in Git.</span>
      ) : !waits && <span id={why} className="zq-section-note">In Git too, Argo CD or Flux can’t undo the fix. You see the change before anything is sent.</span>}
      {open && <SendToGitDialog fix={fix} decisions={decisions} onClose={() => setOpen(false)} />}
    </>
  );
}
