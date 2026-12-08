import React from 'react';
import {
  Activity,
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  X,
  XCircle,
  Zap,
} from 'lucide-react';

/**
 * @param {{
 *   cluster: Record<string, any>;
 *   healingLoading: boolean;
 *   aiScanResult: Record<string, any> | null;
 *   setAiScanResult: (val: Record<string, any> | null) => void;
 *   remediationHistory: Array<Record<string, any>>;
 *   fetchRemediationStatus: () => void;
 *   healingResult: Record<string, any> | null;
 *   setHealingResult: (val: Record<string, any> | null) => void;
 *   copiedFix: boolean;
 *   handleCopyFix: (cmd: string) => void;
 *   showRawStderr: boolean;
 *   setShowRawStderr: (val: boolean) => void;
 *   onNavigateApprovals?: (() => void) | null;
 * }} props
 */
export function ClusterDetailBanners({
  cluster,
  healingLoading,
  aiScanResult,
  setAiScanResult,
  remediationHistory,
  fetchRemediationStatus,
  healingResult,
  setHealingResult,
  copiedFix,
  handleCopyFix,
  showRawStderr,
  setShowRawStderr,
  onNavigateApprovals = null,
}) {
  const latestRemediation = remediationHistory && remediationHistory.length > 0 ? remediationHistory[0] : null;
  const affectedService =
    cluster.issues && cluster.issues[0]
      ? (cluster.issues[0].pod_name || '').split('-')[0] || 'Payment API'
      : null;

  return (
    <>
      {cluster.overall_status === 'Offline' && (
        <div className="zq-banner zq-banner--offline">
          <Server size={18} color="var(--text-secondary)" />
          <div>
            <strong>Cluster is Currently Offline:</strong> Outbound push agent disconnected or environment is dormant. Showing last recorded telemetry state.
          </div>
        </div>
      )}

      {healingLoading && (
        <div className="zq-banner zq-banner--info">
          <Zap size={18} color="#60A5FA" className="spin" />
          <span>
            Dispatching zero-downtime remediation to <strong>{cluster.name}</strong>...
          </span>
        </div>
      )}

      {aiScanResult && (() => {
        const isScanFailed = aiScanResult.status === 'FAILED';
        return (
          <div className={`zq-banner ${isScanFailed ? 'zq-banner--critical' : 'zq-banner--ai'}`}>
            <div className="zq-between-start">
              <div className="zq-row">
                {isScanFailed ? (
                  <XCircle size={20} color="var(--status-critical)" />
                ) : (
                  <Bot size={20} color="#C084FC" />
                )}
                <div>
                  <h4
                    style={{
                      margin: 0,
                      fontSize: 'var(--text-base)',
                      color: isScanFailed ? 'var(--status-critical-fg)' : '#E9D5FF',
                      fontWeight: 700,
                    }}
                  >
                    {isScanFailed
                      ? 'Autonomous AI Scan Failed'
                      : `Autonomous AI Scan Completed (${aiScanResult.ai_provider || 'Built-in SRE Engine'})`}
                  </h4>
                  <p style={{ margin: '4px 0 0 0', fontSize: 'var(--text-sm)', color: isScanFailed ? '#FECACA' : 'var(--status-offline-fg)' }}>
                    {aiScanResult.message || aiScanResult.detail || aiScanResult.error_message}
                  </p>
                </div>
              </div>
              <button
                type="button"
                className="zq-icon-dismiss"
                onClick={() => setAiScanResult(null)}
                aria-label="Dismiss AI scan result"
                title="Dismiss"
              >
                <X size={16} />
              </button>
            </div>
            {aiScanResult.scan_results && aiScanResult.scan_results.length > 0 && (
              <div className="zq-stack-sm" style={{ marginTop: 'var(--space-3)' }}>
                {aiScanResult.scan_results.map((sr, i) => (
                  <div
                    key={i}
                    style={{
                      background: 'var(--surface-inset)',
                      border: '1px solid var(--border-color)',
                      borderRadius: 'var(--radius-sm)',
                      padding: 'var(--space-3)',
                      fontSize: 'var(--text-xs)',
                    }}
                  >
                    <div className="zq-between" style={{ marginBottom: 'var(--space-1)' }}>
                      <strong style={{ color: 'var(--text-primary)' }}>
                        {sr.namespace}/{sr.pod_name} ({sr.status})
                      </strong>
                      <span style={{ color: 'var(--status-healthy-fg)', fontWeight: 600 }}>
                        Action: {sr.action_type} {sr.queued_action_id ? `• Queued (#${sr.queued_action_id})` : ''}
                      </span>
                    </div>
                    <div style={{ color: '#93C5FD' }}>
                      <strong>Root Cause:</strong> {sr.root_cause}
                    </div>
                    <div style={{ color: 'var(--text-code)', fontFamily: 'var(--font-mono)', marginTop: 'var(--space-1)' }}>
                      {sr.kubectl_command}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })()}

      {latestRemediation && (
        <div className="zq-banner--subtle zq-between">
          <div className="zq-row" style={{ fontSize: 'var(--text-xs)' }}>
            <Activity size={16} color="#38BDF8" />
            <div>
              <strong style={{ color: 'var(--text-primary)' }}>Latest Closed-Loop Remediation:</strong>{' '}
              <span style={{ color: 'var(--status-offline-fg)', fontFamily: 'var(--font-mono)' }}>
                {latestRemediation.namespace}/{latestRemediation.pod_name} ({latestRemediation.action_type})
              </span>
            </div>
          </div>
          <div className="zq-row">
            <span
              className={`badge ${
                latestRemediation.status === 'COMPLETED'
                  ? 'badge-healthy'
                  : latestRemediation.status === 'FAILED'
                    ? 'badge-critical'
                    : 'badge-warning'
              }`}
              style={{ fontSize: 'var(--text-2xs)', fontWeight: 700 }}
            >
              {latestRemediation.status === 'COMPLETED'
                ? '✅ VERIFIED HEALTHY'
                : latestRemediation.status === 'FAILED' || latestRemediation.status === 'REJECTED'
                  ? '❌ VERIFICATION FAILED'
                  : latestRemediation.status === 'PENDING_APPROVAL'
                    ? '🛡️ AWAITING HUMAN APPROVAL'
                    : '⏳ QUEUED FOR AGENT EXECUTION'}
            </span>
            <button
              type="button"
              className="zq-icon-dismiss"
              onClick={() => fetchRemediationStatus()}
              aria-label="Refresh verification status"
              title="Refresh verification status"
            >
              <RefreshCw size={13} />
            </button>
          </div>
        </div>
      )}

      {healingResult && (() => {
        const isPendingApproval = healingResult.status === 'PENDING_APPROVAL';
        const isQueued = healingResult.status === 'QUEUED' || healingResult.status === 'QUEUED_FOR_AGENT';
        const isOk = healingResult.status === 'SUCCESS' || isQueued;
        const bannerVariant = isPendingApproval
          ? 'zq-banner--warning'
          : isOk
            ? 'zq-banner--healthy'
            : 'zq-banner--critical';
        return (
          <div className={`zq-banner ${bannerVariant}`}>
            <div className="zq-between-start">
              <div className="zq-row">
                {isPendingApproval ? (
                  <ShieldAlert size={20} color="var(--status-warning)" />
                ) : isOk ? (
                  <Zap size={20} color="var(--status-healthy)" />
                ) : (
                  <XCircle size={20} color="var(--status-critical)" />
                )}
                <div>
                  <h4
                    style={{
                      margin: 0,
                      fontSize: 'var(--text-base)',
                      color: isPendingApproval
                        ? 'var(--status-warning-fg)'
                        : isOk
                          ? 'var(--text-code)'
                          : 'var(--status-critical-fg)',
                      fontWeight: 700,
                    }}
                  >
                    {isPendingApproval
                      ? 'Remediation Queued for Human Approval'
                      : isQueued
                        ? 'Remediation Queued for Agent Execution'
                        : isOk
                          ? 'Remediation Applied Successfully'
                          : `Remediation Blocked: ${healingResult.error_category || healingResult.policy_reason || 'Execution Error'}`}
                  </h4>
                  <p style={{ margin: '4px 0 0 0', fontSize: 'var(--text-sm)', color: isPendingApproval ? '#FDE68A' : isOk ? '#E2E8F0' : '#FECACA' }}>
                    {healingResult.message || healingResult.policy_reason || healingResult.error_message}
                  </p>
                  {isPendingApproval && onNavigateApprovals && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={onNavigateApprovals}
                      style={{
                        marginTop: '10px',
                        padding: '5px 12px',
                        fontSize: 'var(--text-xs)',
                        borderColor: 'var(--status-warning)',
                        color: 'var(--status-warning-fg)',
                      }}
                    >
                      Open Approvals Inbox →
                    </button>
                  )}
                </div>
              </div>
              <button
                type="button"
                className="zq-icon-dismiss"
                onClick={() => setHealingResult(null)}
                aria-label="Dismiss remediation result"
                title="Dismiss"
              >
                <X size={16} />
              </button>
            </div>

            {healingResult.blast_radius && (
              <div
                className="zq-row"
                style={{
                  marginTop: 'var(--space-3)',
                  padding: 'var(--space-2) var(--space-3)',
                  borderRadius: 'var(--radius-xs)',
                  background: isOk ? 'rgba(16, 185, 129, 0.15)' : 'rgba(59, 130, 246, 0.15)',
                  color: isOk ? '#6EE7B7' : '#93C5FD',
                  fontSize: 'var(--text-xs)',
                  fontWeight: 600,
                }}
              >
                <ShieldCheck size={16} />
                <span>
                  <strong>Blast Radius Safety:</strong> {healingResult.blast_radius}
                </span>
              </div>
            )}

            {healingResult.status === 'FAILED' && healingResult.suggested_fix && (
              <div style={{ marginTop: 'var(--space-3)' }}>
                <div
                  className="zq-row"
                  style={{
                    fontSize: 'var(--text-xs)',
                    color: 'var(--text-muted)',
                    textTransform: 'uppercase',
                    letterSpacing: '0.05em',
                    marginBottom: '6px',
                  }}
                >
                  <Terminal size={14} color="#60A5FA" />
                  <span>Recommended SRE Manual Override:</span>
                </div>
                <div className="zq-code-row">
                  <code style={{ color: '#FDE68A' }}>{healingResult.suggested_fix}</code>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => handleCopyFix(healingResult.suggested_fix)}
                    style={{ padding: '4px 10px', fontSize: 'var(--text-2xs)', gap: '4px' }}
                  >
                    {copiedFix ? <Check size={13} color="var(--status-healthy)" /> : <Copy size={13} />}
                    <span>{copiedFix ? 'Copied!' : 'Copy Fix'}</span>
                  </button>
                </div>
              </div>
            )}

            {healingResult.status === 'FAILED' && healingResult.raw_stderr && (
              <div style={{ marginTop: '10px' }}>
                <button
                  type="button"
                  onClick={() => setShowRawStderr(!showRawStderr)}
                  className="zq-icon-dismiss"
                  style={{ fontSize: 'var(--text-xs)', gap: '4px' }}
                >
                  {showRawStderr ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  <span>{showRawStderr ? 'Hide' : 'View'} Raw K8s API Output</span>
                </button>
                {showRawStderr && (
                  <pre className="zq-log-pre" style={{ marginTop: 'var(--space-2)', padding: '10px 14px', background: 'rgba(0,0,0,0.85)', borderRadius: 'var(--radius-xs)' }}>
                    {healingResult.raw_stderr}
                  </pre>
                )}
              </div>
            )}
          </div>
        );
      })()}

      {affectedService && (
        <div
          style={{
            background: 'var(--surface-inset)',
            border: '1px solid var(--border-color)',
            borderRadius: 'var(--radius-lg)',
            padding: 'var(--space-4) var(--space-5)',
            marginBottom: 'var(--space-6)',
          }}
        >
          <div
            className="zq-row"
            style={{
              fontSize: 'var(--text-xs)',
              color: 'var(--text-muted)',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              marginBottom: '10px',
            }}
          >
            <ShieldAlert size={14} color="var(--status-warning)" />
            <span>ZELQORA Incident Blast Radius & Dependency Flow:</span>
          </div>
          <div className="zq-row-wrap" style={{ fontSize: 'var(--text-sm)', fontWeight: 600 }}>
            <span className="badge" style={{ background: 'rgba(59, 130, 246, 0.15)', border: '1px solid rgba(59, 130, 246, 0.3)', color: '#60A5FA' }}>
              Ingress Gateway 🟢
            </span>
            <span style={{ color: 'var(--text-muted)' }}>➔</span>
            <span className="badge badge-healthy">Auth Service 🟢</span>
            <span style={{ color: 'var(--text-muted)' }}>➔</span>
            <span className="badge badge-critical">{affectedService} 🔴 (AFFECTED)</span>
            <span style={{ color: 'var(--text-muted)' }}>➔</span>
            <span className="badge badge-healthy">PostgreSQL DB 🟢</span>
          </div>
        </div>
      )}
    </>
  );
}
