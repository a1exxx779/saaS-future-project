import { CopyButton } from './CopyValue';
import '../styles/command.css';

export interface CommandBlockProps {
  /** What is copied, for a screen reader: "the install command". */
  label: string;
  command: string;
  testId?: string;
}

/** A command to run, all of it visible, with its Copy button. */
export default function CommandBlock({ label, command, testId }: CommandBlockProps) {
  return (
    <div className="zq-command">
      <pre data-testid={testId}>{command}</pre>
      <CopyButton label={label} value={command} className="zq-btn-sm" />
    </div>
  );
}
