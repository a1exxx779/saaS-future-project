import { useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import type { FleetCluster } from '../hooks/useClusters';
import type { AccessChange } from '../types/api';
import { messageOf } from '../utils/incidents';
import AccessChanges from './AccessChanges';

export interface AccessFormProps {
  /** For a screen reader. */
  label: string;
  /** What is chosen: another choice takes back what was said about the one before. */
  choice: string;
  /** What is missing before the server can be asked; empty when nothing is. */
  missing: string;
  /** Asks the server: with `preview` it only says whose access would change. */
  send: (preview: boolean) => Promise<AccessChange>;
  /** On the button that does it. */
  action: string;
  none: string;
  userId?: string;
  clusters: FleetCluster[];
  /** There is nothing to fill in: it says whose access changes at once. */
  askNow?: boolean;
  onSaved: (done: AccessChange) => Promise<void> | void;
  onCancel: () => void;
  children?: ReactNode;
}

/** A form that changes what several people may do. It says whose access changes first; the second press does it. */
export default function AccessForm({ label, choice, missing, send, action, none, userId, clusters, askNow = false, onSaved, onCancel, children }: AccessFormProps) {
  const [plan, setPlan] = useState<{ choice: string; change: AccessChange } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const main = useRef<HTMLButtonElement>(null);
  const planned = plan?.choice === choice ? plan.change : null;
  // The buttons are off while the server is asked, and lose the keyboard.
  const asked = useRef(false);
  useEffect(() => {
    if (busy) asked.current = true;
    else if (asked.current) main.current?.focus();
  }, [busy]);

  const go = async () => {
    setError(missing);
    if (missing || busy) return;
    setBusy(true);
    try {
      if (planned) await onSaved(await send(false));
      else setPlan({ choice, change: await send(true) });
    } catch (err) {
      setPlan(null);
      setError(messageOf(err));
    }
    setBusy(false);
  };
  useEffect(() => {
    form.current?.querySelector<HTMLElement>('input, select, button')?.focus();
    if (askNow) go();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, when it opens

  return (
    <form ref={form} className="zq-inline-form zq-access-form" onSubmit={(e: FormEvent) => { e.preventDefault(); go(); }} aria-label={label} noValidate>
      <fieldset className="zq-access-fields" disabled={busy}>{children}</fieldset>
      <div role="status">{planned && <AccessChanges plan={planned} userId={userId} clusters={clusters} none={none} />}</div>
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button ref={main} type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'One moment…' : planned ? action : 'See what changes'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  );
}
