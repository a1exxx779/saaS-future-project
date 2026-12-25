import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { ShieldAlert } from 'lucide-react';
import Modal from './Modal';

export default function SecurityAuditModal({ onClose, clusterCount }) {
  const [audit, setAudit] = useState(null);
  const [loading, setLoading] = useState(true);
  // Without results there is no score: showing one would claim that nothing was found.
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    apiFetch('/api/v1/security-audit')
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .then((data) => {
        const usable = Boolean(data) && Array.isArray(data.findings);
        setAudit(usable ? data : null);
        setFailed(!usable);
        setLoading(false);
      });
  }, []);

  useEffect(load, [load]);

  return (
    <Modal
      onClose={onClose}
      maxWidth="900px"
      ariaLabelledBy="security-audit-modal-title"
      headerContent={(
        <div>
          <h2 id="security-audit-modal-title" style={{ fontSize: 'var(--text-xl)', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <ShieldAlert color="var(--color-cyan-500)" size={24} />
            Security checks
          </h2>
          <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginTop: '4px' }}>
            How the pods in your clusters are set up, and what Trivy Operator reports where it is installed
          </p>
        </div>
      )}
    >

        {loading ? (
          <div className="zq-empty-cell" role="status">Loading the results…</div>
        ) : failed ? (
          <div className="zq-approvals-error" role="alert">
            <span>Couldn’t load the security checks, so there is no score to show.</span>
            <button type="button" className="btn btn-secondary" onClick={load}>Try again</button>
          </div>
        ) : clusterCount === 0 ? (
          <div className="zq-empty-cell">No cluster is connected, so nothing was checked yet.</div>
        ) : (
          <div>
            {/* Score Hero Banner */}
            <div style={{
              background: 'var(--surface-subtle)',
              border: '1px solid var(--border-color)',
              borderRadius: 'var(--radius-lg)',
              padding: '24px',
              display: 'flex',
              justify: 'space-between',
              alignItems: 'center',
              marginBottom: '24px'
            }}>
              <div>
                <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Score
                </span>
                <div style={{ display: 'flex', alignItems: 'baseline', gap: '12px', marginTop: '6px' }}>
                  <span style={{ fontSize: 'var(--text-4xl)', fontWeight: 700, color: 'var(--color-cyan-500)', fontFamily: 'var(--font-heading)' }}>
                    {audit.security_score} / 100
                  </span>
                  <span className="badge badge-healthy" style={{ fontSize: 'var(--text-lg)', padding: '6px 14px' }}>
                    Grade {audit.security_grade}
                  </span>
                </div>
                <p className="zq-field-hint">
                  Each failing check counts once, weighted by its severity and how many resources fail it.
                </p>
                {Array.isArray(audit.score_breakdown) && audit.score_breakdown.length > 0 && (
                  <p className="zq-field-hint">
                    Costs the most:{' '}
                    {audit.score_breakdown
                      .slice(0, 3)
                      .map((c) => `${c.title} (${c.severity.toLowerCase()}, ${c.affected} affected)`)
                      .join(' · ')}
                  </p>
                )}
              </div>

              <div style={{ display: 'flex', gap: '16px', textAlign: 'center' }}>
                <div style={{ background: 'rgba(var(--rgb-red-500), 0.08)', padding: '12px 18px', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(var(--rgb-red-500), 0.3)' }}>
                  <div style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-red-500)' }}>
                    {audit.critical_vulnerabilities ?? audit.critical_severity_count ?? 0}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-secondary)' }}>Critical</div>
                </div>

                <div style={{ background: 'rgba(var(--rgb-amber-500), 0.08)', padding: '12px 18px', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(var(--rgb-amber-500), 0.3)' }}>
                  <div style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-amber-500)' }}>
                    {audit.high_risks ?? audit.high_severity_count ?? 0}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-secondary)' }}>High</div>
                </div>

                <div style={{ background: 'rgba(var(--rgb-cyan-500), 0.08)', padding: '12px 18px', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(var(--rgb-cyan-500), 0.3)' }}>
                  <div style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-cyan-400)' }}>
                    {audit.medium_risks ?? audit.medium_severity_count ?? 0}
                  </div>
                  <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-secondary)' }}>Medium</div>
                </div>
              </div>
            </div>

            <TrivyOperatorNotes clusters={audit.trivy_operator} />
            <ComplianceReports reports={audit.compliance} />

            {/* Findings Table */}
            <table className="data-table">
              <thead>
                <tr>
                  <th>Severity</th>
                  <th>Category</th>
                  <th>Resource</th>
                  <th>What was found, and how to fix it</th>
                </tr>
              </thead>
              <tbody>
                {audit.findings.length === 0 && (
                  <tr><td colSpan={4} className="zq-empty-cell">No check found a problem.</td></tr>
                )}
                {audit.findings.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <span className={`badge ${item.severity === 'CRITICAL' || item.severity === 'HIGH' ? 'badge-critical' : (item.severity === 'LOW' ? 'badge-offline' : 'badge-warning')}`}>
                        {item.severity}
                      </span>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600, color: 'var(--accent-cyan)' }}>{item.category}</div>
                      {item.standard ? <div className="zq-text-muted">{item.standard}</div> : null}
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{item.resource}</div>
                      <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>ns: {item.namespace}</span>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600, color: 'var(--color-slate-50)', marginBottom: '2px' }}>{item.title}</div>
                      <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', marginBottom: '4px' }}>{item.description}</div>
                      <code style={{ background: 'rgba(var(--rgb-black), 0.5)', padding: '4px 8px', borderRadius: 'var(--radius-sm)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)', display: 'block' }}>
                        Fix: {item.remediation}
                      </code>
                      {Array.isArray(item.references) && item.references.length ? (
                        <div className="zq-audit-links">
                          {item.references.map((link) => (
                            <a key={link} href={link} target="_blank" rel="noopener noreferrer">{linkLabel(link)}</a>
                          ))}
                        </div>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </Modal>
  );
}

const READ_PROBLEMS = {
  not_installed: 'Trivy Operator is not installed, so there are no image vulnerability or compliance (CIS, NSA) reports.',
  forbidden: "the agent isn't allowed to read Trivy Operator's reports: upgrade its Helm chart.",
  error: "the agent couldn't read Trivy Operator's reports; see its log.",
};

// Why Trivy Operator's results are or aren't in the audit, per cluster.
function TrivyOperatorNotes({ clusters }) {
  if (!Array.isArray(clusters) || !clusters.length) return null;
  return (
    <ul className="zq-audit-notes" aria-label="Trivy Operator">
      {clusters.map((c) => {
        let text;
        if (!c.reported) {
          text = 'its agent is older than 1.9.0 and does not read Trivy Operator. Update the agent to see its reports.';
        } else if (c.vulnerabilities === 'ok' || c.config_audit === 'ok') {
          const shown = c.failed_checks_shown < c.failed_checks_total ? ` (the ${c.failed_checks_shown} most severe shown)` : '';
          text = `Trivy Operator scanned ${c.images_scanned} images and reports ${c.failed_checks_total} failed configuration checks${shown}.`;
        } else {
          text = READ_PROBLEMS[c.vulnerabilities] || READ_PROBLEMS.error;
        }
        return (
          <li key={c.cluster_name}>
            <strong>{c.cluster_name}</strong>: {text}
          </li>
        );
      })}
    </ul>
  );
}

// The compliance frameworks Trivy Operator checked each cluster against, under their own names.
function ComplianceReports({ reports }) {
  if (!Array.isArray(reports) || !reports.length) return null;
  return (
    <section className="zq-audit-compliance" aria-labelledby="security-audit-compliance">
      <h3 id="security-audit-compliance">Compliance (Trivy Operator)</h3>
      <table className="data-table">
        <thead>
          <tr>
            <th>Framework</th>
            <th>Cluster</th>
            <th>Passed</th>
            <th>Failed</th>
            <th>Failing controls</th>
          </tr>
        </thead>
        <tbody>
          {reports.map((r) => (
            <tr key={`${r.cluster_name}-${r.framework_id || r.framework}`}>
              <td>{r.framework}</td>
              <td>{r.cluster_name}</td>
              <td>{r.pass_count}</td>
              <td>{r.fail_count}</td>
              <td>
                {r.failed_controls.length ? (
                  <ul className="zq-audit-controls">
                    {r.failed_controls.slice(0, 8).map((c) => (
                      <li key={c.id}>{c.id} {c.name} ({c.severity}, {c.total_fail} failed)</li>
                    ))}
                    {r.failed_controls.length > 8 ? <li className="zq-text-muted">and {r.failed_controls.length - 8} more</li> : null}
                  </ul>
                ) : 'None'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function linkLabel(link) {
  const last = link.split('/').filter(Boolean).pop();
  return last || link;
}
