import React from 'react';

/** What the AI looked up before a diagnosis (backend/app/services/ai_investigation.py). Nothing for any other one. */
export default function AiChecks({ checks }: { checks?: string[] | null }) {
  if (!checks || checks.length === 0) return null;
  return (
    <details className="zq-details-log">
      <summary className="zq-ai-checks-title">What the AI checked ({checks.length})</summary>
      <div className="zq-details-log-body">
        <ul className="zq-ai-checks">
          {checks.map((check) => (
            <li key={check}>{check}</li>
          ))}
        </ul>
      </div>
    </details>
  );
}
