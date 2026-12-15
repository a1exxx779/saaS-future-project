import React from 'react';
import { Search } from 'lucide-react';

interface AiInvestigationToggleProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

/** Settings switch for the AI investigation (v4 item 21): off by default, because it costs more AI requests. */
export default function AiInvestigationToggle({ checked, onChange }: AiInvestigationToggleProps) {
  return (
    <label className={`zq-option${checked ? ' zq-option--on' : ''}`}>
      <span>
        <span className="zq-option-title">
          <Search size={14} aria-hidden="true" />
          Look things up before diagnosing
        </span>
        <span className="zq-option-note" id="ai-investigation-note">
          Your AI checks recent changes, other failing pods, past incidents and nodes, and logs and metrics when Loki or
          Prometheus is connected. It can only read. Uses up to 7 AI requests for a diagnosis instead of 1, billed by
          your AI provider.
        </span>
      </span>
      <input
        type="checkbox"
        aria-label="Look things up before diagnosing"
        aria-describedby="ai-investigation-note"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  );
}
