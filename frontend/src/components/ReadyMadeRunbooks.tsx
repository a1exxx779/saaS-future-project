import { useId, useState } from 'react';
import { Plus } from 'lucide-react';
import type { ReadyMadeRunbook, Runbook } from '../utils/runbooks';
import PagePanel from './PagePanel';

export interface ReadyMadeRunbooksProps {
  readyMade: ReadyMadeRunbook[];
  /** The organization's own. */
  runbooks: Runbook[];
  onUse: (chosen: ReadyMadeRunbook) => void;
}

/** Runbooks for common failures to start from. Choosing one fills in the editor; nothing exists until it is saved. */
export default function ReadyMadeRunbooks({ readyMade, runbooks, onUse }: ReadyMadeRunbooksProps) {
  const id = useId();
  const [asked, setAsked] = useState<boolean | null>(null);
  const open = asked ?? runbooks.length === 0; // in view until there is one of their own
  if (readyMade.length === 0) return null;
  return (
    <PagePanel
      title="Ready-made runbooks" note="For common failures. Choose one, change what you like, and save it. Until then it does nothing."
      actions={<button type="button" className="btn btn-secondary" aria-expanded={open} onClick={() => setAsked(!open)}>{open ? 'Hide them' : `Show all ${readyMade.length}`}</button>}
    >
      {open && (
        <ul className="zq-ready-made">
          {readyMade.map((rb, n) => (
            <li key={rb.name}>
              <h3 id={`${id}-${n}`}>{rb.name}</h3>
              <p className="zq-section-note">{rb.description}</p>
              <details className="zq-inc-more">
                <summary aria-describedby={`${id}-${n}`}>Show its {rb.step_texts.length} steps</summary>
                <ol className="zq-runbook-summary">{rb.step_texts.map((text, i) => <li key={i}>{text}</li>)}</ol>
              </details>
              {runbooks.some((own) => own.name === rb.name)
                ? <p className="zq-section-note">Already one of your runbooks.</p>
                : <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => onUse(rb)} aria-label={`Use this one: ${rb.name}`}><Plus size={13} aria-hidden="true" /> Use this one</button>}
            </li>
          ))}
        </ul>
      )}
    </PagePanel>
  );
}
