import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { useClusterLoad } from '../hooks/useClusterLoad';
import { ClustersNotice } from './FleetListParts';
import Modal from './Modal';
import Placeholder, { CardsShape, TilesShape } from './Placeholder';
import StateBadge from './StateBadge';
import type { ClusterHealth } from '../utils/clusterHealth';
import type { ComplianceReport, SecurityAudit, TrivyOperatorStatus } from '../types/api';
import { count } from '../utils/words';
import '../styles/dialogs.css';

// The shape and colour of a severity. Low ones are neither.
const SEVERITY: Record<string, ClusterHealth> = { CRITICAL: 'critical', HIGH: 'critical', MEDIUM: 'warning', LOW: 'offline' };
const severityName = (severity: string): string => severity.charAt(0) + severity.slice(1).toLowerCase();

/** The server puts commands between backticks. */
const withCode = (text?: string | null) => (text || '').split('`').map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part));

export interface SecurityAuditModalProps {
  onClose: () => void;
  clusterCount: number;
  /** How many of them never reported. The server finds nothing in those, which is no result. */
  silentCount?: number;
}

export default function SecurityAuditModal({ onClose, clusterCount, silentCount = 0 }: SecurityAuditModalProps) {
  const { loaded } = useClusterLoad();
  const [audit, setAudit] = useState<SecurityAudit | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    apiFetch('/api/v1/security-audit')
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .then((data: SecurityAudit | null) => {
        setAudit(data && Array.isArray(data.findings) ? data : null);
        setLoading(false);
      });
  }, []);

  useEffect(load, [load]);

  return (
    <Modal
      onClose={onClose}
      maxWidth="900px"
      overlayClassName="modal-overlay zq-overlay-top"
      ariaLabelledBy="security-audit-modal-title"
      headerContent={(
        <div>
          <h2 id="security-audit-modal-title">Security checks</h2>
          <p className="zq-section-note">How the pods in your clusters are set up, and what Trivy Operator reports where it is installed</p>
        </div>
      )}
    >
        {loading ? (
          <Placeholder text="Loading the results…"><TilesShape tiles={4} /><CardsShape cards={2} /></Placeholder>
        ) : !audit ? ( // no results, so no score: showing one would claim that nothing was found
          <div className="zq-approvals-error" role="alert">
            <span>Couldn’t load the security checks, so there is no score to show.</span>
            <button type="button" className="btn btn-secondary" onClick={load}>Try again</button>
          </div>
        ) : clusterCount === 0 && !loaded ? <ClustersNotice /> : clusterCount === 0 ? (
          <div className="zq-empty-cell">No cluster is connected, so nothing was checked yet.</div>
        ) : silentCount === clusterCount ? (
          <div className="zq-empty-cell">No cluster has reported yet, so nothing was checked.</div>
        ) : (
          <div>
            {silentCount > 0 && (
              <p className="zq-section-note">{count(silentCount, 'cluster hasn’t', 'clusters haven’t')} reported yet and {silentCount === 1 ? 'isn’t' : 'aren’t'} in this score.</p>
            )}
            <div className="zq-score">
              <div>
                <div className="zq-tile-title">Score</div>
                <div className="zq-score-value">{audit.security_score} / 100 <span>Grade {audit.security_grade}</span></div>
              </div>
              <dl>
                {([
                  ['critical', 'Critical', audit.critical_vulnerabilities ?? audit.critical_severity_count],
                  ['critical', 'High', audit.high_risks ?? audit.high_severity_count],
                  ['warning', 'Medium', audit.medium_risks ?? audit.medium_severity_count],
                ] as [ClusterHealth, string, number | undefined][]).map(([health, name, found]) => (
                  <div key={name}>
                    <dt><span className={`pulse-dot ${health}`} aria-hidden="true" />{name}</dt>
                    <dd>{found ?? 0}</dd>
                  </div>
                ))}
              </dl>
              <p className="zq-section-note">
                Each failing check counts once, weighted by its severity and how many resources fail it.
              </p>
              {Array.isArray(audit.score_breakdown) && audit.score_breakdown.length > 0 && (
                <p className="zq-section-note">
                  Costs the most:{' '}
                  {audit.score_breakdown
                    .slice(0, 3)
                    .map((c) => `${c.title} (${c.severity.toLowerCase()}, ${c.affected} affected)`)
                    .join(' · ')}
                </p>
              )}
            </div>

            <TrivyOperatorNotes clusters={audit.trivy_operator} />
            <ComplianceReports reports={audit.compliance} />

            {audit.findings.length === 0 ? <p className="zq-empty-cell">No check found a problem.</p> : (
              <table className="data-table zq-stack-table zq-dialog-table" aria-label="Findings">
                <thead>
                  <tr>{['Severity', 'Where', 'Check', 'What was found, and how to fix it'].map((title) => <th key={title}>{title}</th>)}</tr>
                </thead>
                <tbody>
                  {audit.findings.map((item) => (
                    <tr key={item.id}>
                      <td><StateBadge health={SEVERITY[item.severity] || 'warning'}>{severityName(item.severity)}</StateBadge></td>
                      <td data-label="Where">
                        <div>
                          <strong>{item.resource}</strong>
                          <div className="zq-section-note">{[item.namespace && `in ${item.namespace}`, item.cluster_name && `on ${item.cluster_name}`].filter(Boolean).join(' ')}</div>
                        </div>
                      </td>
                      <td data-label="Check">
                        <div>
                          {item.category}
                          {item.standard ? <div className="zq-section-note">{item.standard}</div> : null}
                        </div>
                      </td>
                      <td className="zq-finding">
                        <strong>{item.title}</strong>
                        <p>{item.description}</p>
                        <p>Fix: {withCode(item.remediation)}</p>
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
            )}
          </div>
        )}
    </Modal>
  );
}

const READ_PROBLEMS: Record<string, string> = {
  not_installed: 'Trivy Operator is not installed, so there are no image vulnerability or compliance (CIS, NSA) reports.',
  forbidden: "the agent isn't allowed to read Trivy Operator's reports: upgrade its Helm chart.",
  error: "the agent couldn't read Trivy Operator's reports; see its log.",
};

function trivyNote(c: TrivyOperatorStatus): string {
  if (!c.reported) return 'the agent is older than 1.9.0 and does not read Trivy Operator. Update the agent to see its reports.';
  if (c.vulnerabilities !== 'ok' && c.config_audit !== 'ok') return READ_PROBLEMS[c.vulnerabilities] || READ_PROBLEMS.error;
  const shown = c.failed_checks_shown < c.failed_checks_total ? ` (the ${c.failed_checks_shown} most severe shown)` : '';
  return `Trivy Operator scanned ${c.images_scanned} images and reports ${c.failed_checks_total} failed configuration checks${shown}.`;
}

// Why Trivy Operator's results are or aren't in the audit. Clusters with the same answer share a line.
function TrivyOperatorNotes({ clusters }: { clusters: TrivyOperatorStatus[] }) {
  if (!Array.isArray(clusters) || !clusters.length) return null;
  const notes = new Map<string, string[]>();
  for (const c of clusters) notes.set(trivyNote(c), [...(notes.get(trivyNote(c)) || []), c.cluster_name]);
  return (
    <ul className="zq-audit-notes" aria-label="Trivy Operator">
      {[...notes].map(([note, names]) => <li key={note}><strong>{names.join(', ')}</strong>: {note}</li>)}
    </ul>
  );
}

// The compliance frameworks Trivy Operator checked each cluster against, under their own names.
function ComplianceReports({ reports }: { reports: ComplianceReport[] }) {
  if (!Array.isArray(reports) || !reports.length) return null;
  return (
    <section className="zq-audit-compliance" aria-labelledby="security-audit-compliance">
      <h3 id="security-audit-compliance">Compliance (Trivy Operator)</h3>
      <table className="data-table zq-stack-table zq-dialog-table" aria-label="Compliance">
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
              <td data-label="Cluster">{r.cluster_name}</td>
              <td data-label="Passed">{r.pass_count}</td>
              <td data-label="Failed">{r.fail_count}</td>
              <td data-label="Failing">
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

function linkLabel(link: string): string {
  const last = link.split('/').filter(Boolean).pop();
  return last || link;
}
