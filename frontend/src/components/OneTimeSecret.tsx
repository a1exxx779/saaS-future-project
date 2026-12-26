import type { ReactNode } from 'react';
import { CopyButton } from './CopyValue';

export interface OneTimeSecretProps {
  /** "Signing secret for On-call": what it is. */
  title: string;
  value: string;
  testId: string;
  onDone: () => void;
  /** How to use it. */
  children: ReactNode;
}

/** A secret the server shows once: to copy now. */
export default function OneTimeSecret({ title, value, testId, onDone, children }: OneTimeSecretProps) {
  return (
    <div className="zq-secret" role="status">
      <strong>{title}. Copy it now: it won’t be shown again.</strong>
      <div className="zq-code-row">
        <code data-testid={testId}>{value}</code>
        <CopyButton label="the secret" value={value} className="zq-btn-sm" />
      </div>
      <div className="zq-section-note">{children}</div>
      <button type="button" className="btn btn-secondary zq-btn-sm" onClick={onDone}>Done</button>
    </div>
  );
}
