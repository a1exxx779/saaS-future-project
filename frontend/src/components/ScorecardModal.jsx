import React, { useState, useEffect } from 'react';
import { apiFetch } from '../api/client';
import { Award, Copy, ShieldCheck } from 'lucide-react';
import Modal from './Modal';

export default function ScorecardModal({ clusterId, onClose }) {
  const [scorecard, setScorecard] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    apiFetch(`/api/v1/scorecard/${clusterId || 'cluster-01'}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => setScorecard(data && data.uptime_percentage !== undefined ? data : getFallbackScorecard(clusterId)))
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
          <h2 id="scorecard-modal-title" style={{ fontSize: '1.4rem', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Award color="#10B981" size={24} />
            Cluster Health & SLA Scorecard
          </h2>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: '4px' }}>
            Shareable client health report & uptime SLA certificate.
          </p>
        </div>
      )}
    >

        {scorecard ? (
          <div>
            {/* Scorecard Hero Card */}
            {(() => {
              const isDegraded = scorecard.sla_status === 'DEGRADED' || scorecard.sla_status === 'UNKNOWN';
              const heroBorder = isDegraded ? 'rgba(245, 158, 11, 0.35)' : 'rgba(16, 185, 129, 0.3)';
              const heroBg = isDegraded
                ? 'linear-gradient(135deg, rgba(245, 158, 11, 0.14), rgba(239, 68, 68, 0.12))'
                : 'linear-gradient(135deg, rgba(16, 185, 129, 0.15), rgba(6, 182, 212, 0.15))';
              const heroColor = isDegraded ? '#F59E0B' : '#10B981';
              const badgeClass = isDegraded ? 'badge badge-warning' : 'badge badge-healthy';
              const badgeText =
                scorecard.sla_status === 'DEGRADED'
                  ? 'SLA DEGRADED — REQUIRES ATTENTION'
                  : scorecard.sla_status === 'UNKNOWN'
                    ? 'SLA TELEMETRY PENDING'
                    : 'SLA VERIFIED EXCEEDED';
              return (
                <div
                  style={{
                    background: heroBg,
                    border: `1px solid ${heroBorder}`,
                    borderRadius: '16px',
                    padding: '28px',
                    textAlign: 'center',
                    marginBottom: '24px',
                  }}
                >
                  <span className={badgeClass} style={{ fontSize: '0.85rem', marginBottom: '12px' }}>
                    <ShieldCheck size={16} /> {badgeText}
                  </span>
                  <h3 style={{ fontSize: '1.4rem', color: '#F8FAFC', margin: '8px 0' }}>{scorecard.cluster_name}</h3>
                  <div style={{ fontSize: '3.2rem', fontWeight: 800, color: heroColor, fontFamily: 'var(--font-heading)' }}>
                    {scorecard.uptime_percentage}
                  </div>
                  <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)' }}>Monthly Fleet Availability Score</p>
                </div>
              );
            })()}

            {/* Metrics Breakdown Grid */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '16px', marginBottom: '24px' }}>
              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '10px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Auto-Detected Incidents</div>
                <div style={{ fontSize: '1.6rem', fontWeight: 700, color: '#F8FAFC' }}>{scorecard.monthly_incidents_auto_detected}</div>
              </div>

              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '10px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Incidents Resolved</div>
                <div style={{ fontSize: '1.6rem', fontWeight: 700, color: '#10B981' }}>{scorecard.incidents_resolved}</div>
              </div>

              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '10px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Mean Time to Detect (MTTD)</div>
                <div style={{ fontSize: '1.6rem', fontWeight: 700, color: 'var(--accent-cyan)' }}>
                  {scorecard.mean_time_to_detect_seconds != null ? `${scorecard.mean_time_to_detect_seconds}s` : 'N/A'}
                </div>
              </div>

              <div style={{ background: 'rgba(0,0,0,0.3)', padding: '16px', borderRadius: '10px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Mean Time to Recover (MTTR)</div>
                <div style={{ fontSize: '1.6rem', fontWeight: 700, color: 'var(--accent-purple)' }}>{scorecard.mean_time_to_recover_minutes}m</div>
              </div>
            </div>

            {/* Shareable Link Box (only rendered when a real public status URL is configured) */}
            {scorecard.shareable_url && (
              <div style={{ background: 'var(--bg-card-hover)', padding: '16px', borderRadius: '12px', border: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Shareable Client Status Link:</div>
                  <code style={{ fontSize: '0.85rem', color: 'var(--accent-blue)' }}>{scorecard.shareable_url}</code>
                </div>
                <button className="btn btn-primary" onClick={handleCopyLink} style={{ padding: '8px 14px', fontSize: '0.82rem' }}>
                  <Copy size={14} />
                  <span>{copied ? 'Copied Link!' : 'Copy Shareable Link'}</span>
                </button>
              </div>
            )}
          </div>
        ) : (
          <div style={{ textAlign: 'center', padding: '40px', color: 'var(--text-muted)' }}>Generating scorecard...</div>
        )}
    </Modal>
  );
}

function getFallbackScorecard(id) {
  const cId = id || "cluster-01";
  return {
    cluster_id: cId,
    cluster_name: cId.toUpperCase(),
    uptime_percentage: "N/A",
    sla_status: "UNKNOWN",
    monthly_incidents_auto_detected: 0,
    incidents_resolved: 0,
    mean_time_to_detect_seconds: null,
    mean_time_to_recover_minutes: 0,
    shareable_url: null
  };
}
