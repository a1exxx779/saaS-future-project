import { useId } from 'react';
import type { ReactNode } from 'react';

/** Who may change a setting, said under what it does. */
export const WHO = {
  admins: 'Only admins can change this.',
  you: 'Only you can change this.',
  server: 'You see this because you run this server.',
};

export interface PagePanelProps {
  title: string;
  /** What it does, in a sentence. */
  note?: ReactNode;
  who?: string;
  /** Beside the title. */
  actions?: ReactNode;
  children?: ReactNode;
  testId?: string;
}

/** A panel of a page: a title, what it is about, and its contents. */
export default function PagePanel({ title, note, who, actions, children, testId }: PagePanelProps) {
  const id = useId();
  return (
    <section className="zq-page-card" aria-labelledby={id} data-testid={testId}>
      <div className={`zq-between zq-section-head${children ? '' : ' zq-section-head--alone'}`}>
        <div className="zq-panel-title">
          <h2 id={id} className="zq-page-title">{title}</h2>
          {note && <p className="zq-section-note">{note}</p>}
          {who && <p className="zq-section-note">{who}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

/** Said instead of settings that couldn't be loaded: their defaults would look like what is saved. */
export function LoadProblem({ what, error, onRetry }: { what: string; error: string; onRetry: () => void }) {
  return (
    <div className="zq-row-wrap">
      <p className="zq-form-error" role="alert">Couldn&apos;t load {what}: {error}</p>
      <button type="button" className="btn btn-secondary zq-btn-sm" onClick={onRetry}>Try again</button>
    </div>
  );
}
