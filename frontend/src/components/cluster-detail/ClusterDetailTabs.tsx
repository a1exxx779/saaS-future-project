import React from 'react';
import type { ReactNode } from 'react';
import { Clock, RefreshCw } from 'lucide-react';
import CommandBlock from '../CommandBlock';
import FirstReportChecks from '../FirstReportChecks';
import Placeholder from '../Placeholder';
import StateBadge from '../StateBadge';
import {
  agentChartVersion,
  helmInstallCommand,
  standaloneAgentCommand,
  tokenSecretCommand,
} from '../../utils/agentInstall';
import useSystemStatus from '../../hooks/useSystemStatus';
import { describeEvent, formatTime } from '../../utils/incidents';
import { formatUsage, withoutRequestsNote } from '../../utils/usage';
import type { AgentUpdate, ClusterEvent, ClusterTokenInfo, NamespaceUsage, NodeStatus, OpenedCluster } from '../../types/api';

interface DetailTableProps<Row> {
  name: string;
  rows: Row[];
  columns: [title: string, cell: (row: Row) => ReactNode][];
  /** Shown instead of a table without rows. */
  empty: string;
}

/** `rows` as a table; each row is a block with its column names on a narrow screen. */
function DetailTable<Row>({ name, rows, columns, empty }: DetailTableProps<Row>) {
  if (rows.length === 0) return <p className="zq-empty-cell">{empty}</p>;
  return (
    <table className="data-table zq-stack-table zq-dialog-table" aria-label={name}>
      <thead>
        <tr>{columns.map(([title]) => <th key={title}>{title}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((row, idx) => (
          <tr key={idx}>
            {columns.map(([title, cell], i) => (
              <td key={title} data-label={title}>{i === 0 ? <strong>{cell(row)}</strong> : <span>{cell(row)}</span>}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * What happened to this cluster's incidents, the newest first. `events`: null until they are loaded. The server also
 * sends today's problems there, with no id and the time of asking: those are on the Pods tab.
 */
export function ClusterEventsTab({ events = null, failed = false }: { events?: ClusterEvent[] | null; failed?: boolean }) {
  if (failed) return <p className="zq-form-error" role="alert">Couldn&apos;t load this cluster&apos;s history.</p>;
  if (!events) return <Placeholder text="Loading this cluster's history…" />;
  const recorded = events.filter((event) => event.id != null);
  if (recorded.length === 0) return <p className="zq-empty-cell">No incident was recorded for this cluster.</p>;
  return (
    <ol className="zq-inc-timeline" aria-label="History of this cluster">
      {recorded.map((event) => {
        const { label, tone, details } = describeEvent({ event_type: event.reason, details: event.message === event.reason ? '' : event.message });
        const pod = String(event.object || '').replace(/^pod\//, '');
        return (
          <li key={event.id} className={`is-${tone}`}>
            <div className="zq-inc-event">
              <strong>{label}</strong>
              {event.namespace && <span>{event.namespace}/{pod}</span>}
              <time dateTime={event.timestamp}>{formatTime(event.timestamp)}</time>
            </div>
            {details && <p>{details}</p>}
          </li>
        );
      })}
    </ol>
  );
}

export interface NoReportYetProps {
  cluster: OpenedCluster;
  onShowInstall: () => void;
  /** Null for somebody who may not replace the token. */
  onReplaceToken: (() => void) | null;
  replacing: boolean;
}

/** In place of the pods, nodes and namespaces of a cluster that never reported: nothing is known, which isn't "none". */
export function NoReportYet({ cluster, onShowInstall, onReplaceToken, replacing }: NoReportYetProps) {
  const agent = cluster.connection_mode !== 'direct'; // otherwise ZELQORA reads the cluster itself
  return (
    <div className="zq-stack-lg">
      <div className="zq-healthy-empty is-unknown">
        <Clock size={32} aria-hidden="true" />
        <strong>No report yet</strong>
        {agent ? (
          <>
            <p>Whether anything is failing isn’t known until this cluster’s agent sends its first report. It does as soon as it starts, normally within a minute.</p>
            <div className="zq-row-actions zq-no-report-actions">
              <button type="button" className="btn btn-primary" onClick={onShowInstall}>Show the install commands</button>
              {onReplaceToken && <button type="button" className="btn btn-secondary" onClick={onReplaceToken} disabled={replacing}>Replace the token</button>}
            </div>
            <p className="zq-section-note">
              The commands ask for the agent token, which was shown once. {onReplaceToken ? 'If nobody kept it, replace it.' : 'If nobody kept it, an admin can replace it.'}
            </p>
          </>
        ) : <p>Whether anything is failing isn’t known until ZELQORA has read this cluster for the first time.</p>}
      </div>
      {agent && (
        <section className="zq-stack" aria-labelledby="first-report-checks">
          <h3 id="first-report-checks">Installed, but nothing arrives? What to check</h3>
          <FirstReportChecks />
        </section>
      )}
    </div>
  );
}

/** `stale`: the cluster stopped reporting, so a node that was ready may not be now. */
export function ClusterNodesTab({ nodes = [], stale = false }: { nodes?: NodeStatus[]; stale?: boolean }) {
  return (
    <DetailTable
      name="Nodes"
      rows={nodes}
      empty="The last report has no list of nodes."
      columns={[
        ['Node', (node) => node.name],
        [stale ? 'State in the last report' : 'State', (node) => (
          <StateBadge health={node.status !== 'Ready' ? 'critical' : stale ? 'offline' : 'healthy'}>{node.status === 'NotReady' ? 'Not ready' : node.status}</StateBadge>
        )],
        ['Role', (node) => node.role],
        ['Kubernetes', (node) => node.kubelet_version],
        ['CPU', (node) => `${node.cpu_capacity} cores`],
        ['Memory', (node) => node.memory_capacity],
      ]}
    />
  );
}

export function ClusterNamespacesTab({ namespaces = [] }: { namespaces?: NamespaceUsage[] }) {
  return (
    <DetailTable
      name="Namespaces"
      rows={namespaces}
      empty="The last report has no list of namespaces."
      columns={[
        ['Namespace', (ns) => ns.namespace],
        ['Pods', (ns) => ns.pod_count],
        ['CPU used', (ns) => `${formatUsage(ns.cpu_usage_cores, 'cores')} / ${ns.cpu_request_cores} requested${withoutRequestsNote(ns.pods_without_requests)}`],
        ['Memory used', (ns) => `${formatUsage(ns.memory_usage_mb, 'MB')} / ${ns.memory_request_mb} MB requested`],
      ]}
    />
  );
}

function versionState(update?: AgentUpdate | null): string {
  if (update?.state === 'outdated') return `Update available: v${update.latest}`;
  return update?.state === 'current' ? 'Up to date' : 'Not reported yet';
}

export interface ClusterSecurityTabProps {
  cluster: OpenedCluster;
  tokenInfo: ClusterTokenInfo | null;
  rotatingToken: boolean;
  /** Null for somebody who may not replace the token. */
  handleRotateToken: (() => void) | null;
  freshToken: string | null;
  rotateError?: string | null;
}

export function ClusterSecurityTab({ cluster, tokenInfo, rotatingToken, handleRotateToken, freshToken, rotateError = null }: ClusterSecurityTabProps) {
  // The same install commands as onboarding (item 28): the server URL, this cluster's ID and a token typed at a
  // hidden prompt, so installing the agent here is how a kubeconfig cluster switches to it.
  const { version: serverVersion, actionSigningPublicKey } = useSystemStatus();
  const saasUrl = typeof window !== 'undefined' && window.location?.origin ? window.location.origin : '';
  const clusterId = cluster.cluster_id || cluster.id;
  const commands = [
    { testId: 'security-agent-secret-command', title: '1. Store the agent token in the cluster (it asks for it, and doesn’t show it)', cmd: tokenSecretCommand() },
    {
      testId: 'security-agent-helm-command',
      title: '2. Install the agent with Helm (read-only)',
      cmd: helmInstallCommand({ saasUrl, clusterId, clusterName: cluster.name, version: agentChartVersion(serverVersion), actionSigningPublicKey }),
    },
    {
      testId: 'security-agent-cli-command',
      title: 'Or run the agent outside the cluster with your kubeconfig',
      cmd: standaloneAgentCommand({ saasUrl, clusterName: cluster.name, clusterId, actionSigningPublicKey }),
    },
  ];

  return (
    <div className="zq-stack-lg">
      <section aria-labelledby="cluster-agent-title">
        <div className="zq-between zq-dialog-head">
          <div>
            <h3 id="cluster-agent-title">The agent and its token</h3>
            <p className="zq-section-note">ZELQORA accepts reports for this cluster only with its own token. It keeps a hash of it, not the token.{!handleRotateToken && ' Only an admin can replace it.'}</p>
          </div>
          {handleRotateToken && (
            <button type="button" className="btn btn-secondary" onClick={handleRotateToken} disabled={rotatingToken}>
              <RefreshCw size={14} className={rotatingToken ? 'spin' : ''} aria-hidden="true" />
              <span>{rotatingToken ? 'Replacing…' : 'Replace the token'}</span>
            </button>
          )}
        </div>
        <dl className="zq-facts">
          <div>
            <dt>Token starts with</dt>
            <dd><code>{tokenInfo?.token_prefix || cluster.token_prefix || 'Not known'}</code></dd>
          </div>
          {tokenInfo?.created_at && (
            <div>
              <dt>Token made</dt>
              <dd>{formatTime(tokenInfo.created_at)}</dd>
            </div>
          )}
          {tokenInfo && 'last_used_at' in tokenInfo && (
            <div>
              <dt>Token last used</dt>
              <dd>{tokenInfo.last_used_at ? formatTime(tokenInfo.last_used_at) : 'Never'}</dd>
            </div>
          )}
          <div>
            <dt>Agent version</dt>
            <dd>
              <div>{cluster.agent_version ? `v${String(cluster.agent_version).replace(/^v/, '')}` : 'Unknown'}</div>
              <div className="zq-section-note">{versionState(cluster.agent_update)}</div>
            </dd>
          </div>
        </dl>

        {freshToken && (
          <div className="zq-dialog-secret" role="status">
            <strong>The new token. Copy it now: it won’t be shown again.</strong>
            <CommandBlock label="the token" command={freshToken} />
          </div>
        )}
        {rotateError && <p className="zq-form-error" role="alert" data-testid="rotate-token-error">{rotateError}</p>}
      </section>

      <section className="zq-stack" aria-labelledby="cluster-agent-install" data-testid="security-agent-install">
        <div className="zq-dialog-head">
          <h3 id="cluster-agent-install">Install the agent for this cluster</h3>
          <p className="zq-section-note">
            The commands ask for this cluster&apos;s agent token. It is shown only once: an admin replaces it above
            (the previous token stops working) and copies the new one. Once the agent reports, a cluster connected
            with a kubeconfig switches to it and its stored kubeconfig is deleted.
          </p>
          <p className="zq-section-note">
            Does this cluster reach the internet only through a proxy? Then add{' '}
            <code>--set-string proxyUrl=http://proxy.example.com:3128</code> with the proxy&apos;s address to the Helm command, each time you run it.
          </p>
        </div>
        {commands.map(({ testId, title, cmd }) => (
          <div key={testId}>
            <h4 className="zq-step-title">{title}</h4>
            <CommandBlock label="the command" command={cmd} testId={testId} />
          </div>
        ))}
      </section>
    </div>
  );
}
