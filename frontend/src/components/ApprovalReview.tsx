/** The runbook a run was started from (v4 item 20), with the copy of its steps the run executes. */
export interface RunbookRun {
  id: string | null;
  name: string | null;
  version: number | null;
  steps: Array<Record<string, unknown>>;
  step_texts: string[];
}

/** What the server says a fix waiting for approval would do (v4 item 19): from the agent's last report. */
export interface ApprovalPreview {
  action: string;
  workload: string;
  namespace: string;
  change: string;
  pods_replaced: number | null;
  replicas: number | null;
  ready_replicas: number | null;
  strategy: string | null;
  image: string | null;
  revision: string | null;
  cluster_wide: boolean;
  runbook?: RunbookRun | null;
  impact: { level: string; summary: string } | null;
  data_age_seconds: number | null;
}

export type DryRunState = 'REQUESTED' | 'SENT' | 'PASSED' | 'FAILED' | 'NO_ANSWER' | 'NOT_RUN' | 'UNAVAILABLE';

/** The agent's server-side dry run of the fix: Kubernetes checked the change and kept nothing. */
export interface DryRun {
  state: DryRunState;
  requested_at: string | null;
  completed_at: string | null;
  unavailable_reason: string | null;
  workload: string | null;
  container: string | null;
  memory_limit: string | null;
  commands: string[] | null;
  details: string | null;
  stderr: string | null;
}

export type Reversible = 'yes' | 'no' | 'nothing_to_undo';

/** What happens if the fix fails, how it is watched, and how it would be undone by hand (v4 item 19, part B). */
export interface RollbackPlan {
  reversible: Reversible;
  on_failure: string;
  watch: string;
  undo: string;
  undo_commands: string[];
  caveats: string[];
}

export interface ApprovalReviewProps {
  preview?: ApprovalPreview | null;
  dryRun?: DryRun | null;
  rollbackPlan?: RollbackPlan | null;
  /** Asks the agent for a new dry run. Not offered while one is waiting, or when none can be made. */
  onRunDryRun?: () => void;
  running?: boolean;
}

const IMPACT_TONE: Record<string, string> = {
  no_interruption_expected: 'ok',
  interruption_possible: 'warning',
  interruption_expected: 'danger',
  already_down: 'warning',
};

const DRY_RUN_LABEL: Record<DryRunState, { label: string; tone: string }> = {
  PASSED: { label: 'Passed', tone: 'ok' },
  FAILED: { label: 'Failed', tone: 'danger' },
  REQUESTED: { label: 'Waiting for the agent', tone: 'pending' },
  SENT: { label: 'Waiting for the agent', tone: 'pending' },
  NO_ANSWER: { label: 'No answer', tone: 'warning' },
  NOT_RUN: { label: 'Not run', tone: 'muted' },
  UNAVAILABLE: { label: 'Not available', tone: 'muted' },
};

const REVERSIBLE_LABEL: Record<Reversible, { label: string; tone: string }> = {
  yes: { label: 'Can be undone', tone: 'ok' },
  nothing_to_undo: { label: 'Nothing to undo', tone: 'muted' },
  no: { label: "Can't be undone", tone: 'danger' },
};

const RERUNNABLE: ReadonlySet<DryRunState> = new Set<DryRunState>(['PASSED', 'FAILED', 'NO_ANSWER', 'NOT_RUN']);

/** "45 s", "12 min" or "3 h": how old the agent's report is. */
export function formatAge(seconds: number): string {
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

function dryRunText(dryRun: DryRun): string | null {
  switch (dryRun.state) {
    case 'REQUESTED':
    case 'SENT':
      return 'The agent checks this fix with its next report.';
    case 'NO_ANSWER':
      return "The agent didn't answer. Check that it is running, then run the dry run again.";
    case 'NOT_RUN':
      return 'Not checked yet.';
    case 'UNAVAILABLE':
      return dryRun.unavailable_reason;
    default:
      return dryRun.details;
  }
}

/** A pending fix's preview (what changes, how many pods, what users notice), its dry run and its rollback plan, on
 * the Approvals page and on an incident's. */
export default function ApprovalReview({ preview, dryRun, rollbackPlan, onRunDryRun, running = false }: ApprovalReviewProps) {
  if (!preview && !dryRun && !rollbackPlan) return null;
  const pods = preview?.pods_replaced;
  const status = dryRun ? DRY_RUN_LABEL[dryRun.state] ?? DRY_RUN_LABEL.NOT_RUN : null;
  const text = dryRun ? dryRunText(dryRun) : null;
  const undoable = rollbackPlan ? REVERSIBLE_LABEL[rollbackPlan.reversible] ?? REVERSIBLE_LABEL.no : null;

  return (
    <div className="approval-review">
      {preview && (
        <section className="approval-review-part" aria-label="What this fix changes">
          <h4 className="approval-review-heading">What it changes</h4>
          <p className="approval-review-text">{preview.change}</p>
          {preview.runbook && (
            <div className="approval-review-runbook">
              <p className="approval-review-meta">
                Runbook <strong>{preview.runbook.name}</strong>, version {preview.runbook.version}: stops at the first step that fails.
              </p>
              <ol className="approval-review-steps" aria-label="Runbook steps">
                {preview.runbook.step_texts.map((text, index) => (
                  // Steps can repeat, so the position is part of the key.
                  <li key={`${index}-${text}`}>{text}</li>
                ))}
              </ol>
            </div>
          )}
          <ul className="approval-review-facts">
            {pods != null && <li>{pods === 0 ? 'No pod replaced' : `${pods} ${pods === 1 ? 'pod' : 'pods'} replaced`}</li>}
            {preview.replicas != null && preview.ready_replicas != null && (
              <li>{preview.ready_replicas} of {preview.replicas} ready now</li>
            )}
            {preview.strategy && <li>{preview.strategy}</li>}
            {preview.revision && <li>Revision {preview.revision}</li>}
            {preview.image && <li className="approval-review-mono">{preview.image}</li>}
            {preview.cluster_wide && <li className="approval-review-fact-warning">Affects the whole cluster</li>}
          </ul>
          {preview.impact && (
            <p className={`approval-review-impact approval-tone-${IMPACT_TONE[preview.impact.level] ?? 'muted'}`}>
              {preview.impact.summary}
            </p>
          )}
          {preview.data_age_seconds != null && (
            <p className="approval-review-meta">From the agent&apos;s report {formatAge(preview.data_age_seconds)} ago.</p>
          )}
        </section>
      )}

      {dryRun && status && (
        <section className="approval-review-part" aria-label="Dry run">
          <h4 className="approval-review-heading">
            Dry run <span className={`approval-review-badge approval-tone-${status.tone}`}>{status.label}</span>
          </h4>
          {text && <p className="approval-review-text">{text}</p>}
          {dryRun.memory_limit && (
            <p className="approval-review-text">
              New memory limit: <strong>{dryRun.memory_limit}</strong>
              {dryRun.container ? ` (container ${dryRun.container})` : ''}
            </p>
          )}
          {dryRun.stderr && <code className="approval-review-code approval-review-error">{dryRun.stderr}</code>}
          {(dryRun.commands || []).map((command) => (
            <code key={command} className="approval-review-code">{command}</code>
          ))}
          {onRunDryRun && RERUNNABLE.has(dryRun.state) && (
            <button type="button" className="btn btn-secondary zq-inc-btn-sm" onClick={onRunDryRun} disabled={running}>
              {running ? 'Asking the agent…' : dryRun.state === 'NOT_RUN' ? 'Run a dry run' : 'Run the dry run again'}
            </button>
          )}
        </section>
      )}

      {rollbackPlan && undoable && (
        <section className="approval-review-part" aria-label="If it fails">
          <h4 className="approval-review-heading">
            If it fails <span className={`approval-review-badge approval-tone-${undoable.tone}`}>{undoable.label}</span>
          </h4>
          <p className="approval-review-text">{rollbackPlan.on_failure}</p>
          <p className="approval-review-meta approval-review-watch">{rollbackPlan.watch}</p>
          <p className="approval-review-text">{rollbackPlan.undo}</p>
          {rollbackPlan.undo_commands.map((command) => (
            <code key={command} className="approval-review-code">{command}</code>
          ))}
          {rollbackPlan.caveats.length > 0 && (
            <ul className="approval-review-caveats">
              {rollbackPlan.caveats.map((caveat) => <li key={caveat}>{caveat}</li>)}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
