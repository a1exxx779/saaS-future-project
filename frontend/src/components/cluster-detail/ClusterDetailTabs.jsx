import React from 'react';
import { Check, Copy, Cpu, HardDrive, Lock, RefreshCw, Shield } from 'lucide-react';
import {
  agentChartVersion,
  helmInstallCommand,
  standaloneAgentCommand,
  tokenSecretCommand,
} from '../../utils/agentInstall';
import useSystemStatus from '../../hooks/useSystemStatus';
import { formatUsage, withoutRequestsNote } from '../../utils/usage';

export function ClusterEventsTab({ events = [] }) {
  return (
    <table className="data-table">
      <thead>
        <tr>
          <th>Timestamp</th>
          <th>Type</th>
          <th>Reason</th>
          <th>Target Resource</th>
          <th>Event Log Message</th>
        </tr>
      </thead>
      <tbody>
        {events.map((ev, idx) => (
          <tr key={idx}>
            <td style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>{ev.timestamp}</td>
            <td><span className="badge badge-warning">{ev.type}</span></td>
            <td style={{ color: 'var(--color-red-500)', fontWeight: 700 }}>{ev.reason}</td>
            <td style={{ fontWeight: 600 }}>{ev.object}</td>
            <td style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>{ev.message}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ClusterNodesTab({ nodes = [] }) {
  return (
    <table className="data-table">
      <thead>
        <tr>
          <th>Node Name</th>
          <th>Status</th>
          <th>Role</th>
          <th>Kubelet Version</th>
          <th>CPU Capacity</th>
          <th>RAM Capacity</th>
        </tr>
      </thead>
      <tbody>
        {nodes.map((node, idx) => (
          <tr key={idx}>
            <td style={{ fontWeight: 600 }}>{node.name}</td>
            <td>
              <span className={`badge ${node.status === 'Ready' ? 'badge-healthy' : 'badge-critical'}`}>
                {node.status}
              </span>
            </td>
            <td>{node.role}</td>
            <td>{node.kubelet_version}</td>
            <td>{node.cpu_capacity} cores</td>
            <td>{node.memory_capacity}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ClusterNamespacesTab({ namespaces = [] }) {
  return (
    <table className="data-table">
      <thead>
        <tr>
          <th>Namespace</th>
          <th>Pod Count</th>
          <th>CPU Request / Usage</th>
          <th>Memory Request / Usage</th>
        </tr>
      </thead>
      <tbody>
        {namespaces.map((ns, idx) => (
          <tr key={idx}>
            <td style={{ fontWeight: 600 }}>{ns.namespace}</td>
            <td>{ns.pod_count} pods</td>
            <td>
              <div className="zq-row">
                <Cpu size={14} color="var(--accent-blue)" />
                <span>{formatUsage(ns.cpu_usage_cores, 'cores')} / {ns.cpu_request_cores} requested{withoutRequestsNote(ns.pods_without_requests)}</span>
              </div>
            </td>
            <td>
              <div className="zq-row">
                <HardDrive size={14} color="var(--accent-purple)" />
                <span>{formatUsage(ns.memory_usage_mb, 'MB')} / {ns.memory_request_mb} MB requested</span>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ClusterSecurityTab({
  cluster,
  tokenInfo,
  rotatingToken,
  handleRotateToken,
  freshToken,
  copiedToken,
  setCopiedToken,
  copiedCmd,
  handleCopyCmd,
  rotateError = null,
}) {
  // The same install commands as onboarding (item 28): the server URL, this cluster's ID and a token typed at a
  // hidden prompt, so installing the agent here is how a kubeconfig cluster switches to it.
  const { version: serverVersion, actionSigningPublicKey } = useSystemStatus();
  const saasUrl = typeof window !== 'undefined' && window.location?.origin ? window.location.origin : '';
  const clusterId = cluster.cluster_id || cluster.id;
  const secretCmd = tokenSecretCommand();
  const helmCmd = helmInstallCommand({
    saasUrl,
    clusterId,
    clusterName: cluster.name,
    version: agentChartVersion(serverVersion),
    actionSigningPublicKey,
  });
  const cliCmd = standaloneAgentCommand({ saasUrl, clusterName: cluster.name, clusterId, actionSigningPublicKey });
  const commands = [
    { key: 'agent_secret_cmd', testId: 'security-agent-secret-command', title: '1. Store the agent token in the cluster (asks for it, hidden)', cmd: secretCmd },
    { key: 'agent_helm_cmd', testId: 'security-agent-helm-command', title: '2. Install the agent with Helm (read-only)', cmd: helmCmd },
    { key: 'agent_cli_cmd', testId: 'security-agent-cli-command', title: 'Or run the agent outside the cluster with your kubeconfig', cmd: cliCmd },
  ];

  return (
    <div className="zq-stack">
      <div style={{
        background: 'rgba(var(--rgb-slate-900), 0.8)',
        border: '1px solid rgba(var(--rgb-cyan-500), 0.3)',
        borderRadius: 'var(--radius-lg)',
        padding: '20px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Shield size={22} color="var(--accent-cyan)" />
            <div>
              <h3 style={{ fontSize: 'var(--text-lg)', margin: 0 }}>Cluster Cryptographic Agent Authentication</h3>
              <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
                Cryptographic SHA-256 token isolation ensures telemetry is only accepted for this specific cluster ID ({cluster.cluster_id}).
              </p>
            </div>
          </div>
          <button
            className="btn btn-secondary"
            onClick={handleRotateToken}
            disabled={rotatingToken}
            style={{ fontSize: 'var(--text-xs)', display: 'flex', alignItems: 'center', gap: '6px' }}
          >
            <RefreshCw size={14} className={rotatingToken ? 'spin' : ''} />
            <span>{rotatingToken ? 'Rotating...' : 'Rotate Token'}</span>
          </button>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '14px', marginTop: '16px' }}>
          <div style={{ background: 'rgba(var(--rgb-black), 0.4)', padding: '12px 16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
            <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Token Prefix:</span>
            <div style={{ fontSize: 'var(--text-base)', fontWeight: 600, color: 'var(--color-cyan-400)', marginTop: '4px', fontFamily: 'var(--font-mono)' }}>
              {tokenInfo ? tokenInfo.token_prefix : (cluster.token_prefix || 'zq_live_••••••••')}
            </div>
          </div>

          <div style={{ background: 'rgba(var(--rgb-black), 0.4)', padding: '12px 16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
            <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Token Status:</span>
            <div style={{ fontSize: 'var(--text-base)', fontWeight: 600, color: 'var(--color-green-400)', marginTop: '4px', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Lock size={14} />
              <span>Active &amp; Cryptographically Isolated</span>
            </div>
          </div>

          <div style={{ background: 'rgba(var(--rgb-black), 0.4)', padding: '12px 16px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
            <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Agent Version:</span>
            <div style={{ fontSize: 'var(--text-base)', fontWeight: 600, color: 'var(--color-purple-400)', marginTop: '4px', fontFamily: 'var(--font-mono)' }}>
              {cluster.agent_version ? `v${String(cluster.agent_version).replace(/^v/, '')}` : 'Unknown'}
            </div>
            <div className="zq-agent-version-state">
              {cluster.agent_update?.state === 'outdated'
                ? `Update available: v${cluster.agent_update.latest}`
                : cluster.agent_update?.state === 'current'
                  ? 'Up to date'
                  : 'Not reported yet'}
            </div>
          </div>
        </div>

        {freshToken && (
          <div style={{
            marginTop: '16px',
            padding: '14px',
            borderRadius: 'var(--radius-sm)',
            background: 'rgba(var(--rgb-green-500), 0.1)',
            border: '1px solid rgba(var(--rgb-green-500), 0.4)'
          }}>
            <div style={{ fontSize: 'var(--text-xs)', fontWeight: 700, color: 'var(--color-green-400)', marginBottom: '6px' }}>
              Newly Issued Plaintext Token (Copy now — not stored in plaintext):
            </div>
            <div style={{
              background: 'rgba(var(--rgb-black), 0.6)',
              padding: '8px 12px',
              borderRadius: 'var(--radius-sm)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              fontFamily: 'var(--font-mono)',
              fontSize: 'var(--text-sm)',
              color: 'var(--color-yellow-300)'
            }}>
              <span>{freshToken}</span>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
                    navigator.clipboard.writeText(freshToken).catch(() => {});
                  } else {
                    handleCopyCmd(freshToken, 'fresh_token_fallback');
                  }
                  setCopiedToken(true);
                  setTimeout(() => setCopiedToken(false), 2000);
                }}
                style={{ padding: '3px 8px', fontSize: 'var(--text-2xs)', display: 'flex', alignItems: 'center', gap: '4px' }}
              >
                {copiedToken ? <Check size={12} color="var(--color-green-400)" /> : <Copy size={12} />}
                <span>{copiedToken ? 'Copied' : 'Copy Token'}</span>
              </button>
            </div>
          </div>
        )}

        {rotateError && (
          <p className="zq-field-error" role="alert" data-testid="rotate-token-error">{rotateError}</p>
        )}

        <div className="zq-stack" data-testid="security-agent-install">
          <div className="zq-step-title">Install the agent for this cluster</div>
          <p className="zq-text-muted">
            The commands ask for this cluster&apos;s agent token. It is shown only once: an admin rotates it above
            (the previous token stops working) and copies the new one. Once the agent reports, a cluster connected
            with a kubeconfig switches to it and its stored kubeconfig is deleted.
          </p>
          {commands.map(({ key, testId, title, cmd }) => (
            <div key={key}>
              <div className="zq-step-title">{title}</div>
              <div className="zq-code-row">
                <pre data-testid={testId}>{cmd}</pre>
                <button type="button" className="btn btn-secondary zq-btn-copy" onClick={() => handleCopyCmd(cmd, key)}>
                  {copiedCmd === key ? <Check size={12} color="var(--color-green-400)" /> : <Copy size={12} />}
                  <span>{copiedCmd === key ? 'Copied' : 'Copy'}</span>
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
