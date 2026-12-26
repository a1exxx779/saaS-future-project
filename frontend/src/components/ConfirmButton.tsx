import { useEffect, useRef, useState } from 'react';
import { Trash2 } from 'lucide-react';

export interface ConfirmButtonProps {
  /** "Delete": what it does, once confirmed. */
  action: string;
  /** What it is done to, for a screen reader. */
  name: string;
  onConfirm: () => void;
  disabled?: boolean;
}

/** A button for what can't be undone: the first press asks, with the keyboard on the way out. */
export default function ConfirmButton({ action, name, onConfirm, disabled = false }: ConfirmButtonProps) {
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

  if (!asking) {
    return (
      <button ref={start} type="button" className="btn btn-secondary zq-btn-sm zq-btn-danger" aria-label={`${action} ${name}`} onClick={() => ask(true)} disabled={disabled}>
        <Trash2 size={12} aria-hidden="true" /> {action}
      </button>
    );
  }
  return (
    <>
      <button type="button" className="btn btn-secondary zq-btn-sm zq-btn-danger" aria-label={`Confirm ${action.toLowerCase()} ${name}`} onClick={() => { ask(false); onConfirm(); }} disabled={disabled}>
        Confirm {action.toLowerCase()}
      </button>
      <button ref={keep} type="button" className="btn btn-secondary zq-btn-sm" onClick={() => ask(false)}>Keep</button>
    </>
  );
}
