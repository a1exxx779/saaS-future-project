import React, { useState, useEffect } from 'react';
import { apiFetch } from '../api/client';
import { Award, Copy, ShieldCheck } from 'lucide-react';
import Modal from './Modal';

export default function ScorecardModal({ clusterId, onClose }) {
  const [scorecard, setScorecard] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!clusterId) {
      // No cluster connected: there is nothing to measure, so don't ask the API about a made-up id.
      setScorecard(getFallbackScorecard(null));
      return;
    }
    apiFetch(`/api/v1/scorecard/${encodeURIComponent(clusterId)}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => setScorecard(data && data.incident_free_percentage !== undefined ? data : getFallbackScorecard(clusterId)))
      .catch(() => setScorecard(getFallbackScorecard(clusterId)));
  }, [clusterId]);

  const handleCopyLink = () => {
    if (scorecard) {
      navigator.clipboard.writeText(scorecard.shareable_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 3000);
    }
  };

  return (
    <Modal
      onClose={onClose}
      maxWidth="650px"
      ariaLabelledBy="scorecard-modal-title"
      headerContent={(
        <div>
          <h2 id="scorecard-modal-title" style={{ fontSize: 'var(--text-xl)', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Award color="var(--color-emerald-500)" size={24} />
            Cluster Incident Scorecard
          </h2>
          <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginTop: '4px' }}>
            Measured pod incidents and recovery times, last 30 days or since the cluster was added. Not an SLA.
          </p>
        </div>
      )}
    >

        {scorecard ? (
          <div>
            {/* Scorecard Hero Card */}
            {(() => {
              const isDegraded = scorecard.incident_status !== 'NO_OPEN_INCIDENTS';
              const heroBorder = isDegraded ? 'rgba(var(--rgb-amber-500), 0.35)' : 'rgba(var(--rgb-emerald-500), 0.3)';
              const heroBg = isDegraded
                ? 'rgba(var(--rgb-amber-500), 0.14)'
                : 'rgba(var(--rgb-emerald-500), 0.15)';
              const heroColor = isDegraded ? 'var(--color-amber-500)' : 'var(--color-emerald-500)';
              const badgeClass = isDegraded ? 'badge badge-warning' : 'badge badge-healthy';
              const badgeText =
                scorecard.incident_status === 'OPEN_INCIDENTS'
                  ? 'OPEN INCIDENTS — REQUIRES ATTENTION'
                  : scorecard.incident_status === 'NO_OPEN_INCIDENTS'
                    ? 'NO OPEN INCIDENTS'
                    : scorecard.incident_status === 'CLUSTER_OFFLINE'
                      ? 'CLUSTER OFFLINE — NO CURRENT TELEMETRY'
                      : 'NO DATA YET';
              return (
                <div
                  style={{
                    background: heroBg,
                    border: `1px solid ${heroBorder}`,
                    borderRadius: 'var(--radius-lg)',
                    padding: '28px',
                    textAlign: 'center',
                    marginBottom: '24px',
                  }}
                >
                  <span className={badgeClass} style={{ fontSize: 'var(--text-sm)', marginBottom: '12px' }}>
                    <ShieldCheck size={16} /> {badgeText}
                  </span>
                  <h3 style={{ fontSize: 'var(--text-xl)', color: 'var(--color-slate-50)', margin: '8px 0' }}>{scorecard.cluster_name}</h3>
                  <div style={{ fontSize: 'var(--text-4xl)', fontWeight: 700, color: heroColor, fontFamily: 'var(--font-heading)' }}>
                    {scorecard.incident_free_percentage}
                  </div>
                  <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)' }}>Incident-free time (pod incidents, not an SLA)</p>
                </div>
              );
            })()}

            {/* Metrics Breakdown Grid */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '16px', marginBottom: '24px' }}>
              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Incidents Detected</div>
                <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-slate-50)' }}>{scorecard.incidents_detected}</div>
              </div>

              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Incidents Resolved</div>
                <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-emerald-500)' }}>{scorecard.incidents_resolved}</div>
              </div>

              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Incidents Without a Resolve Time</div>
                <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--accent-cyan)' }}>
                  {scorecard.incidents_unmeasured ?? 0}
                </div>
              </div>

              <div style={{ background: 'rgba(var(--rgb-black), 0.3)', padding: '16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Mean Time to Recover (MTTR)</div>
                <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--accent-purple-text)' }}>{scorecard.mean_time_to_recover_minutes != null ? `${scorecard.mean_time_to_recover_minutes}m` : 'N/A'}</div>
              </div>
            </div>

            {/* Shareable Link Box (only rendered when a real public status URL is configured) */}
            {scorecard.shareable_url && (
              <div style={{ background: 'var(--bg-card-hover)', padding: '16px', borderRadius: 'var(--radius-lg)', border: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div>
                  <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Shareable Client Status Link:</div>
                  <code style={{ fontSize: 'var(--text-sm)', color: 'var(--accent-blue)' }}>{scorecard.shareable_url}</code>
                </div>
                <button className="btn btn-primary" onClick={handleCopyLink} style={{ padding: '8px 14px', fontSize: 'var(--text-xs)' }}>
                  <Copy size={14} />
                  <span>{copied ? 'Copied Link!' : 'Copy Shareable Link'}</span>
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="zq-empty-cell">Generating scorecard...</div>
        )}
    </Modal>
  );
}

function getFallbackScorecard(id) {
  return {
    cluster_id: id || null,
    cluster_name: id || "No cluster connected",
    incident_free_percentage: "N/A",
    incident_status: "UNKNOWN",
    incidents_detected: 0,
    incidents_resolved: 0,
    incidents_unmeasured: 0,
    mean_time_to_recover_minutes: null,
    shareable_url: null
  };
}
