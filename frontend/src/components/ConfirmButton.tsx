import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Trash2 } from 'lucide-react';

export interface ConfirmButtonProps {
  /** "Delete": what it does, once confirmed. */
  action: string;
  /** What it is done to, for a screen reader. */
  name: string;
  onConfirm: () => void;
  disabled?: boolean;
  /** On the button that does it, when "Confirm …" doesn't read well. */
  confirm?: string;
  /** Before the action, when it isn't a deletion. */
  icon?: ReactNode;
}

/** A button for what can't be undone: the first press asks, with the keyboard on the way out. */
export default function ConfirmButton({ action, name, onConfirm, disabled = false, confirm = `Confirm ${action.toLowerCase()}`, icon }: ConfirmButtonProps) {
  const [asking, setAsking] = useState(false);
  const touched = useRef(false);
  const start = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (touched.current) (asking ? keep : start).current?.focus();
  }, [asking]);
  const ask = (next: boolean) => {
    touched.current = true;
    setAsking(next);
  };
  const look = `btn btn-secondary zq-btn-sm${icon ? '' : ' zq-btn-danger'}`;

  if (!asking) {
    return (
      <button ref={start} type="button" className={look} aria-label={`${action} ${name}`} onClick={() => ask(true)} disabled={disabled}>
        {icon ?? <Trash2 size={12} aria-hidden="true" />} {action}
      </button>
    );
  }
  return (
    <>
      <button type="button" className={look} aria-label={`${confirm} ${name}`} onClick={() => { ask(false); onConfirm(); }} disabled={disabled}>
        {confirm}
      </button>
      <button ref={keep} type="button" className="btn btn-secondary zq-btn-sm" onClick={() => ask(false)}>Keep</button>
    </>
  );
}
