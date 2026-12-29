import { useEffect, useId, useState } from 'react';
import { ExternalLink, GitPullRequest } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { FixDecisions } from '../hooks/useFixDecisions';
import type { Fix, PullRequestDiffLine, PullRequestPreview } from '../types/api';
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

interface DialogProps {
  fix: Pick<Fix, 'action_id'>;
  decisions: FixDecisions;
  onClose: () => void;
}

/** Shows the exact change and the text of the pull request, and opens it once somebody says so. */
function SendToGitDialog({ fix, decisions, onClose }: DialogProps) {
  const [shown, setShown] = useState<PullRequestPreview | null>(null);
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const [toOpen, setToOpen] = useState('');
  const { sendToGit, refresh } = decisions;
  const id = fix.action_id;

  useEffect(() => {
    let current = true;
    (async () => {
      try {
        const res = await apiFetch(`/api/v1/remediations/${encodeURIComponent(id)}/pull-request`);
        const data = await res.json().catch(() => null);
        if (!current) return;
        if (res.ok && Array.isArray(data?.files)) setShown(data);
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
    const { link, problem } = await sendToGit(id, shown.digest);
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
        {!shown && !error && <p role="status">Reading the repository…</p>}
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
        ) : shown && (
          <>
            <p>
              ZELQORA puts this change on a new branch of <code>{shown.repository}</code>. It never merges it: somebody reviews the pull request
              and merges it into <code>{shown.base}</code>.
            </p>
            {shown.check_cluster && (
              <p className="zq-git-check">Your organization has several clusters. Check that this repository is the one for <strong>{shown.check_cluster}</strong>.</p>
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

/** The button that sends a fix to the connected repository; nothing where that isn't possible. */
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
        <span id={why} className="zq-section-note">If Argo CD or Flux set the old value back, the fix only stays once it is in Git.</span>
      ) : !waits && <span id={why} className="zq-visually-hidden">Keeps Argo CD or Flux from undoing the fix.</span>}
      {open && <SendToGitDialog fix={fix} decisions={decisions} onClose={() => setOpen(false)} />}
    </>
  );
}
