import React from 'react';
import type { ReactNode } from 'react';
import {
  Bot,
  RefreshCw,
  Server,
  ShieldAlert,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import CommandBlock from '../CommandBlock';
import { describeAction, describeRemediationStatus, fixBadge, fixDetails } from '../../utils/remediationStatus';
import type { AgentUpdate, AiScanResult, HealingResult, OpenedCluster, RemediationAction } from '../../types/api';

const HOW_TO_UPDATE = [
  ['With Helm:', "run the Helm install command again with this release's chart. Keep the rbac.profile you use now: the command shown sets it to read-only."],
  ['As a script (agent.py):', 'stop it with Ctrl+C and run its command again. It downloads the new version and asks for the agent token.'],
  ['With kubectl:', 'apply the current manifest again.'],
];

/** Tells the user when the cluster's agent is older than this server expects (agent_update from the API). */
export function AgentUpdateBanner({ update }: { update?: AgentUpdate | null }) {
  if (!update || update.state !== 'outdated') return null;
  const critical = update.severity === 'critical';
  return (
    <div className={`zq-banner ${critical ? 'zq-banner--critical' : 'zq-banner--warning'}`} role="status">
      <strong>
        {critical
          ? `This cluster's agent (v${update.current}) is out of date: it can't run fixes.`
          : `This cluster's agent (v${update.current}) is older than the current v${update.latest}.`}
      </strong>
      <p>To update it, use the way you installed it. The first two commands are in the Agent and token tab.</p>
      <ul className="zq-banner__list">
        {HOW_TO_UPDATE.map(([way, what]) => <li key={way}><strong>{way}</strong> {what}</li>)}
      </ul>
      {update.missing?.length > 0 && (
        <details>
          <summary>What it can&apos;t do yet ({update.missing.length})</summary>
          <ul className="zq-banner__list">
            {update.missing.map((what) => <li key={what}>{what}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}

interface ResultProps {
  variant: string;
  Icon: LucideIcon;
  title: string;
  message?: string | null;
  onDismiss: () => void;
  dismissLabel: string;
  children?: ReactNode;
}

/** What came back from something the user asked for: an icon, a title, the server's words, and a way to dismiss it. */
function Result({ variant, Icon, title, message, onDismiss, dismissLabel, children }: ResultProps) {
  return (
    <div className={`zq-banner zq-banner--${variant}`} role="status">
      <div className="zq-result-head">
        <Icon size={18} aria-hidden="true" />
        <div>
          <h3>{title}</h3>
          <p>{message}</p>
        </div>
        <button type="button" className="zq-icon-dismiss" onClick={onDismiss} aria-label={dismissLabel} title="Dismiss">
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      {children}
    </div>
  );
}

function DiagnosisResult({ result, onDismiss }: { result: AiScanResult; onDismiss: () => void }) {
  const failed = result.status === 'FAILED';
  return (
    <Result
      variant={failed ? 'critical' : 'ai'}
      Icon={failed ? XCircle : Bot}
      title={failed ? 'The diagnosis failed' : `Diagnosis finished (${result.ai_provider || 'built-in'})`}
      message={result.message}
      onDismiss={onDismiss}
      dismissLabel="Dismiss the diagnosis"
    >
      {result.scan_results && result.scan_results.length > 0 && (
        <ul className="zq-scan-results">
          {result.scan_results.map((found, i) => (
            <li key={i}>
              <div className="zq-between">
                <strong>{found.namespace}/{found.pod_name} ({found.status})</strong>
                <span>
                  {found.action_type ? describeAction(found.action_type) : 'No automatic fix'}
                  {found.queued_action_id ? `, queued (#${found.queued_action_id})` : ''}
                </span>
              </div>
              <p>{found.root_cause}</p>
              {found.kubectl_command && <code>{found.kubectl_command}</code>}
            </li>
          ))}
        </ul>
      )}
    </Result>
  );
}

function fixTitle(
  result: HealingResult, { waiting, manual, queued, ok }: { waiting: boolean; manual: boolean; queued: boolean; ok: boolean },
): string {
  if (waiting) return 'Fix waiting for approval';
  if (manual) return 'Run this fix yourself';
  if (result.verification_state === 'SIMULATED') return 'Fix simulated (demo cluster)';
  if (queued) return 'Fix sent to the agent: the status above updates when it reports back';
  if (ok) return 'Fix applied';
  return `Fix not sent: ${result.error_category || result.policy_reason || 'the server refused it'}`;
}

function FixResult({ result, onDismiss, onNavigateApprovals }: { result: HealingResult; onDismiss: () => void; onNavigateApprovals?: () => void }) {
  const waiting = result.status === 'PENDING_APPROVAL';
  const manual = result.status === 'MANUAL_REQUIRED';
  const queued = result.status === 'QUEUED' || result.status === 'QUEUED_FOR_AGENT';
  const ok = result.status === 'SUCCESS' || queued;
  const failed = result.status === 'FAILED';
  return (
    <Result
      variant={waiting || manual ? 'warning' : queued || result.verification_state === 'SIMULATED' ? 'sent' : ok ? 'healthy' : 'critical'}
      Icon={waiting || manual ? ShieldAlert : ok ? Zap : XCircle}
      title={fixTitle(result, { waiting, manual, queued, ok })}
      message={result.message || result.policy_reason || result.error_message}
      onDismiss={onDismiss}
      dismissLabel="Dismiss the fix's result"
    >
      {waiting && onNavigateApprovals && (
        <button type="button" className="btn btn-secondary zq-btn-sm" onClick={onNavigateApprovals}>Open Approvals</button>
      )}
      {result.blast_radius && <p><strong>Effect on users:</strong> {result.blast_radius}</p>}
      {(failed || manual) && result.suggested_fix && (
        <div>
          <h4 className="zq-step-title">{manual ? 'The command to run' : 'Run this instead'}</h4>
          <CommandBlock label="the command" command={result.suggested_fix} />
        </div>
      )}
      {failed && result.raw_stderr && (
        <details>
          <summary>What Kubernetes answered</summary>
          <pre className="zq-log-pre">{result.raw_stderr}</pre>
        </details>
      )}
    </Result>
  );
}

export interface ClusterDetailBannersProps {
  cluster: Pick<OpenedCluster, 'name' | 'overall_status' | 'agent_update'>;
  healingLoading: boolean;
  aiScanResult: AiScanResult | null;
  setAiScanResult: (result: AiScanResult | null) => void;
  /** Newest first. */
  remediationHistory: Pick<RemediationAction, 'action_type' | 'pod_name' | 'namespace' | 'status' | 'verification_details'>[];
  fetchRemediationStatus: () => void;
  healingResult: HealingResult | null;
  setHealingResult: (result: HealingResult | null) => void;
  onNavigateApprovals?: () => void;
}

export function ClusterDetailBanners({
  cluster,
  healingLoading,
  aiScanResult,
  setAiScanResult,
  remediationHistory,
  fetchRemediationStatus,
  healingResult,
  setHealingResult,
  onNavigateApprovals,
}: ClusterDetailBannersProps) {
  const latest = remediationHistory[0];
  const latestView = describeRemediationStatus(latest?.status);

  return (
    <>
      {cluster.overall_status === 'Offline' && (
        <div className="zq-banner zq-banner--offline">
          <Server size={18} aria-hidden="true" />
          <div>
            <strong>This cluster is offline:</strong> its agent stopped reporting. What is shown is from its last report.
          </div>
        </div>
      )}

      <AgentUpdateBanner update={cluster.agent_update} />

      {healingLoading && (
        <div className="zq-banner zq-banner--info" role="status">
          <RefreshCw size={18} className="spin" aria-hidden="true" />
          <span>Sending the fix to <strong>{cluster.name}</strong>…</span>
        </div>
      )}

      {aiScanResult && <DiagnosisResult result={aiScanResult} onDismiss={() => setAiScanResult(null)} />}

      {latest && (
        <div className="zq-latest-fix">
          <div>
            <strong>Latest fix:</strong> {describeAction(latest.action_type || 'unknown')}, <span className="zq-mono">{latest.namespace}/{latest.pod_name}</span>
            {latestView.final && latest.verification_details && <p className="zq-section-note">{fixDetails(latest.verification_details)}</p>}
          </div>
          <span className={`badge ${fixBadge(latest.status)}`} aria-live="polite">{latestView.label}</span>
          <button
            type="button"
            className="zq-icon-dismiss"
            onClick={() => fetchRemediationStatus()}
            aria-label="Refresh the fix's status"
            title="Refresh the fix's status"
          >
            <RefreshCw size={14} aria-hidden="true" />
          </button>
        </div>
      )}

      {healingResult && <FixResult result={healingResult} onDismiss={() => setHealingResult(null)} onNavigateApprovals={onNavigateApprovals} />}
    </>
  );
}
