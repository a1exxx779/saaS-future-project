import React, { useState, useEffect } from 'react';
import type { FormEvent } from 'react';
import { FlaskConical, RefreshCw, Server, Shield, Terminal } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import CommandBlock from './CommandBlock';
import FirstReportChecks from './FirstReportChecks';
import Modal from './Modal';
import StateBadge from './StateBadge';
import { apiFetch } from '../api/client';
import { DEMO_CLUSTER } from '../hooks/useClusters';
import type { AddClusterResult } from '../hooks/useClusters';
import { useFirstReport } from '../hooks/useFirstReport';
import { useNow } from '../hooks/useNow';
import useSystemStatus from '../hooks/useSystemStatus';
import {
  AGENT_PROXY_SECRET,
  agentChartVersion,
  helmInstallCommand,
  parseNamespaces,
  proxyHasLogin,
  proxyProblem,
  proxySecretCommand,
  standaloneAgentCommand,
  tokenSecretCommand,
} from '../utils/agentInstall';
import type { AgentProfile } from '../utils/agentInstall';
import { messageOf } from '../utils/incidents';
import type { ClusterOverview } from '../types/api';
import '../styles/dialogs.css';

/** 'direct': with a kubeconfig. */
type ConnectMode = 'agent' | 'direct' | 'demo';

interface DiscoveredContext {
  context_name: string;
  provider?: string;
}

/** POST /api/v1/clusters/validate */
interface ValidationResult {
  ok: boolean;
  code?: string;
  message?: string;
  error?: string;
  suggestion?: string;
}

/** How long without a first report until the dialog says what to check: time to paste the commands, and to start. */
const CHECK_AFTER_MS = 3 * 60_000;

const AGENT_PROFILES: [AgentProfile, label: string, description: string][] = [
  ['readonly', 'Read-only (recommended)', 'Monitors and diagnoses every namespace. Changes nothing; fixes are shown as commands to run yourself.'],
  ['remediation-namespaced', 'Fix issues in chosen namespaces', 'Reads every namespace; may restart, roll back or resize workloads only in the namespaces you list.'],
  ['remediation', 'Fix issues in any namespace', 'May restart, roll back or resize workloads and delete failing pods cluster-wide.'],
];

export interface AddClusterModalProps {
  onClose: () => void;
  onSubmit: (data: Record<string, unknown>) => Promise<AddClusterResult>;
  onOpenDocs?: () => void;
}

export default function AddClusterModal({ onClose, onSubmit, onOpenDocs }: AddClusterModalProps) {
  // The agent is the way to connect a real cluster; 'direct' (a kubeconfig) only where the server allows it.
  const [activeTab, setActiveTab] = useState<ConnectMode>('agent');
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('Azure AKS');
  const [kubeconfigContent, setKubeconfigContent] = useState('');
  const [discoveredClusters, setDiscoveredClusters] = useState<DiscoveredContext[]>([]);
  
  // Validation states
  const [isValidating, setIsValidating] = useState(false);
  const [validationResult, setValidationResult] = useState<ValidationResult | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [registeredAgentCluster, setRegisteredAgentCluster] = useState<ClusterOverview | null>(null);
  const connected = useFirstReport(registeredAgentCluster?.cluster_id || registeredAgentCluster?.id);
  // What the in-cluster agent may change: read-only unless the user chooses otherwise.
  const [agentProfile, setAgentProfile] = useState<AgentProfile>('readonly');
  const [fixNamespacesText, setFixNamespacesText] = useState('');
  // The chart is pinned to the server's own release, so agent and server match.
  const { version: serverVersion, actionSigningPublicKey } = useSystemStatus();
  // Whether this server accepts kubeconfig clusters (off on the hosted service): unknown counts as no.
  const [kubeconfigClusters, setKubeconfigClusters] = useState(false);

  useEffect(() => {
    let cancelled = false;
    apiFetch('/api/v1/clusters/connection-options')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled) setKubeconfigClusters(data?.kubeconfig_clusters === true);
      })
      .catch(() => {
        if (!cancelled) setKubeconfigClusters(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (kubeconfigClusters) fetchDiscoveredContexts();
    // The kubeconfig tab disappears if the server turns kubeconfig clusters off.
    if (!kubeconfigClusters) setActiveTab((tab) => (tab === 'direct' ? 'agent' : tab));
  }, [kubeconfigClusters]);

  const fetchDiscoveredContexts = async () => {
    try {
      const res = await apiFetch('/api/v1/clusters/discover');
      if (res.ok) {
        const data = await res.json();
        setDiscoveredClusters(data.discovered_clusters || []);
      }
    } catch (e) {
      console.warn('Local cluster discovery offline', e);
    }
  };

  const selectDiscoveredContext = (ctx: DiscoveredContext) => {
    soundFx.playClick();
    setName(ctx.context_name);
    setProvider(ctx.provider || 'Bare-Metal / On-Prem');
    setActiveTab('direct');
    setValidationResult(null);
  };

  const handleTestConnection = async () => {
    if (!kubeconfigContent.trim()) {
      setValidationResult({
        ok: false,
        code: 'EMPTY_KUBECONFIG',
        error: 'Paste the kubeconfig before testing it.',
        suggestion: 'It needs a cluster and a context.'
      });
      return;
    }

    setIsValidating(true);
    setValidationResult(null);
    setSubmitError(null);
    soundFx.playClick();

    try {
      const res = await apiFetch('/api/v1/clusters/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name || 'Probe Test',
          provider,
          kubeconfig_content: kubeconfigContent,
          is_mock: false
        })
      });
      const data: ValidationResult = await res.json();
      setValidationResult(data);
      if (data.ok) {
        soundFx.playSuccess();
      } else {
        soundFx.playCriticalAlert();
      }
    } catch {
      setValidationResult({
        ok: false,
        code: 'NETWORK_ERROR',
        error: 'The server can’t be reached.',
        suggestion: 'Try again in a moment.'
      });
      soundFx.playCriticalAlert();
    } finally {
      setIsValidating(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const isMockMode = activeTab === 'demo';
    const isAgentMode = activeTab === 'agent';
    const finalName = name.trim() || (isMockMode ? DEMO_CLUSTER.name : '');
    
    if (!finalName) {
      setSubmitError('Give the cluster a name.');
      return;
    }

    setSubmitError(null);
    setIsSubmitting(true);

    const payload = isMockMode ? { ...DEMO_CLUSTER, name: finalName } : {
      name: finalName,
      provider,
      kubeconfig_content: isAgentMode ? 'agent-push' : kubeconfigContent,
      is_mock: false,
      connection_mode: isAgentMode ? 'agent-push' : 'direct',
    };

    try {
      const res = await onSubmit(payload);
      if (res && res.success === false) {
        setSubmitError(res.error || 'The cluster wasn’t connected.');
        soundFx.playCriticalAlert();
      } else {
        soundFx.playSuccess();
        if (isAgentMode && res?.cluster?.agent_token) {
          setRegisteredAgentCluster(res.cluster);
        } else {
          onClose();
        }
      }
    } catch (err) {
      setSubmitError(messageOf(err) || 'The cluster wasn’t connected.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const baseOrigin = typeof window !== 'undefined' && window.location?.origin ? window.location.origin : 'http://127.0.0.1:8000';
  const modes: { id: ConnectMode; label: string; icon: LucideIcon }[] = [
    ...(kubeconfigClusters ? [{ id: 'direct' as const, label: 'Kubeconfig', icon: Shield }] : []),
    { id: 'agent', label: 'Agent', icon: Terminal },
    { id: 'demo', label: 'Demo cluster', icon: FlaskConical },
  ];
  return (
    <Modal
      onClose={onClose}
      closeOnBackdrop={!registeredAgentCluster} // a click beside it would lose the token, which is shown only once
      maxWidth="680px"
      ariaLabelledBy="add-cluster-modal-title"
      headerContent={(
        <h2 id="add-cluster-modal-title">{registeredAgentCluster ? 'Install the agent' : 'Connect a cluster'}</h2>
      )}
    >
      {registeredAgentCluster ? (
        <InstallAgent
          cluster={registeredAgentCluster}
          clusterName={registeredAgentCluster.name || name || 'Cluster'}
          saasUrl={baseOrigin}
          serverVersion={serverVersion}
          actionSigningPublicKey={actionSigningPublicKey}
          profile={agentProfile}
          setProfile={setAgentProfile}
          namespacesText={fixNamespacesText}
          setNamespacesText={setFixNamespacesText}
          connected={connected}
          onDone={onClose}
        />
      ) : (
        <>

        {/* How to connect */}
        <div className="zq-modes" role="group" aria-label="How to connect">
          {modes.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              className="zq-mode"
              aria-pressed={activeTab === id}
              onClick={() => {
                setActiveTab(id);
                setValidationResult(null);
                setSubmitError(null);
                if (id === 'demo' && !name.trim()) setName(DEMO_CLUSTER.name);
              }}
            >
              <Icon size={16} aria-hidden="true" />
              <span>{label}</span>
            </button>
          ))}
        </div>

        {/* Contexts found on this machine */}
        {activeTab === 'direct' && discoveredClusters.length > 0 && (
          <div className="zq-dialog-box">
            <div className="zq-between">
              <h3>Found on this computer ({discoveredClusters.length})</h3>
              <button type="button" className="zq-icon-dismiss" onClick={fetchDiscoveredContexts} aria-label="Look again" title="Look again">
                <RefreshCw size={14} aria-hidden="true" />
              </button>
            </div>
            <div className="zq-row-actions">
              {discoveredClusters.map((ctx) => (
                <button
                  key={ctx.context_name}
                  type="button"
                  className="btn btn-secondary zq-btn-sm zq-pick"
                  aria-pressed={name === ctx.context_name}
                  onClick={() => selectDiscoveredContext(ctx)}
                >
                  <Server size={12} aria-hidden="true" />
                  <span>{ctx.context_name}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="addcluster-cluster-display-name" className="form-label">Cluster name</label>
            <input id="addcluster-cluster-display-name" 
              type="text" 
              className="form-input" 
              placeholder="e.g. Production EKS US-East" 
              value={name} 
              onChange={(e) => setName(e.target.value)} 
              required 
            />
          </div>

          <div className="form-group">
            <label htmlFor="addcluster-cloud-provider-distribution" className="form-label">Where it runs</label>
            <select id="addcluster-cloud-provider-distribution" 
              className="form-input" 
              value={provider} 
              onChange={(e) => setProvider(e.target.value)}
            >
              <option value="Azure AKS">Azure AKS</option>
              <option value="AWS EKS">AWS EKS</option>
              <option value="Google GKE">Google GKE</option>
              <option value="Azure Red Hat OpenShift (ARO)">Red Hat OpenShift (ARO / OCP)</option>
              <option value="Bare-Metal / On-Prem">Bare-Metal / On-Premises</option>
              <option value="Docker Desktop / Kind">Docker Desktop / Kind / Minikube</option>
            </select>
            {activeTab === 'agent' && (
              <p className="form-hint">
                Used for cost estimates. When the agent can tell from the nodes where the cluster runs, that replaces your choice.
              </p>
            )}
          </div>

          {activeTab === 'direct' && (
            <div className="form-group">
              <div className="zq-between">
                <label className="form-label" htmlFor="addcluster-kubeconfig">Kubeconfig of a read-only service account</label>
                <button type="button" className="btn btn-secondary zq-btn-sm" onClick={handleTestConnection} disabled={isValidating || !kubeconfigContent.trim()}>
                  {isValidating ? <RefreshCw size={12} className="spin" aria-hidden="true" /> : <Shield size={12} aria-hidden="true" />}
                  <span>{isValidating ? 'Testing…' : 'Test the connection'}</span>
                </button>
              </div>

              <textarea
                id="addcluster-kubeconfig"
                className="form-textarea"
                rows={4} 
                placeholder="Paste the Kubeconfig YAML here"
                value={kubeconfigContent} 
                onChange={(e) => {
                  setKubeconfigContent(e.target.value);
                  setValidationResult(null);
                  setSubmitError(null);
                }}
                required={activeTab === 'direct'}
              />

              {validationResult && (
                <div className="zq-dialog-box" role="status">
                  {validationResult.ok
                    ? <p className="zq-form-ok"><strong>It works.</strong> {validationResult.message}</p>
                    : (
                      <>
                        <p className="zq-form-error"><strong>The connection failed.</strong> {validationResult.error}</p>
                        {validationResult.suggestion && <p>{validationResult.suggestion}</p>}
                        {validationResult.code && <p className="zq-section-note">Code: {validationResult.code}</p>}
                      </>
                    )}
                </div>
              )}
            </div>
          )}

          {activeTab === 'agent' && (
            <div className="zq-dialog-box">
              <h3>How the agent works</h3>
              <p>
                It runs in your cluster and calls ZELQORA. No port has to be opened, so it also works in private networks and behind firewalls.
              </p>
              <p>
                When you register the cluster, you get its token and the commands that install the agent. The cluster shows its nodes and pods
                once the agent sends its first report.
              </p>
            </div>
          )}

          {activeTab === 'demo' && (
            <p className="zq-demo-note">
              Adds a made-up, healthy cluster, to see how the pages look with data in them. It needs no real cluster.
            </p>
          )}

          {submitError && <p className="zq-form-error" role="alert">{submitError}</p>}

          <div className="zq-dialog-foot">
            {onOpenDocs && (
              <button type="button" className="btn btn-secondary" onClick={() => { onClose(); onOpenDocs(); }}>Setup guide</button>
            )}
            <button type="button" className="btn btn-secondary zq-foot-end" onClick={onClose} disabled={isSubmitting}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={isSubmitting || isValidating}>
              {isSubmitting ? 'Connecting…' : { demo: 'Add the demo cluster', agent: 'Register and get the token', direct: 'Connect' }[activeTab]}
            </button>
          </div>
        </form>
        </>
      )}
    </Modal>
  );
}

interface InstallAgentProps {
  /** With its token, which only this answer has. */
  cluster: ClusterOverview;
  clusterName: string;
  saasUrl: string;
  serverVersion: string | null;
  actionSigningPublicKey: string | null;
  profile: AgentProfile;
  setProfile: (profile: AgentProfile) => void;
  namespacesText: string;
  setNamespacesText: (text: string) => void;
  connected: boolean;
  onDone: () => void;
}

/** After registering: the token, shown once, the commands that install the agent, and whether it reported yet. */
function InstallAgent({
  cluster, clusterName, saasUrl, serverVersion, actionSigningPublicKey, profile, setProfile, namespacesText, setNamespacesText, connected, onDone,
}: InstallAgentProps) {
  const clusterId = cluster.cluster_id || cluster.id;
  const { namespaces, invalid } = parseNamespaces(namespacesText);
  const namespacesNeeded = profile === 'remediation-namespaced' && (namespaces.length === 0 || invalid.length > 0);
  const [proxyText, setProxyText] = useState('');
  const [openedAt] = useState(Date.now);
  const late = useNow(5000) - openedAt >= CHECK_AFTER_MS;
  // Opens by itself when the report is late, unless the reader opened or closed it before.
  const [checksOpen, setChecksOpen] = useState<boolean | null>(null);
  const proxyUrl = proxyText.trim();
  const badProxy = proxyProblem(proxyUrl);
  // Never into the Helm command: the address is then asked for in the terminal, like the token.
  const proxyLogin = !badProxy && proxyHasLogin(proxyUrl);
  // The token is typed at a hidden prompt, never put in a command line (shell history, process list).
  const helmCommand = helmInstallCommand({
    saasUrl, clusterId, clusterName, profile, namespaces, version: agentChartVersion(serverVersion), actionSigningPublicKey,
    ...(proxyLogin ? { proxySecret: AGENT_PROXY_SECRET } : { proxyUrl }),
  });

  return (
    <div className="zq-stack-lg">
      <div className="zq-dialog-secret">
        <strong>The agent token of {clusterName}. Copy it now: it won’t be shown again.</strong>
        <CommandBlock label="the token" command={cluster.agent_token || ''} testId="issued-agent-token" />
      </div>

      <section className="zq-stack">
        <h3>Option A: Helm, in the cluster</h3>
        <fieldset className="zq-choice-list">
          <legend className="zq-step-title">What may the agent change?</legend>
          {AGENT_PROFILES.map(([value, label, desc]) => (
            <label key={value} className="zq-choice">
              <input type="radio" name="agent-profile" value={value} checked={profile === value} onChange={() => setProfile(value)} />
              <span>
                {label}
                <span className="zq-choice-desc">{desc}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {profile === 'remediation-namespaced' && (
          <div>
            <label className="form-label" htmlFor="agent-fix-namespaces">Namespaces the agent may fix in</label>
            <input
              id="agent-fix-namespaces"
              className="form-input"
              placeholder="payments, web"
              value={namespacesText}
              onChange={(e) => setNamespacesText(e.target.value)}
            />
            {invalid.length > 0 ? (
              <div className="zq-field-error" role="alert">
                Not a valid namespace name: {invalid.join(', ')}
              </div>
            ) : (
              <div className="zq-field-hint">Comma separated. The namespaces must already exist.</div>
            )}
          </div>
        )}
        <div>
          <label className="form-label" htmlFor="agent-proxy">Proxy address (only if this cluster needs one to reach the internet)</label>
          <input
            id="agent-proxy" className="form-input" placeholder="http://proxy.example.com:3128" maxLength={300} autoComplete="off" spellCheck={false}
            value={proxyText} onChange={(e) => setProxyText(e.target.value)} aria-invalid={badProxy ? true : undefined} aria-describedby="agent-proxy-hint"
          />
          {badProxy
            ? <div className="zq-field-error" role="alert" id="agent-proxy-hint">{badProxy}</div>
            : (
              <div className="zq-field-hint" id="agent-proxy-hint">
                {proxyLogin
                  ? 'Step 2 stores this address in the cluster and asks for it there, so the password isn’t part of any command. It isn’t sent to ZELQORA either.'
                  : 'Most clusters need none: leave it empty then. With a password, write http://user:password@proxy.example.com:3128.'}
              </div>
            )}
        </div>
        <div>
          <h4 className="zq-step-title">1. Store the token in the cluster (it asks for it, and doesn’t show it)</h4>
          <CommandBlock label="the command that stores the token" command={tokenSecretCommand()} testId="agent-secret-command" />
        </div>
        {proxyLogin && (
          <div>
            <h4 className="zq-step-title">2. Store the proxy’s address in the cluster (it asks for it, and doesn’t show it)</h4>
            <CommandBlock label="the command that stores the proxy’s address" command={proxySecretCommand()} testId="agent-proxy-command" />
          </div>
        )}
        <div>
          <h4 className="zq-step-title">{proxyLogin ? 3 : 2}. Install the agent</h4>
          {namespacesNeeded ? (
            <p className="zq-section-note" data-testid="agent-helm-needs-namespaces">
              List the namespaces the agent may fix in to get the install command.
            </p>
          ) : badProxy ? (
            <p className="zq-section-note" data-testid="agent-helm-needs-proxy">Correct the proxy address to get the install command.</p>
          ) : <CommandBlock label="the Helm command" command={helmCommand} testId="agent-helm-command" />}
        </div>
      </section>

      <section className="zq-stack">
        <h3>Option B: a Python script, on your computer, a VM or a bastion host</h3>
        <CommandBlock
          label="the script's commands"
          command={standaloneAgentCommand({ saasUrl, clusterName, clusterId, actionSigningPublicKey })}
          testId="agent-cli-command"
        />
      </section>

      {connected ? (
        <section className="zq-stack">
          <h3>What to expect now</h3>
          <ul className="zq-checks">
            <li><strong>Reports:</strong> one about every 30 seconds with Helm, every 15 as a script. Without one for 90 seconds, the cluster shows as offline.</li>
            <li><strong>Problems:</strong> a crash shows with the next report. A pod that can’t start counts after 2 minutes, a new one that isn’t ready after 5.</li>
          </ul>
        </section>
      ) : (
        <section className="zq-stack">
          <h3>The first report</h3>
          <p className="zq-section-note">
            The agent sends it as soon as it starts, normally within a minute of the last command. With Helm it can take longer the first time, while the
            cluster downloads the agent. You can close this window meanwhile: the cluster’s own window has the commands and these checks too.
          </p>
          <details className="zq-late" open={checksOpen ?? late}>
            <summary onClick={(e) => { e.preventDefault(); setChecksOpen(!(checksOpen ?? late)); }}>Nothing arrives? What to check</summary>
            <FirstReportChecks />
          </details>
        </section>
      )}

      <div className="zq-dialog-foot">
        <span role="status">
          {connected
            ? <StateBadge health="healthy">Connected: the first report arrived.</StateBadge>
            : <StateBadge health="offline">{late ? 'Still no report. What to check is above.' : 'Waiting for the agent’s first report…'}</StateBadge>}
        </span>
        <button type="button" className="btn btn-primary zq-foot-end" onClick={onDone}>Done</button>
      </div>
    </div>
  );
}
