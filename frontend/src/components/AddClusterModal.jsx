import React, { useState, useEffect } from 'react';
import { Server, Sparkles, CheckCircle, AlertCircle, RefreshCw, Terminal, Shield, Copy, Check } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';
import { apiFetch } from '../api/client';
import useSystemStatus from '../hooks/useSystemStatus';
import {
  agentChartVersion,
  agentDownloadCommand,
  agentRunCommand,
  helmInstallCommand,
  parseNamespaces,
  standaloneAgentCommand,
  tokenSecretCommand,
} from '../utils/agentInstall';

export default function AddClusterModal({ onClose, onSubmit, onOpenDocs }) {
  // The agent is the way to connect a real cluster; 'direct' (a kubeconfig) only where the server allows it.
  const [activeTab, setActiveTab] = useState('agent'); // 'agent' | 'direct' | 'demo'
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('Azure AKS');
  const [kubeconfigContent, setKubeconfigContent] = useState('');
  const [discoveredClusters, setDiscoveredClusters] = useState([]);
  
  // Validation states
  const [isValidating, setIsValidating] = useState(false);
  const [validationResult, setValidationResult] = useState(null); // { ok, code, message, error, suggestion, server_version }
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [copiedKey, setCopiedKey] = useState(null);
  const [registeredAgentCluster, setRegisteredAgentCluster] = useState(null);
  const [heartbeatState, setHeartbeatState] = useState(null);
  // What the in-cluster agent may change: read-only unless the user chooses otherwise.
  const [agentProfile, setAgentProfile] = useState('readonly');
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

  useEffect(() => {
    const cid = registeredAgentCluster?.cluster_id || registeredAgentCluster?.id;
    if (!cid) return undefined;
    let cancelled = false;

    const pollHeartbeat = async () => {
      try {
        const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(cid)}/heartbeat-status`);
        if (res.ok) {
          const data = await res.json();
          if (!cancelled) setHeartbeatState(data);
        }
      } catch {
        // Ignore transient polling errors while user starts agent
      }
    };

    pollHeartbeat();
    const timer = setInterval(pollHeartbeat, 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [registeredAgentCluster]);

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

  const selectDiscoveredContext = (ctx) => {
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
        error: 'Please paste your Kubeconfig YAML before testing.',
        suggestion: 'Ensure your Kubeconfig contains valid cluster and context definitions.'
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
      const data = await res.json();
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
        error: 'Failed to reach validation API.',
        suggestion: 'Verify that the Zelqora backend is running and reachable.'
      });
      soundFx.playCriticalAlert();
    } finally {
      setIsValidating(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const isMockMode = activeTab === 'demo';
    const isAgentMode = activeTab === 'agent';
    const finalName = name.trim() || (isMockMode ? 'Demo Sandbox Cluster' : '');
    
    if (!finalName) {
      setSubmitError('Cluster Display Name is required.');
      return;
    }

    setSubmitError(null);
    setIsSubmitting(true);

    const connectionMode = isMockMode ? 'mock' : isAgentMode ? 'agent-push' : 'direct';
    const payload = {
      name: finalName,
      provider: isMockMode ? 'Kubernetes Sandbox' : provider,
      kubeconfig_content: isMockMode ? '' : isAgentMode ? 'agent-push' : kubeconfigContent,
      is_mock: isMockMode,
      connection_mode: connectionMode,
    };

    try {
      const res = await onSubmit(payload);
      if (res && res.success === false) {
        setSubmitError(res.error || 'Failed to register cluster.');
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
      setSubmitError(err.message || 'An unexpected error occurred.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const baseOrigin = typeof window !== 'undefined' && window.location?.origin ? window.location.origin : 'http://127.0.0.1:8000';
  const copyText = (value, key) => {
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(value).catch(() => {});
    }
    setCopiedKey(key);
    soundFx.playClick();
    setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2000);
  };

  const agentPreviewCommand = `${agentDownloadCommand(baseOrigin)} && ${agentRunCommand({ saasUrl: baseOrigin, clusterName: name || 'My-K8s-Cluster', interval: 15 })}`;

  return (
    <Modal
      onClose={onClose}
      maxWidth="680px"
      ariaLabelledBy="add-cluster-modal-title"
      headerContent={(
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <Server size={22} color="var(--accent-cyan)" />
          <h2 id="add-cluster-modal-title">
            {registeredAgentCluster ? 'Deploy Outbound Agent & Verify Heartbeat' : 'Connect & Register Kubernetes Cluster'}
          </h2>
        </div>
      )}
    >
      {registeredAgentCluster ? (
        (() => {
          const cid = registeredAgentCluster.cluster_id || registeredAgentCluster.id;
          const tok = registeredAgentCluster.agent_token;
          const cname = registeredAgentCluster.name || name || 'Cluster';
          // The token is typed at a hidden prompt, never put in a command line (shell history, process list).
          const cliCmd = standaloneAgentCommand({ saasUrl: baseOrigin, clusterName: cname, clusterId: cid, actionSigningPublicKey });
          const secretCmd = tokenSecretCommand();
          const { namespaces: fixNamespaces, invalid: badNamespaces } = parseNamespaces(fixNamespacesText);
          const namespacesNeeded = agentProfile === 'remediation-namespaced' && (fixNamespaces.length === 0 || badNamespaces.length > 0);
          const helmCmd = helmInstallCommand({
            saasUrl: baseOrigin,
            clusterId: cid,
            clusterName: cname,
            profile: agentProfile,
            namespaces: fixNamespaces,
            version: agentChartVersion(serverVersion),
            actionSigningPublicKey,
          });
          const profileChoices = [
            ['readonly', 'Read-only (recommended)', 'Monitors and diagnoses every namespace. Changes nothing; fixes are shown as commands to run yourself.'],
            ['remediation-namespaced', 'Fix issues in chosen namespaces', 'Reads every namespace; may restart, roll back or resize workloads only in the namespaces you list.'],
            ['remediation', 'Fix issues in any namespace', 'May restart, roll back or resize workloads and delete failing pods cluster-wide.'],
          ];
          const isConnected = Boolean(heartbeatState?.heartbeat_received);

          return (
            <div className="zq-stack">
              <div style={{
                background: 'rgba(var(--rgb-amber-500), 0.12)',
                border: '1px solid rgba(var(--rgb-amber-500), 0.4)',
                borderRadius: 'var(--radius-sm)',
                padding: '12px 14px',
                fontSize: 'var(--text-xs)',
                color: 'var(--color-amber-200)'
              }}>
                <strong>Save Your One-Time Agent Token (`{cid}`):</strong> This plaintext token is shown only once and stored as an irreversible SHA-256 hash.
                <div style={{
                  marginTop: '8px',
                  background: 'rgba(var(--rgb-black), 0.55)',
                  border: '1px solid var(--border-color)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '8px 10px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: '8px',
                  fontFamily: 'var(--font-mono)'
                }}>
                  <code style={{ color: 'var(--color-emerald-200)', wordBreak: 'break-all' }} data-testid="issued-agent-token">{tok}</code>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: '4px 10px', fontSize: 'var(--text-2xs)', flexShrink: 0 }}
                    onClick={() => copyText(tok, 'token')}
                  >
                    {copiedKey === 'token' ? <Check size={12} color="var(--color-emerald-400)" /> : <Copy size={12} />}
                    <span>{copiedKey === 'token' ? 'Copied' : 'Copy Token'}</span>
                  </button>
                </div>
              </div>

              <div>
                <div className="zq-step-title">
                  Option A — Zero-Dependency Python CLI (Local / VM / Bastion)
                </div>
                <div className="zq-code-row">
                  <pre data-testid="agent-cli-command">{cliCmd}</pre>
                  <button
                    type="button"
                    className="btn btn-secondary zq-btn-copy"
                    onClick={() => copyText(cliCmd, 'cli')}
                  >
                    {copiedKey === 'cli' ? <Check size={12} color="var(--color-emerald-400)" /> : <Copy size={12} />}
                    <span>{copiedKey === 'cli' ? 'Copied' : 'Copy CLI'}</span>
                  </button>
                </div>
              </div>

              <div>
                <div className="zq-step-title">
                  Option B — Production Helm Chart (In-Cluster Deployment)
                </div>
                <fieldset className="zq-choice-list">
                  <legend className="zq-step-title">What may the agent change?</legend>
                  {profileChoices.map(([value, label, desc]) => (
                    <label key={value} className="zq-choice">
                      <input
                        type="radio"
                        name="agent-profile"
                        value={value}
                        checked={agentProfile === value}
                        onChange={() => setAgentProfile(value)}
                      />
                      <span>
                        {label}
                        <span className="zq-choice-desc">{desc}</span>
                      </span>
                    </label>
                  ))}
                </fieldset>
                {agentProfile === 'remediation-namespaced' && (
                  <div className="form-group">
                    <label className="form-label" htmlFor="agent-fix-namespaces">Namespaces the agent may fix in</label>
                    <input
                      id="agent-fix-namespaces"
                      className="form-input"
                      placeholder="payments, web"
                      value={fixNamespacesText}
                      onChange={(e) => setFixNamespacesText(e.target.value)}
                    />
                    {badNamespaces.length > 0 ? (
                      <div className="zq-field-error" role="alert">
                        Not a valid namespace name: {badNamespaces.join(', ')}
                      </div>
                    ) : (
                      <div className="zq-field-hint">Comma separated. The namespaces must already exist.</div>
                    )}
                  </div>
                )}
                <div className="zq-step-title">1. Store the token in a Secret (you'll be asked to paste it; it isn't shown)</div>
                <div className="zq-code-row">
                  <pre data-testid="agent-secret-command">{secretCmd}</pre>
                  <button
                    type="button"
                    className="btn btn-secondary zq-btn-copy"
                    onClick={() => copyText(secretCmd, 'secret')}
                  >
                    {copiedKey === 'secret' ? <Check size={12} color="var(--color-emerald-400)" /> : <Copy size={12} />}
                    <span>{copiedKey === 'secret' ? 'Copied' : 'Copy'}</span>
                  </button>
                </div>
                <div className="zq-step-title">2. Install the agent</div>
                {namespacesNeeded ? (
                  <div className="zq-field-hint" data-testid="agent-helm-needs-namespaces">
                    List the namespaces the agent may fix in to get the install command.
                  </div>
                ) : (
                  <div className="zq-code-row">
                    <pre data-testid="agent-helm-command">{helmCmd}</pre>
                    <button
                      type="button"
                      className="btn btn-secondary zq-btn-copy"
                      onClick={() => copyText(helmCmd, 'helm')}
                    >
                      {copiedKey === 'helm' ? <Check size={12} color="var(--color-emerald-400)" /> : <Copy size={12} />}
                      <span>{copiedKey === 'helm' ? 'Copied' : 'Copy Helm'}</span>
                    </button>
                  </div>
                )}
              </div>

              <div style={{
                background: isConnected ? 'rgba(var(--rgb-emerald-500), 0.14)' : 'rgba(var(--rgb-cyan-500), 0.12)',
                border: `1px solid ${isConnected ? 'var(--color-emerald-500)' : 'rgba(var(--rgb-cyan-500), 0.35)'}`,
                borderRadius: 'var(--radius-sm)',
                padding: '12px 14px',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '12px',
                fontSize: 'var(--text-xs)'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: isConnected ? 'var(--color-emerald-300)' : 'var(--color-cyan-300)', fontWeight: 600 }}>
                  {isConnected ? <CheckCircle size={16} color="var(--color-emerald-500)" /> : <RefreshCw size={15} className="spin" />}
                  <span>
                    {isConnected
                      ? 'First agent heartbeat received — cluster is streaming live telemetry!'
                      : 'Waiting for first outbound agent heartbeat (polling every 3s)...'}
                  </span>
                </div>
                <button type="button" className="btn btn-primary" onClick={onClose}>
                  Done
                </button>
              </div>
            </div>
          );
        })()
      ) : (
        <>

        {/* Mode Selector Tabs */}
        <div style={{
          display: 'grid',
          gridTemplateColumns: kubeconfigClusters ? '1fr 1fr 1fr' : '1fr 1fr',
          gap: '8px',
          background: 'rgba(var(--rgb-slate-900), 0.6)',
          padding: '6px',
          borderRadius: 'var(--radius-sm)',
          border: '1px solid var(--border-color)',
          marginBottom: '20px'
        }}>
          {kubeconfigClusters && (
          <button
            type="button"
            onClick={() => { setActiveTab('direct'); setValidationResult(null); setSubmitError(null); }}
            style={{
              background: activeTab === 'direct' ? 'rgba(var(--rgb-cyan-500), 0.25)' : 'transparent',
              border: activeTab === 'direct' ? '1px solid var(--accent-cyan)' : '1px solid transparent',
              color: activeTab === 'direct' ? 'var(--color-white)' : 'var(--text-muted)',
              padding: '10px 14px',
              borderRadius: 'var(--radius-sm)',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: 'var(--text-sm)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '6px'
            }}
          >
            <Shield size={16} color={activeTab === 'direct' ? 'var(--accent-cyan)' : 'var(--text-muted)'} />
            <span>Direct Kubeconfig</span>
          </button>
          )}

          <button
            type="button"
            onClick={() => { setActiveTab('agent'); setValidationResult(null); setSubmitError(null); }}
            style={{
              background: activeTab === 'agent' ? 'rgba(var(--rgb-purple-500), 0.25)' : 'transparent',
              border: activeTab === 'agent' ? '1px solid var(--accent-purple)' : '1px solid transparent',
              color: activeTab === 'agent' ? 'var(--color-white)' : 'var(--text-muted)',
              padding: '10px 14px',
              borderRadius: 'var(--radius-sm)',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: 'var(--text-sm)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '6px'
            }}
          >
            <Terminal size={16} color={activeTab === 'agent' ? 'var(--accent-purple)' : 'var(--text-muted)'} />
            <span>Outbound Agent</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setActiveTab('demo');
              setValidationResult(null);
              setSubmitError(null);
              if (!name.trim()) {
                setName('Demo Sandbox Cluster');
              }
            }}
            style={{
              background: activeTab === 'demo' ? 'rgba(var(--rgb-green-500), 0.25)' : 'transparent',
              border: activeTab === 'demo' ? '1px solid var(--accent-green)' : '1px solid transparent',
              color: activeTab === 'demo' ? 'var(--color-white)' : 'var(--text-muted)',
              padding: '10px 14px',
              borderRadius: 'var(--radius-sm)',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: 'var(--text-sm)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '6px'
            }}
          >
            <Sparkles size={16} color={activeTab === 'demo' ? 'var(--accent-green)' : 'var(--text-muted)'} />
            <span>Demo Sandbox</span>
          </button>
        </div>

        {/* 1-Click Auto-Discovery Contexts */}
        {activeTab === 'direct' && discoveredClusters.length > 0 && (
          <div style={{
            background: 'rgba(var(--rgb-violet-500), 0.08)',
            border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
            borderRadius: 'var(--radius-lg)',
            padding: '12px',
            marginBottom: '16px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)', fontWeight: 700, color: 'var(--accent-purple-text)' }}>
                <Sparkles size={15} />
                <span>Discovered Local Kube Contexts ({discoveredClusters.length})</span>
              </div>
              <button 
                type="button" 
                onClick={fetchDiscoveredContexts}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}
                title="Refresh"
              >
                <RefreshCw size={13} />
              </button>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
              {discoveredClusters.map((ctx) => (
                <button
                  key={ctx.context_name}
                  type="button"
                  onClick={() => selectDiscoveredContext(ctx)}
                  style={{
                    background: name === ctx.context_name ? 'rgba(var(--rgb-violet-500), 0.3)' : 'rgba(var(--rgb-slate-900), 0.8)',
                    border: `1px solid ${name === ctx.context_name ? 'var(--accent-purple)' : 'var(--border-color)'}`,
                    color: 'var(--color-white)',
                    padding: '5px 10px',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: 'var(--text-2xs)',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                >
                  <Server size={11} color="var(--accent-cyan)" />
                  <span>{ctx.context_name}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="addcluster-cluster-display-name" className="form-label">Cluster Display Name</label>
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
            <label htmlFor="addcluster-cloud-provider-distribution" className="form-label">Cloud Provider / Distribution</label>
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

          {/* TAB 1: Direct Kubeconfig */}
          {activeTab === 'direct' && (
            <div className="form-group">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                <label className="form-label" style={{ marginBottom: 0 }}>ServiceAccount Kubeconfig (Read-Only RBAC)</label>
                <button
                  type="button"
                  onClick={handleTestConnection}
                  disabled={isValidating || !kubeconfigContent.trim()}
                  style={{
                    background: 'rgba(var(--rgb-cyan-500), 0.15)',
                    border: '1px solid var(--accent-cyan)',
                    color: 'var(--accent-cyan)',
                    padding: '4px 10px',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: 'var(--text-2xs)',
                    fontWeight: 600,
                    cursor: kubeconfigContent.trim() ? 'pointer' : 'not-allowed',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                >
                  {isValidating ? (
                    <>
                      <RefreshCw size={12} className="spin" />
                      <span>Probing API Server...</span>
                    </>
                  ) : (
                    <>
                      <Shield size={12} />
                      <span>Test Pre-Flight Connection</span>
                    </>
                  )}
                </button>
              </div>

              <textarea 
                className="form-textarea" 
                rows={4} 
                placeholder="Paste your Kubernetes / OpenShift Kubeconfig YAML content here..." 
                value={kubeconfigContent} 
                onChange={(e) => {
                  setKubeconfigContent(e.target.value);
                  setValidationResult(null);
                  setSubmitError(null);
                }}
                required={activeTab === 'direct'}
              />

              {/* Pre-Flight Probe Feedback Banner */}
              {validationResult && (
                <div style={{
                  marginTop: '10px',
                  padding: '12px',
                  borderRadius: 'var(--radius-sm)',
                  background: validationResult.ok ? 'rgba(var(--rgb-green-500), 0.1)' : 'rgba(var(--rgb-red-500), 0.1)',
                  border: `1px solid ${validationResult.ok ? 'rgba(var(--rgb-green-500), 0.4)' : 'rgba(var(--rgb-red-500), 0.4)'}`,
                  fontSize: 'var(--text-xs)'
                }}>
                  {validationResult.ok ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-green-400)' }}>
                      <CheckCircle size={16} />
                      <div>
                        <strong>Connection Verified:</strong> {validationResult.message}
                      </div>
                    </div>
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', color: 'var(--color-red-400)' }}>
                      <div className="zq-row">
                        <AlertCircle size={16} />
                        <strong>Pre-Flight Probe Failed [{validationResult.code}]:</strong>
                      </div>
                      <div style={{ marginLeft: '24px', color: 'var(--text-secondary)' }}>{validationResult.error}</div>
                      {validationResult.suggestion && (
                        <div style={{ marginLeft: '24px', color: 'var(--color-yellow-300)', fontSize: 'var(--text-xs)', marginTop: '2px' }}>
                          <em>{validationResult.suggestion}</em>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* TAB 2: Outbound Push Agent */}
          {activeTab === 'agent' && (
            <div style={{
              background: 'rgba(var(--rgb-slate-900), 0.8)',
              border: '1px solid rgba(var(--rgb-purple-500), 0.3)',
              borderRadius: 'var(--radius-sm)',
              padding: '14px',
              marginBottom: '16px'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--accent-purple-text)', fontWeight: 700, fontSize: 'var(--text-sm)', marginBottom: '8px' }}>
                <Terminal size={18} />
                <span>Zero-Config Outbound Push Agent</span>
              </div>
              <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', marginBottom: '12px', lineHeight: 1.5 }}>
                Ideal for <strong>Killercoda, Private VNets, Bare-Metal, or Behind Firewalls</strong> where your Zelqora server cannot establish direct inbound connections.
              </p>

              <div style={{
                background: 'rgba(var(--rgb-black), 0.6)',
                border: '1px solid var(--border-color)',
                borderRadius: 'var(--radius-sm)',
                padding: '10px 12px',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                fontFamily: 'var(--font-mono)',
                fontSize: 'var(--text-xs)',
                color: 'var(--color-cyan-400)'
              }}>
                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{agentPreviewCommand}</span>
                <button
                  type="button"
                  onClick={() => copyText(agentPreviewCommand, 'preview')}
                  style={{
                    background: copiedKey === 'preview' ? 'rgba(var(--rgb-green-500), 0.2)' : 'rgba(var(--rgb-white), 0.1)',
                    border: `1px solid ${copiedKey === 'preview' ? 'var(--accent-green)' : 'var(--border-color)'}`,
                    color: copiedKey === 'preview' ? 'var(--accent-green)' : 'var(--color-white)',
                    padding: '4px 8px',
                    borderRadius: 'var(--radius-sm)',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                    fontSize: 'var(--text-2xs)'
                  }}
                >
                  {copiedKey === 'preview' ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedKey === 'preview' ? 'Copied' : 'Copy'}</span>
                </button>
              </div>

              <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', marginTop: '8px' }}>
                As soon as you run the command inside your cluster, Zelqora will auto-stream live node and pod metrics to your dashboard in real-time.
              </p>
            </div>
          )}

          {/* TAB 3: Demo Sandbox */}
          {activeTab === 'demo' && (
            <div style={{
              background: 'rgba(var(--rgb-green-500), 0.08)',
              border: '1px solid rgba(var(--rgb-green-500), 0.3)',
              borderRadius: 'var(--radius-sm)',
              padding: '14px',
              marginBottom: '16px'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--accent-green)', fontWeight: 700, fontSize: 'var(--text-sm)', marginBottom: '6px' }}>
                <Sparkles size={18} />
                <span>Simulated Sandbox Environment</span>
              </div>
              <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                Creates an interactive simulated cluster card with live node health metrics, real-time simulated pod crash loops, and AI root-cause diagnostics without requiring any real cloud credentials.
              </p>
            </div>
          )}

          {/* Submit Error Banner */}
          {submitError && (
            <div style={{
              marginBottom: '16px',
              padding: '10px 12px',
              borderRadius: 'var(--radius-sm)',
              background: 'rgba(var(--rgb-red-500), 0.15)',
              border: '1px solid var(--accent-red)',
              color: 'var(--color-red-400)',
              fontSize: 'var(--text-xs)',
              display: 'flex',
              alignItems: 'center',
              gap: '8px'
            }}>
              <AlertCircle size={16} />
              <span>{submitError}</span>
            </div>
          )}

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '20px' }}>
            {onOpenDocs ? (
              <button 
                type="button" 
                onClick={() => { onClose(); onOpenDocs(); }}
                style={{ background: 'transparent', border: 'none', color: 'var(--color-purple-400)', fontSize: 'var(--text-xs)', cursor: 'pointer', textDecoration: 'underline' }}
              >
                View Agent & RBAC Docs
              </button>
            ) : <div />}

            <div style={{ display: 'flex', gap: '12px' }}>
              <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isSubmitting}>
                Cancel
              </button>
              <button 
                type="submit" 
                className="btn btn-primary"
                disabled={isSubmitting || isValidating}
              >
                {isSubmitting ? 'Registering...' : (activeTab === 'demo' ? 'Launch Demo Cluster' : activeTab === 'agent' ? 'Register & Issue Agent Token' : 'Connect Cluster')}
              </button>
            </div>
          </div>
        </form>
        </>
      )}
    </Modal>
  );
}
