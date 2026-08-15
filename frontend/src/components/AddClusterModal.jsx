import React, { useState, useEffect } from 'react';
import { X, Upload, Server, Sparkles, CheckCircle, AlertCircle, RefreshCw, Terminal, Shield, Copy, Check, Radio } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function AddClusterModal({ onClose, onSubmit, onOpenDocs }) {
  const [activeTab, setActiveTab] = useState('direct'); // 'direct' | 'agent' | 'demo'
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('Azure AKS');
  const [kubeconfigContent, setKubeconfigContent] = useState('');
  const [discoveredClusters, setDiscoveredClusters] = useState([]);
  
  // Validation states
  const [isValidating, setIsValidating] = useState(false);
  const [validationResult, setValidationResult] = useState(null); // { ok, code, message, error, suggestion, server_version }
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [copiedAgentCmd, setCopiedAgentCmd] = useState(false);

  useEffect(() => {
    fetchDiscoveredContexts();
  }, []);

  const fetchDiscoveredContexts = async () => {
    try {
      const res = await fetch('/api/v1/clusters/discover');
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
      const res = await fetch('/api/v1/clusters/validate', {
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
    } catch (err) {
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
    const finalName = name.trim() || (isMockMode ? 'Demo Sandbox Cluster' : '');
    
    if (!finalName) {
      setSubmitError('Cluster Display Name is required.');
      return;
    }

    setSubmitError(null);
    setIsSubmitting(true);

    const payload = {
      name: finalName,
      provider: isMockMode ? 'Kubernetes Sandbox' : provider,
      kubeconfig_content: isMockMode ? '' : kubeconfigContent,
      is_mock: isMockMode
    };

    try {
      const res = await onSubmit(payload);
      if (res && res.success === false) {
        setSubmitError(res.error || 'Failed to register cluster.');
        soundFx.playCriticalAlert();
      } else {
        soundFx.playSuccess();
        onClose();
      }
    } catch (err) {
      setSubmitError(err.message || 'An unexpected error occurred.');
    } finally {
      setIsSubmitting(false);
    }
  };


  const agentCommandText = `python3 agent.py --cluster "${name || 'My-K8s-Cluster'}" --interval 10`;

  const copyAgentCommand = () => {
    navigator.clipboard.writeText(agentCommandText);
    setCopiedAgentCmd(true);
    soundFx.playClick();
    setTimeout(() => setCopiedAgentCmd(false), 2000);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '680px' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Server size={22} color="var(--accent-cyan)" />
            <h2>Connect & Register Kubernetes Cluster</h2>
          </div>
          <button className="close-btn" onClick={onClose}><X size={20} /></button>
        </div>

        {/* Mode Selector Tabs */}
        <div style={{
          display: 'grid',
          gridTemplateColumns: '1fr 1fr 1fr',
          gap: '8px',
          background: 'rgba(15, 23, 42, 0.6)',
          padding: '6px',
          borderRadius: '10px',
          border: '1px solid var(--border-color)',
          marginBottom: '20px'
        }}>
          <button
            type="button"
            onClick={() => { setActiveTab('direct'); setValidationResult(null); setSubmitError(null); }}
            style={{
              background: activeTab === 'direct' ? 'linear-gradient(135deg, rgba(6, 182, 212, 0.25), rgba(59, 130, 246, 0.25))' : 'transparent',
              border: activeTab === 'direct' ? '1px solid var(--accent-cyan)' : '1px solid transparent',
              color: activeTab === 'direct' ? '#FFFFFF' : 'var(--text-muted)',
              padding: '10px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: '0.85rem',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '6px'
            }}
          >
            <Shield size={16} color={activeTab === 'direct' ? 'var(--accent-cyan)' : 'var(--text-muted)'} />
            <span>Direct Kubeconfig</span>
          </button>

          <button
            type="button"
            onClick={() => { setActiveTab('agent'); setValidationResult(null); setSubmitError(null); }}
            style={{
              background: activeTab === 'agent' ? 'linear-gradient(135deg, rgba(168, 85, 247, 0.25), rgba(236, 72, 153, 0.25))' : 'transparent',
              border: activeTab === 'agent' ? '1px solid var(--accent-purple)' : '1px solid transparent',
              color: activeTab === 'agent' ? '#FFFFFF' : 'var(--text-muted)',
              padding: '10px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: '0.85rem',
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
              background: activeTab === 'demo' ? 'linear-gradient(135deg, rgba(34, 197, 94, 0.25), rgba(16, 185, 129, 0.25))' : 'transparent',
              border: activeTab === 'demo' ? '1px solid var(--accent-green)' : '1px solid transparent',
              color: activeTab === 'demo' ? '#FFFFFF' : 'var(--text-muted)',
              padding: '10px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: '0.85rem',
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
            background: 'rgba(139, 92, 246, 0.08)',
            border: '1px solid rgba(139, 92, 246, 0.3)',
            borderRadius: '12px',
            padding: '12px',
            marginBottom: '16px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.82rem', fontWeight: 700, color: 'var(--accent-purple)' }}>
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
                    background: name === ctx.context_name ? 'rgba(139, 92, 246, 0.3)' : 'rgba(15, 23, 42, 0.8)',
                    border: `1px solid ${name === ctx.context_name ? 'var(--accent-purple)' : 'var(--border-color)'}`,
                    color: '#FFFFFF',
                    padding: '5px 10px',
                    borderRadius: '6px',
                    fontSize: '0.75rem',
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
            <label className="form-label">Cluster Display Name</label>
            <input 
              type="text" 
              className="form-input" 
              placeholder="e.g. Production EKS US-East" 
              value={name} 
              onChange={(e) => setName(e.target.value)} 
              required 
            />
          </div>

          <div className="form-group">
            <label className="form-label">Cloud Provider / Distribution</label>
            <select 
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
                    background: 'rgba(6, 182, 212, 0.15)',
                    border: '1px solid var(--accent-cyan)',
                    color: 'var(--accent-cyan)',
                    padding: '4px 10px',
                    borderRadius: '6px',
                    fontSize: '0.75rem',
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
                  borderRadius: '8px',
                  background: validationResult.ok ? 'rgba(34, 197, 94, 0.1)' : 'rgba(239, 68, 68, 0.1)',
                  border: `1px solid ${validationResult.ok ? 'rgba(34, 197, 94, 0.4)' : 'rgba(239, 68, 68, 0.4)'}`,
                  fontSize: '0.82rem'
                }}>
                  {validationResult.ok ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#4ADE80' }}>
                      <CheckCircle size={16} />
                      <div>
                        <strong>Connection Verified:</strong> {validationResult.message}
                      </div>
                    </div>
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', color: '#F87171' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <AlertCircle size={16} />
                        <strong>Pre-Flight Probe Failed [{validationResult.code}]:</strong>
                      </div>
                      <div style={{ marginLeft: '24px', color: 'var(--text-secondary)' }}>{validationResult.error}</div>
                      {validationResult.suggestion && (
                        <div style={{ marginLeft: '24px', color: '#FDE047', fontSize: '0.78rem', marginTop: '2px' }}>
                          💡 <em>{validationResult.suggestion}</em>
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
              background: 'rgba(15, 23, 42, 0.8)',
              border: '1px solid rgba(168, 85, 247, 0.3)',
              borderRadius: '10px',
              padding: '14px',
              marginBottom: '16px'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--accent-purple)', fontWeight: 700, fontSize: '0.88rem', marginBottom: '8px' }}>
                <Terminal size={18} />
                <span>Zero-Config Outbound Push Agent</span>
              </div>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '12px', lineHeight: 1.5 }}>
                Ideal for <strong>Killercoda, Private VNets, Bare-Metal, or Behind Firewalls</strong> where your Zelqora server cannot establish direct inbound connections.
              </p>

              <div style={{
                background: 'rgba(0, 0, 0, 0.6)',
                border: '1px solid var(--border-color)',
                borderRadius: '8px',
                padding: '10px 12px',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                fontFamily: 'monospace',
                fontSize: '0.8rem',
                color: '#38BDF8'
              }}>
                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{agentCommandText}</span>
                <button
                  type="button"
                  onClick={copyAgentCommand}
                  style={{
                    background: copiedAgentCmd ? 'rgba(34, 197, 94, 0.2)' : 'rgba(255, 255, 255, 0.1)',
                    border: `1px solid ${copiedAgentCmd ? 'var(--accent-green)' : 'var(--border-color)'}`,
                    color: copiedAgentCmd ? 'var(--accent-green)' : '#FFFFFF',
                    padding: '4px 8px',
                    borderRadius: '6px',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                    fontSize: '0.75rem'
                  }}
                >
                  {copiedAgentCmd ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedAgentCmd ? 'Copied' : 'Copy'}</span>
                </button>
              </div>

              <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '8px' }}>
                ✨ As soon as you run the command inside your cluster, Zelqora will auto-stream live node and pod metrics to your dashboard in real-time.
              </p>
            </div>
          )}

          {/* TAB 3: Demo Sandbox */}
          {activeTab === 'demo' && (
            <div style={{
              background: 'rgba(34, 197, 94, 0.08)',
              border: '1px solid rgba(34, 197, 94, 0.3)',
              borderRadius: '10px',
              padding: '14px',
              marginBottom: '16px'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--accent-green)', fontWeight: 700, fontSize: '0.88rem', marginBottom: '6px' }}>
                <Sparkles size={18} />
                <span>Simulated Sandbox Environment</span>
              </div>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                Creates an interactive simulated cluster card with live node health metrics, real-time simulated pod crash loops, and AI root-cause diagnostics without requiring any real cloud credentials.
              </p>
            </div>
          )}

          {/* Submit Error Banner */}
          {submitError && (
            <div style={{
              marginBottom: '16px',
              padding: '10px 12px',
              borderRadius: '8px',
              background: 'rgba(239, 68, 68, 0.15)',
              border: '1px solid var(--accent-red)',
              color: '#F87171',
              fontSize: '0.82rem',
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
                style={{ background: 'transparent', border: 'none', color: '#C084FC', fontSize: '0.82rem', cursor: 'pointer', textDecoration: 'underline' }}
              >
                📖 View Agent & RBAC Docs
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
                {isSubmitting ? 'Registering...' : (activeTab === 'demo' ? 'Launch Demo Cluster' : 'Connect Cluster')}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
