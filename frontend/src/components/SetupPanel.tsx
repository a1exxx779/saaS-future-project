import { useState } from 'react';
import type { ReactNode } from 'react';
import PagePanel, { WHO } from './PagePanel';

export interface SetupPanelProps {
  title: string;
  /** What it does, in a sentence. */
  note: string;
  /** In its buttons: "Set up OIDC". */
  name: string;
  /** As saved, not as typed. */
  on: boolean;
  /** There is something saved, on or off. */
  saved?: boolean;
  /** What that means now. */
  state: ReactNode;
  /** In view also while the settings are closed: what is wrong, and what is shown only once. */
  notices?: ReactNode;
  /** The settings. What is typed has to be kept outside: closing takes them off the page. */
  children: ReactNode;
}

/** A feature few organizations need: whether it is on, and its technical settings once somebody sets it up or changes it. */
export default function SetupPanel({ title, note, name, on, saved = on, state, notices, children }: SetupPanelProps) {
  const [open, setOpen] = useState(false);
  return (
    <PagePanel title={title} note={note} who={WHO.admins}>
      <div className="zq-rule">
        <div>
          <strong>{on ? 'On' : 'Off'}</strong>
          <p className="zq-section-note">{state}</p>
        </div>
        <button type="button" className="btn btn-secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? `Close the ${name} settings` : saved ? `Change the ${name} settings` : `Set up ${name}`}
        </button>
      </div>
      {notices}
      {open && children}
    </PagePanel>
  );
}
