import { useId } from 'react';
import { CheckCircle2, ExternalLink, XCircle } from 'lucide-react';
import type { FixDecisions } from '../hooks/useFixDecisions';
import type { Fix } from '../types/api';
import { formatTime } from '../utils/incidents';
import { hostOf } from '../utils/words';

/** The link to a fix's pull request, or to the page where somebody still has to open it. */
export function PullRequestLink({ fix, describedBy }: { fix: Pick<Fix, 'pull_request'>; describedBy?: string }) {
  const link = fix.pull_request;
  if (!link) return null;
  return (
    <a className="zq-git-link" href={link.url} target="_blank" rel="noopener noreferrer" aria-describedby={describedBy}>
      <ExternalLink size={13} aria-hidden="true" /> {link.opened ? 'See the pull request' : 'Open the pull request'} on {hostOf(link.url)}
    </a>
  );
}

export interface FixInGitProps {
  fix: Fix;
  canAct: boolean;
  decisions: FixDecisions;
  describedBy?: string;
}

/** A fix that waits for its pull request: where it is, what ends it, and what can still be done. */
export default function FixInGit({ fix, canAct, decisions, describedBy }: FixInGitProps) {
  const { decide, deciding } = decisions;
  const arrived = fix.pull_request?.arrived_at;
  const busy = deciding.has(fix.action_id);
  const says = useId();
  const described = [describedBy, says].filter(Boolean).join(' ');
  return (
    <>
      <p className="zq-inc-text">
        {arrived ? `The ${fix.action_type === 'grow_volume' ? 'volume' : 'app'} changed in the cluster, ${formatTime(arrived)}. ZELQORA now checks whether the error is gone.`
          : fix.pull_request?.opened === false ? 'The branch is in your repository, but ZELQORA couldn’t open its pull request. Open it there, so that somebody can merge it.'
            : 'Nothing ran in the cluster yet. Once the pull request is merged and Argo CD or Flux applies it, ZELQORA sees the change and checks that the error is gone.'}
      </p>
      <PullRequestLink fix={fix} describedBy={describedBy} />
      {canAct && !arrived && fix.proposed_command && (
        <details className="zq-inc-more">
          <summary aria-describedby={describedBy}>What “Run it now too” runs in the cluster</summary>
          <code className="approval-review-code">{fix.proposed_command}</code>
        </details>
      )}
      {canAct && (
        <p id={says} className="zq-inc-text">
          {!arrived && `“Run it now too” runs the fix in ${fix.cluster_name || 'the cluster'} without waiting for Git. `}“Stop waiting” leaves the pull request open in Git, and ZELQORA doesn’t propose the fix again for now.
        </p>
      )}
      {canAct && (
        <div className="zq-inc-actions">
          {!arrived && (
            <button type="button" className="btn btn-secondary" aria-describedby={described} onClick={() => decide(fix.action_id, 'approve')} disabled={busy}>
              <CheckCircle2 size={15} aria-hidden="true" /> Run it now too
            </button>
          )}
          <button type="button" className="btn btn-secondary" aria-describedby={described} onClick={() => decide(fix.action_id, 'reject', true)} disabled={busy}>
            <XCircle size={15} aria-hidden="true" /> Stop waiting
          </button>
        </div>
      )}
    </>
  );
}
