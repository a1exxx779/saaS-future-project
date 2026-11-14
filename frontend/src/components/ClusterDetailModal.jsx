import React, { useState, useEffect } from 'react';
import { Server, AlertOctagon, Layers, X, Cpu, HardDrive, AlertTriangle, Bot, Copy, Check, ShieldAlert, ShieldCheck, Zap, Clock, XCircle, Terminal, ChevronDown, ChevronUp, Trash2, Key, Lock, RefreshCw, Shield, Search, Activity, CheckCircle2, AlertCircle, ArrowUpRight, PlusCircle } from 'lucide-react';
import { classifyRemediationAction } from '../utils/remediationClassifier';

export default function ClusterDetailModal({ cluster, onClose, onDeleteCluster }) {
  const [activeTab, setActiveTab] = useState('issues');
  const [workloadView, setWorkloadView] = useState('failing'); // 'failing' | 'all'
  const [workloadSearch, setWorkloadSearch] = useState('');
  const [copiedCmd, setCopiedCmd] = useState(null);
  const [healingResult, setHealingResult] = useState(null);
  const [healingLoading, setHealingLoading] = useState(false);
  const [aiScanLoading, setAiScanLoading] = useState(false);
  const [aiScanResult, setAiScanResult] = useState(null);
  const [remediationHistory, setRemediationHistory] = useState([]);
  const [showRawStderr, setShowRawStderr] = useState(false);
  const [copiedFix, setCopiedFix] = useState(false);
  const [events, setEvents] = useState([]);
  const [tokenInfo, setTokenInfo] = useState(null);
  const [rotatingToken, setRotatingToken] = useState(false);
  const [freshToken, setFreshToken] = useState(null);
  const [copiedToken, setCopiedToken] = useState(false);

  const topRemediation = classifyRemediationAction(cluster && cluster.issues && cluster.issues[0]);

  useEffect(() => {
    if (cluster) {
      fetch(`/api/v1/clusters/${cluster.cluster_id}/events`)
        .then((res) => res.json())
        .then((data) => setEvents(data))
        .catch(() => setEvents(getFallbackEvents()));
      fetchTokenInfo();
      fetchRemediationStatus();
    }
  }, [cluster]);

  const fetchRemediationStatus = async () => {
    if (!cluster) return;
    try {
      const res = await fetch(`/api/v1/clusters/${cluster.cluster_id}/remediation-status`);
      if (res.ok) {
        const data = await res.json();
        if (data && data.actions) {
          setRemediationHistory(data.actions);
        }
      }
    } catch {
      // Ignore network errors
    }
  };

  const handleAiScanAndHeal = async () => {
    if (!cluster) return;
    setAiScanLoading(true);
    setAiScanResult(null);
    try {
      const res = await fetch(`/api/v1/clusters/${cluster.cluster_id}/ai-scan?auto_heal=true`, {
        method: 'POST'
      });
      const data = await res.json();
      setAiScanResult(data);
      fetchRemediationStatus();
    } catch (e) {
      setAiScanResult({
        status: 'FAILED',
        message: e.message || 'Failed to execute autonomous AI scan.'
      });
    } finally {
      setAiScanLoading(false);
    }
  };

  const fetchTokenInfo = async () => {
    try {
      const res = await fetch(`/api/v1/clusters/${cluster.cluster_id}/token`);
      if (res.ok) {
        const data = await res.json();
        setTokenInfo(data);
        if (data.agent_token) {
          setFreshToken(data.agent_token);
        }
      }
    } catch (e) {
      console.warn('Failed to fetch token info', e);
    }
  };

  const handleRotateToken = async () => {
    if (!window.confirm(`Rotate agent authentication token for '${cluster.name}'? Active push agents will need the new token.`)) {
      return;
    }
    setRotatingToken(true);
    try {
      const res = await fetch(`/api/v1/clusters/${cluster.cluster_id}/token/rotate`, { method: 'POST' });
      if (res.ok) {
        const data = await res.json();
        setTokenInfo(data);
        setFreshToken(data.agent_token);
      }
    } catch (e) {
      console.error('Failed to rotate token', e);
    } finally {
      setRotatingToken(false);
    }
  };


  if (!cluster) return null;

  const handleCopyCmd = (cmd, idx) => {
    navigator.clipboard.writeText(cmd);
    setCopiedCmd(idx);
    setTimeout(() => setCopiedCmd(null), 3000);
  };

  const handleCopyFix = (cmd) => {
    navigator.clipboard.writeText(cmd);
    setCopiedFix(true);
    setTimeout(() => setCopiedFix(false), 3000);
  };

  const handleSelfHeal = async (podName, namespace, action) => {
    setHealingLoading(true);
    setHealingResult(null);
    try {
      const res = await fetch(`/api/v1/clusters/${cluster.cluster_id}/self-heal?pod_name=${podName}&namespace=${namespace}&action=${action}`, {
        method: 'POST'
      });
      const data = await res.json();
      setHealingResult(data);
      fetchRemediationStatus();
    } catch (e) {
      setHealingResult({
        status: 'FAILED',
        error_code: 'K8S_ERR_CLUSTER_UNREACHABLE',
        error_category: 'API Connection Dropped',
        error_message: 'Unable to reach backend telemetry API server.',
        raw_stderr: e.message || 'Network request failed',
        blast_radius: 'No changes sent. Existing cluster state intact.',
        suggested_fix: `kubectl rollout restart deployment/${podName.split('-')[0]} -n ${namespace}`,
        message: 'Network connection dropped while dispatching remediation command.'
      });
    } finally {
      setHealingLoading(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '960px' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h2 style={{ fontSize: '1.4rem' }}>{cluster.name} — Fleet Telemetry Inspector</h2>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Provider: {cluster.provider} • ID: {cluster.cluster_id} • Status: <span style={{ color: cluster.overall_status === 'Healthy' ? '#10B981' : (cluster.overall_status === 'Warning' ? '#F59E0B' : (cluster.overall_status === 'Offline' ? '#94A3B8' : '#EF4444')), fontWeight: 600 }}>{cluster.overall_status}</span>
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <button
              className="btn btn-secondary"
              onClick={handleAiScanAndHeal}
              disabled={aiScanLoading || healingLoading}
              style={{
                padding: '6px 14px',
                fontSize: '0.8rem',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                background: 'linear-gradient(135deg, rgba(139, 92, 246, 0.25), rgba(6, 182, 212, 0.25))',
                border: '1px solid rgba(139, 92, 246, 0.5)',
                color: '#E9D5FF',
                cursor: (aiScanLoading || healingLoading) ? 'not-allowed' : 'pointer'
              }}
              title="Run connected AI Agent to scan cluster telemetry, diagnose failing pods, and queue verified self-healing"
            >
              {aiScanLoading ? <RefreshCw size={14} className="spin" /> : <Bot size={14} color="#C084FC" />}
              <span>{aiScanLoading ? 'AI Scanning...' : '🤖 AI Scan & Heal'}</span>
            </button>

            <button
              className="btn btn-primary"
              onClick={() => {
                const targetIssue = cluster.issues && cluster.issues[0];
                const podName = targetIssue ? targetIssue.pod_name : (cluster.name.toLowerCase().replace(/\s+/g, '-') + '-api');
                const namespace = targetIssue ? (targetIssue.namespace || 'default') : 'default';
                const action = topRemediation.action;
                handleSelfHeal(podName, namespace, action);
              }}
              disabled={healingLoading}
              style={{
                padding: '6px 14px',
                fontSize: '0.8rem',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                background: cluster.overall_status === 'Offline'
                  ? 'linear-gradient(135deg, #64748B, #475569)'
                  : ((cluster.issues && cluster.issues.length > 0)
                      ? topRemediation.badgeColor
                      : 'linear-gradient(135deg, #10B981, #059669)'),
                boxShadow: (cluster.issues && cluster.issues.length > 0 && cluster.overall_status !== 'Offline')
                  ? topRemediation.boxShadow
                  : 'none',
                color: '#FFFFFF',
                cursor: healingLoading ? 'not-allowed' : 'pointer'
              }}
              title={cluster.overall_status === 'Offline' ? 'Queue self-healing task for next agent reconnect' : topRemediation.description}
            >
              {healingLoading ? <RefreshCw size={14} className="spin" /> : <Zap size={14} />}
              <span>
                {healingLoading 
                  ? 'Healing...' 
                  : ((cluster.issues && cluster.issues.length > 0) 
                      ? topRemediation.label
                      : '⚡ 1-Click Self-Heal')}
              </span>
            </button>

            {onDeleteCluster && (
              <button 
                className="btn btn-secondary" 
                onClick={() => {
                  if (window.confirm(`Disconnect and remove cluster '${cluster.name}' from your ZELQORA fleet?`)) {
                    onDeleteCluster(cluster.cluster_id);
                    onClose();
                  }
                }}
                style={{ padding: '6px 12px', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '6px', color: '#F87171' }}
              >
                <Trash2 size={14} />
                <span>Disconnect Cluster</span>
              </button>
            )}
            <button className="close-btn" onClick={onClose}>
              <X size={20} />
            </button>
          </div>
        </div>

        {/* Offline Cluster Notification Banner */}
        {cluster.overall_status === 'Offline' && (
          <div style={{
            background: 'rgba(100, 116, 139, 0.12)',
            border: '1px solid rgba(148, 163, 184, 0.25)',
            color: '#CBD5E1',
            padding: '12px 18px',
            borderRadius: '10px',
            marginBottom: '20px',
            fontSize: '0.85rem',
            display: 'flex',
            alignItems: 'center',
            gap: '10px'
          }}>
            <Server size={18} color="#94A3B8" />
            <div>
              <strong>Cluster is Currently Offline:</strong> Outbound push agent disconnected or environment is dormant. Showing last recorded telemetry state.
            </div>
          </div>
        )}

        {/* Self-Healing Loading Banner */}
        {healingLoading && (
          <div style={{ background: 'rgba(59, 130, 246, 0.15)', border: '1px solid #3B82F6', color: '#93C5FD', padding: '14px 18px', borderRadius: '10px', marginBottom: '20px', fontSize: '0.88rem', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Zap size={18} color="#60A5FA" className="animate-spin" />
            <span>Dispatching zero-downtime remediation to <strong>{cluster.name}</strong>...</span>
          </div>
        )}

        {/* Autonomous AI Scan & Closed-Loop Verification Banner */}
        {aiScanResult && (
          <div style={{
            background: 'linear-gradient(135deg, rgba(139, 92, 246, 0.14), rgba(6, 182, 212, 0.12))',
            border: '1px solid rgba(139, 92, 246, 0.45)',
            borderRadius: '12px',
            padding: '16px 20px',
            marginBottom: '20px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Bot size={20} color="#C084FC" />
                <div>
                  <h4 style={{ margin: 0, fontSize: '0.95rem', color: '#E9D5FF', fontWeight: 700 }}>
                    Autonomous AI Scan Completed ({aiScanResult.ai_provider || 'Built-in SRE Engine'})
                  </h4>
                  <p style={{ margin: '4px 0 0 0', fontSize: '0.84rem', color: '#CBD5E1' }}>
                    {aiScanResult.message}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setAiScanResult(null)}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px' }}
                title="Dismiss"
              >
                <X size={16} />
              </button>
            </div>
            {aiScanResult.scan_results && aiScanResult.scan_results.length > 0 && (
              <div style={{ marginTop: '12px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {aiScanResult.scan_results.map((sr, i) => (
                  <div key={i} style={{ background: 'rgba(0,0,0,0.45)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: '8px', padding: '10px 12px', fontSize: '0.8rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                      <strong style={{ color: '#F8FAFC' }}>{sr.namespace}/{sr.pod_name} ({sr.status})</strong>
                      <span style={{ color: '#34D399', fontWeight: 600, fontSize: '0.75rem' }}>
                        Action: {sr.action_type} {sr.queued_action_id ? `• Queued (#${sr.queued_action_id})` : ''}
                      </span>
                    </div>
                    <div style={{ color: '#93C5FD' }}><strong>Root Cause:</strong> {sr.root_cause}</div>
                    <div style={{ color: '#A7F3D0', fontFamily: 'monospace', fontSize: '0.75rem', marginTop: '4px' }}>{sr.kubectl_command}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Recent Closed-Loop Remediation Verification Status */}
        {remediationHistory && remediationHistory.length > 0 && (
          <div style={{
            background: 'rgba(15, 23, 42, 0.75)',
            border: '1px solid rgba(59, 130, 246, 0.25)',
            borderRadius: '10px',
            padding: '12px 16px',
            marginBottom: '20px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '10px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '0.82rem' }}>
              <Activity size={16} color="#38BDF8" />
              <div>
                <strong style={{ color: '#F8FAFC' }}>Latest Closed-Loop Remediation:</strong>{' '}
                <span style={{ color: '#CBD5E1', fontFamily: 'monospace' }}>
                  {remediationHistory[0].namespace}/{remediationHistory[0].pod_name} ({remediationHistory[0].action_type})
                </span>
              </div>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{
                padding: '3px 10px',
                borderRadius: '12px',
                fontSize: '0.74rem',
                fontWeight: 700,
                background: remediationHistory[0].status === 'COMPLETED'
                  ? 'rgba(16, 185, 129, 0.2)'
                  : (remediationHistory[0].status === 'FAILED' ? 'rgba(239, 68, 68, 0.2)' : 'rgba(245, 158, 11, 0.2)'),
                color: remediationHistory[0].status === 'COMPLETED'
                  ? '#34D399'
                  : (remediationHistory[0].status === 'FAILED' ? '#F87171' : '#FBBF24'),
                border: `1px solid ${remediationHistory[0].status === 'COMPLETED' ? '#10B981' : (remediationHistory[0].status === 'FAILED' ? '#EF4444' : '#F59E0B')}`
              }}>
                {remediationHistory[0].status === 'COMPLETED'
                  ? '✅ VERIFIED HEALTHY'
                  : (remediationHistory[0].status === 'FAILED' ? '❌ VERIFICATION FAILED' : '⏳ QUEUED FOR AGENT EXECUTION')}
              </span>
              <button
                onClick={fetchRemediationStatus}
                style={{ background: 'transparent', border: 'none', color: '#94A3B8', cursor: 'pointer', display: 'flex', alignItems: 'center' }}
                title="Refresh verification status"
              >
                <RefreshCw size={13} />
              </button>
            </div>
          </div>
        )}

        {/* Self-Healing Diagnostic Feedback Card */}
        {healingResult && (() => {
          const isOk = healingResult.status === 'SUCCESS' || healingResult.status === 'QUEUED';
          const isQueued = healingResult.status === 'QUEUED';
          return (
          <div style={{
            background: isOk ? 'rgba(16, 185, 129, 0.12)' : 'rgba(239, 68, 68, 0.12)',
            border: `1px solid ${isOk ? '#10B981' : '#EF4444'}`,
            borderRadius: '12px',
            padding: '16px 20px',
            marginBottom: '20px',
            animation: 'fadeIn 0.2s ease-in-out'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                {isOk ? (
                  <Zap size={20} color="#10B981" />
                ) : (
                  <XCircle size={20} color="#EF4444" />
                )}
                <div>
                  <h4 style={{ margin: 0, fontSize: '0.95rem', color: isOk ? '#A7F3D0' : '#FCA5A5', fontWeight: 700 }}>
                    {isQueued ? 'Remediation Queued for Agent Execution' : (isOk ? 'Remediation Applied Successfully' : `Remediation Blocked: ${healingResult.error_category || 'Execution Error'}`)}
                  </h4>
                  <p style={{ margin: '4px 0 0 0', fontSize: '0.84rem', color: isOk ? '#E2E8F0' : '#FECACA' }}>
                    {healingResult.message || healingResult.error_message}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setHealingResult(null)}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px' }}
                title="Dismiss"
              >
                <X size={16} />
              </button>
            </div>

            {/* Blast Radius Guarantee Badge */}
            {healingResult.blast_radius && (
              <div style={{
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                marginTop: '12px',
                padding: '8px 12px',
                borderRadius: '6px',
                background: isOk ? 'rgba(16, 185, 129, 0.15)' : 'rgba(59, 130, 246, 0.15)',
                color: isOk ? '#6EE7B7' : '#93C5FD',
                fontSize: '0.8rem',
                fontWeight: 600
              }}>
                <ShieldCheck size={16} />
                <span><strong>Blast Radius Safety:</strong> {healingResult.blast_radius}</span>
              </div>
            )}

            {/* Suggested SRE Manual Fix Command (For Failures) */}
            {healingResult.status === 'FAILED' && healingResult.suggested_fix && (
              <div style={{ marginTop: '12px' }}>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <Terminal size={14} color="#60A5FA" />
                  Recommended SRE Manual Override:
                </div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: 'rgba(0,0,0,0.6)', padding: '8px 12px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.1)' }}>
                  <code style={{ fontSize: '0.8rem', color: '#FDE68A', fontFamily: 'monospace' }}>
                    {healingResult.suggested_fix}
                  </code>
                  <button
                    className="btn btn-secondary"
                    onClick={() => handleCopyFix(healingResult.suggested_fix)}
                    style={{ padding: '4px 10px', fontSize: '0.75rem', gap: '4px' }}
                  >
                    {copiedFix ? <Check size={13} color="#10B981" /> : <Copy size={13} />}
                    <span>{copiedFix ? 'Copied!' : 'Copy Fix'}</span>
                  </button>
                </div>
              </div>
            )}

            {/* Raw Stderr Trace Toggle */}
            {healingResult.status === 'FAILED' && healingResult.raw_stderr && (
              <div style={{ marginTop: '10px' }}>
                <button
                  onClick={() => setShowRawStderr(!showRawStderr)}
                  style={{
                    background: 'transparent',
                    border: 'none',
                    color: '#94A3B8',
                    fontSize: '0.78rem',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                    padding: '2px 0'
                  }}
                >
                  {showRawStderr ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  <span>{showRawStderr ? 'Hide' : 'View'} Raw K8s API Output</span>
                </button>
                {showRawStderr && (
                  <pre style={{
                    marginTop: '8px',
                    padding: '10px 14px',
                    borderRadius: '6px',
                    background: 'rgba(0,0,0,0.85)',
                    border: '1px solid rgba(239, 68, 68, 0.3)',
                    color: '#F87171',
                    fontSize: '0.75rem',
                    fontFamily: 'monospace',
                    whiteSpace: 'pre-wrap',
                    maxHeight: '120px',
                    overflowY: 'auto'
                  }}>
                    {healingResult.raw_stderr}
                  </pre>
                )}
              </div>
            )}
          </div>
          );
        })()}

        {/* Blast Radius Dependency Chain */}
        {cluster.issues && cluster.issues.length > 0 && (
          <div style={{
            background: 'rgba(0,0,0,0.4)',
            border: '1px solid var(--border-color)',
            borderRadius: '12px',
            padding: '16px 20px',
            marginBottom: '24px'
          }}>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '10px', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <ShieldAlert size={14} color="#F59E0B" />
              ZELQORA Incident Blast Radius & Dependency Flow:
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', fontSize: '0.85rem', fontWeight: 600 }}>
              <span style={{ background: 'rgba(59, 130, 246, 0.15)', border: '1px solid rgba(59, 130, 246, 0.3)', color: '#60A5FA', padding: '4px 10px', borderRadius: '6px' }}>
                Ingress Gateway 🟢
              </span>
              <span style={{ color: 'var(--text-muted)' }}>➔</span>
              <span style={{ background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.3)', color: '#34D399', padding: '4px 10px', borderRadius: '6px' }}>
                Auth Service 🟢
              </span>
              <span style={{ color: 'var(--text-muted)' }}>➔</span>
              <span style={{ background: 'rgba(239, 68, 68, 0.2)', border: '1px solid rgba(239, 68, 68, 0.4)', color: '#FCA5A5', padding: '4px 10px', borderRadius: '6px', boxShadow: '0 0 10px rgba(239, 68, 68, 0.3)' }}>
                {cluster.issues[0].pod_name.split('-')[0] || 'Payment API'} 🔴 (AFFECTED)
              </span>
              <span style={{ color: 'var(--text-muted)' }}>➔</span>
              <span style={{ background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.3)', color: '#34D399', padding: '4px 10px', borderRadius: '6px' }}>
                PostgreSQL DB 🟢
              </span>
            </div>
          </div>
        )}

        {/* Tab Selection */}
        <div style={{ display: 'flex', gap: '12px', marginBottom: '24px', borderBottom: '1px solid var(--border-color)', paddingBottom: '12px' }}>
          <button 
            className={`btn ${activeTab === 'issues' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('issues')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <AlertOctagon size={16} />
            Pod Issues & AI Fixes ({cluster.problematic_pods_count})
          </button>
          <button 
            className={`btn ${activeTab === 'events' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('events')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <Clock size={16} />
            K8s Warning Events Timeline
          </button>
          <button 
            className={`btn ${activeTab === 'nodes' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('nodes')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <Server size={16} />
            Nodes ({cluster.total_nodes})
          </button>
          <button 
            className={`btn ${activeTab === 'namespaces' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => setActiveTab('namespaces')}
            style={{ padding: '6px 14px', fontSize: '0.85rem' }}
          >
            <Layers size={16} />
            Namespaces ({cluster.namespaces ? cluster.namespaces.length : 0})
          </button>
          <button 
            className={`btn ${activeTab === 'security' ? 'btn-primary' : 'btn-secondary'}`} 
            onClick={() => { setActiveTab('security'); fetchTokenInfo(); }}
            style={{ padding: '6px 14px', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '6px' }}
          >
            <Key size={16} />
            Security & Agent Token
          </button>
        </div>

        {/* Tab Content: Pod Issues & Workloads Explorer */}
        {activeTab === 'issues' && (() => {
          const baseHealthyWorkloads = [
            { namespace: 'kube-system', pod_name: 'coredns-7c65d6cfc9-w82la', ready: '2/2', status: 'Running', memory_pct: 24, restart_count: 0, age: '14d' },
            { namespace: 'kube-system', pod_name: 'kube-proxy-m49k2', ready: '1/1', status: 'Running', memory_pct: 18, restart_count: 0, age: '14d' },
            { namespace: 'ingress-nginx', pod_name: 'ingress-nginx-controller-6d74', ready: '1/1', status: 'Running', memory_pct: 42, restart_count: 0, age: '6d' },
            { namespace: 'monitoring', pod_name: 'prometheus-server-5f8b9', ready: '1/1', status: 'Warning', memory_pct: 89, restart_count: 1, isWarning: true, warningMsg: 'High OOM Risk (Memory at 89% of limit)', age: '3d' },
            { namespace: 'default', pod_name: 'postgres-db-primary-0', ready: '1/1', status: 'Running', memory_pct: 64, restart_count: 0, age: '22d' },
            { namespace: 'default', pod_name: 'redis-cache-master-0', ready: '1/1', status: 'Running', memory_pct: 32, restart_count: 0, age: '22d' },
            { namespace: 'default', pod_name: 'frontend-web-7bc9a', ready: '3/3', status: 'Running', memory_pct: 38, restart_count: 0, age: '1d' },
            { namespace: 'default', pod_name: 'auth-service-v2-8d4e', ready: '2/2', status: 'Running', memory_pct: 45, restart_count: 0, age: '4d' }
          ];

          const failingWorkloads = (cluster.issues || []).map((issue) => ({
            namespace: issue.namespace || 'default',
            pod_name: issue.pod_name || 'workload',
            ready: '0/1',
            status: issue.status || 'CrashLoopBackOff',
            memory_pct: (issue.status || '').includes('OOM') ? 98 : 78,
            restart_count: issue.restart_count || 12,
            isCrash: true,
            age: '4m',
            issueRef: issue
          }));

          const healthyWorkloads = (cluster.workloads && cluster.workloads.length > 0)
            ? cluster.workloads
            : (cluster.is_mock !== false ? baseHealthyWorkloads : []);

          const allWorkloads = [...failingWorkloads, ...healthyWorkloads];
          const filteredWorkloads = allWorkloads.filter((w) => {
            if (!workloadSearch.trim()) return true;
            const q = workloadSearch.toLowerCase();
            return w.pod_name.toLowerCase().includes(q) || w.namespace.toLowerCase().includes(q) || w.status.toLowerCase().includes(q);
          });

          return (
            <div>
              {/* Segmented View Switcher & Search Bar */}
              <div style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: '16px',
                flexWrap: 'wrap',
                gap: '12px',
                background: 'rgba(15, 23, 42, 0.6)',
                padding: '10px 14px',
                borderRadius: '10px',
                border: '1px solid rgba(255,255,255,0.06)'
              }}>
                {/* Segmented Switcher */}
                <div style={{ display: 'flex', background: 'rgba(0,0,0,0.5)', padding: '3px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.08)' }}>
                  <button
                    onClick={() => setWorkloadView('failing')}
                    style={{
                      padding: '5px 12px',
                      fontSize: '0.78rem',
                      fontWeight: 600,
                      border: 'none',
                      borderRadius: '6px',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '6px',
                      background: workloadView === 'failing' ? 'linear-gradient(135deg, #EF4444, #DC2626)' : 'transparent',
                      color: workloadView === 'failing' ? '#FFFFFF' : 'var(--text-muted)'
                    }}
                  >
                    <AlertTriangle size={13} />
                    <span>Failing Pods ({failingWorkloads.length})</span>
                  </button>

                  <button
                    onClick={() => setWorkloadView('all')}
                    style={{
                      padding: '5px 12px',
                      fontSize: '0.78rem',
                      fontWeight: 600,
                      border: 'none',
                      borderRadius: '6px',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '6px',
                      background: workloadView === 'all' ? 'linear-gradient(135deg, #10B981, #059669)' : 'transparent',
                      color: workloadView === 'all' ? '#FFFFFF' : 'var(--text-muted)'
                    }}
                  >
                    <Layers size={13} />
                    <span>All Fleet Workloads ({allWorkloads.length})</span>
                  </button>
                </div>

                {/* Search Workloads Input (when in 'all' view) */}
                {workloadView === 'all' && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', background: 'rgba(0,0,0,0.4)', padding: '4px 10px', borderRadius: '6px', border: '1px solid var(--border-color)' }}>
                    <Search size={14} color="var(--text-muted)" />
                    <input
                      type="text"
                      value={workloadSearch}
                      onChange={(e) => setWorkloadSearch(e.target.value)}
                      placeholder="Search pod or namespace..."
                      style={{ background: 'transparent', border: 'none', outline: 'none', color: '#FFFFFF', fontSize: '0.8rem', width: '180px' }}
                    />
                  </div>
                )}
              </div>

              {/* VIEW 1: FAILING ONLY */}
              {workloadView === 'failing' && (
                <div>
                  {cluster.issues && cluster.issues.length > 0 ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                      {cluster.issues.map((issue, idx) => {
                        const issueRemediation = classifyRemediationAction(issue);
                        const baseName = issue.pod_name.split('-')[0];
                        let fixCmd = issue.kubectl_fix_cmd;
                        if (!fixCmd) {
                          fixCmd = `kubectl rollout restart deployment/${baseName} -n ${issue.namespace}`;
                          if (issueRemediation.action === 'scale_memory') {
                            fixCmd = `kubectl set resources deployment/${baseName} -n ${issue.namespace} --limits=memory=1024Mi --requests=memory=512Mi && kubectl rollout restart deployment/${baseName} -n ${issue.namespace}`;
                          } else if (issueRemediation.action === 'rollback') {
                            fixCmd = `kubectl rollout undo deployment/${baseName} -n ${issue.namespace}`;
                          } else if (issueRemediation.action === 'clear_finalizers') {
                            fixCmd = `kubectl patch pod ${issue.pod_name} -n ${issue.namespace} -p '{"metadata":{"finalizers":null}}'`;
                          } else if (issueRemediation.action === 'coredns_reload') {
                            fixCmd = `kubectl rollout restart deployment/coredns -n kube-system`;
                          }
                        }

                        return (
                          <div key={idx} style={{
                            background: 'rgba(17, 23, 38, 0.9)',
                            border: '1px solid var(--border-color)',
                            borderRadius: '12px',
                            padding: '20px'
                          }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '12px' }}>
                              <div>
                                <span style={{ color: '#EF4444', fontWeight: 700, fontSize: '1.05rem', display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                                  <AlertTriangle size={18} />
                                  {issue.status}
                                </span>
                                <span style={{ marginLeft: '10px', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                                  in namespace <em>{issue.namespace}</em> • Restarts: {issue.restart_count}
                                </span>
                                <div style={{ fontWeight: 600, color: '#F8FAFC', marginTop: '4px', fontSize: '1rem' }}>
                                  {issue.pod_name}
                                </div>
                              </div>
                              <button 
                                className="btn btn-primary" 
                                onClick={() => handleSelfHeal(issue.pod_name, issue.namespace, issueRemediation.action)} 
                                style={{ background: issueRemediation.badgeColor, boxShadow: issueRemediation.boxShadow, fontSize: '0.8rem' }}
                                title={issueRemediation.description}
                              >
                                <Zap size={14} />
                                <span>{issueRemediation.label}</span>
                              </button>
                            </div>

                            {/* AI Root Cause Box */}
                            <div style={{
                              background: 'linear-gradient(135deg, rgba(59, 130, 246, 0.1), rgba(139, 92, 246, 0.1))',
                              border: '1px solid rgba(59, 130, 246, 0.25)',
                              borderRadius: '8px',
                              padding: '14px',
                              marginTop: '12px'
                            }}>
                              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
                                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem', color: '#60A5FA', fontWeight: 600 }}>
                                  <Bot size={18} color="var(--accent-cyan)" />
                                  AI Root-Cause Diagnosis & SRE Action:
                                </div>
                                {issue.ai_provider && (
                                  <span style={{
                                    fontSize: '0.72rem',
                                    fontWeight: 600,
                                    background: 'rgba(99, 102, 241, 0.2)',
                                    border: '1px solid rgba(99, 102, 241, 0.4)',
                                    color: '#A5B4FC',
                                    padding: '2px 8px',
                                    borderRadius: '12px',
                                  }}>
                                    ✨ {issue.ai_provider}
                                  </span>
                                )}
                              </div>

                              {issue.auto_heal_throttled && (
                                <div style={{
                                  background: 'rgba(245, 158, 11, 0.14)',
                                  border: '1px solid rgba(245, 158, 11, 0.4)',
                                  borderRadius: '6px',
                                  padding: '6px 10px',
                                  marginBottom: '8px',
                                  fontSize: '0.76rem',
                                  color: '#FBBF24',
                                  fontWeight: 600,
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '6px'
                                }}>
                                  <AlertTriangle size={13} color="#F59E0B" />
                                  <span>Auto-Heal Cooldown Active: Pod escalated to SRE after repeated crashes within 10m</span>
                                </div>
                              )}

                              {issue.root_cause ? (
                                <div style={{ marginBottom: '10px', fontSize: '0.85rem', lineHeight: '1.45' }}>
                                  <div style={{ color: '#E2E8F0', marginBottom: '4px' }}>
                                    <strong style={{ color: '#93C5FD' }}>Root Cause:</strong> {issue.root_cause}
                                  </div>
                                  {issue.suggested_action && (
                                    <div style={{ color: '#CBD5E1' }}>
                                      <strong style={{ color: '#86EFAC' }}>Action:</strong> {issue.suggested_action}
                                    </div>
                                  )}
                                  {issue.blast_radius && issue.blast_radius.length > 0 && (
                                    <div style={{ marginTop: '4px', fontSize: '0.78rem', color: '#F87171' }}>
                                      ⚠️ <strong>Blast Radius:</strong> {Array.isArray(issue.blast_radius) ? issue.blast_radius.join(', ') : issue.blast_radius}
                                    </div>
                                  )}
                                </div>
                              ) : (
                                <p style={{ fontSize: '0.85rem', color: 'var(--text-primary)', marginBottom: '10px' }}>
                                  {issue.message || "Container exceeded memory allocation during runtime. Heap memory limits reached."}
                                </p>
                              )}

                              {/* Container Crash Logs Tail Viewer */}
                              {issue.log_tail && (
                                <details style={{ marginBottom: '10px', background: 'rgba(0,0,0,0.5)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '6px', overflow: 'hidden' }}>
                                  <summary style={{ padding: '7px 10px', cursor: 'pointer', fontSize: '0.78rem', color: '#F59E0B', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '6px', userSelect: 'none' }}>
                                    📋 Live Container Crash Logs ({issue.container_name || 'container'} stdout/stderr tail)
                                  </summary>
                                  <div style={{ padding: '8px 10px', background: '#070A13', borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                                    <pre style={{ margin: 0, fontSize: '0.75rem', fontFamily: 'monospace', color: '#F87171', maxHeight: '160px', overflowY: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all', lineHeight: '1.3' }}>
                                      {issue.log_tail}
                                    </pre>
                                  </div>
                                </details>
                              )}

                              {/* Recent Pod Events */}
                              {issue.recent_events && issue.recent_events.length > 0 && (
                                <details style={{ marginBottom: '10px', background: 'rgba(0,0,0,0.35)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: '6px', overflow: 'hidden' }}>
                                  <summary style={{ padding: '6px 10px', cursor: 'pointer', fontSize: '0.76rem', color: '#94A3B8', fontWeight: 500, display: 'flex', alignItems: 'center', gap: '6px', userSelect: 'none' }}>
                                    ⏱️ Recent Pod Events ({issue.recent_events.length})
                                  </summary>
                                  <div style={{ padding: '8px 10px', background: '#070A13', borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                                    <ul style={{ margin: 0, paddingLeft: '16px', fontSize: '0.74rem', color: '#CBD5E1', lineHeight: '1.4' }}>
                                      {issue.recent_events.map((evt, eIdx) => (
                                        <li key={eIdx}>{evt}</li>
                                      ))}
                                    </ul>
                                  </div>
                                </details>
                              )}

                              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: 'rgba(0,0,0,0.6)', padding: '10px 14px', borderRadius: '6px' }}>
                                <code style={{ fontSize: '0.82rem', color: '#A7F3D0', fontFamily: 'monospace' }}>
                                  {fixCmd}
                                </code>
                                <button 
                                  className="btn btn-secondary" 
                                  onClick={() => handleCopyCmd(fixCmd, idx)}
                                  style={{ padding: '4px 10px', fontSize: '0.75rem' }}
                                >
                                  {copiedCmd === idx ? <Check size={14} color="#10B981" /> : <Copy size={14} />}
                                  <span>{copiedCmd === idx ? "Copied!" : "Copy 1-Liner"}</span>
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div style={{ textAlign: 'center', padding: '40px 20px', background: 'rgba(16, 185, 129, 0.05)', border: '1px dashed rgba(16, 185, 129, 0.3)', borderRadius: '12px' }}>
                      <CheckCircle2 size={36} color="#10B981" style={{ margin: '0 auto 10px' }} />
                      <p style={{ fontSize: '1.1rem', color: '#10B981', fontWeight: 600 }}>🎉 Zero pod crashes or errors detected!</p>
                      <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: '4px' }}>All running pods in this cluster are healthy with green SLO availability.</p>
                      <button
                        className="btn btn-secondary"
                        onClick={() => setWorkloadView('all')}
                        style={{ marginTop: '16px', display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '0.82rem', borderColor: '#10B981', color: '#A7F3D0' }}
                      >
                        <Layers size={14} />
                        <span>Inspect All Running Workloads ({allWorkloads.length})</span>
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* VIEW 2: ALL FLEET WORKLOADS TABLE */}
              {workloadView === 'all' && (
                <div style={{ overflowX: 'auto', border: '1px solid var(--border-color)', borderRadius: '10px', background: '#0B0F1D' }}>
                  <table className="data-table" style={{ margin: 0 }}>
                    <thead>
                      <tr>
                        <th>Namespace</th>
                        <th>Workload / Deployment</th>
                        <th>Ready</th>
                        <th>Status</th>
                        <th>Memory Usage</th>
                        <th>Restarts</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredWorkloads.map((w, idx) => (
                        <tr key={idx} style={{ background: w.isCrash ? 'rgba(239, 68, 68, 0.08)' : (w.isWarning ? 'rgba(245, 158, 11, 0.08)' : 'transparent') }}>
                          <td style={{ fontSize: '0.82rem', color: 'var(--accent-cyan)', fontFamily: 'monospace', fontWeight: 600 }}>
                            {w.namespace}
                          </td>
                          <td style={{ fontWeight: 600, color: '#F8FAFC', fontSize: '0.84rem' }}>
                            {w.pod_name}
                            {w.isWarning && (
                              <div style={{ fontSize: '0.72rem', color: '#FBBF24', display: 'flex', alignItems: 'center', gap: '4px', marginTop: '2px' }}>
                                <AlertTriangle size={11} />
                                <span>{w.warningMsg}</span>
                              </div>
                            )}
                          </td>
                          <td style={{ fontSize: '0.82rem', fontFamily: 'monospace' }}>
                            <span style={{ color: w.ready.startsWith('0') ? '#EF4444' : '#34D399', fontWeight: 600 }}>{w.ready}</span>
                          </td>
                          <td>
                            {w.isCrash ? (
                              <span className="badge badge-critical" style={{ fontSize: '0.72rem' }}>🔴 {w.status}</span>
                            ) : w.isWarning ? (
                              <span className="badge badge-warning" style={{ fontSize: '0.72rem', background: 'rgba(245, 158, 11, 0.2)', color: '#FBBF24', border: '1px solid #F59E0B' }}>
                                🟡 Pre-Crash Warning
                              </span>
                            ) : (
                              <span className="badge badge-healthy" style={{ fontSize: '0.72rem' }}>🟢 Running</span>
                            )}
                          </td>
                          <td>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                              <div style={{ width: '60px', height: '6px', background: 'rgba(255,255,255,0.1)', borderRadius: '3px', overflow: 'hidden' }}>
                                <div style={{
                                  width: `${w.memory_pct}%`,
                                  height: '100%',
                                  background: w.memory_pct > 85 ? '#EF4444' : (w.memory_pct > 70 ? '#F59E0B' : '#10B981')
                                }} />
                              </div>
                              <span style={{ fontSize: '0.75rem', fontFamily: 'monospace', color: w.memory_pct > 85 ? '#F87171' : 'var(--text-muted)' }}>
                                {w.memory_pct}%
                              </span>
                            </div>
                          </td>
                          <td style={{ fontSize: '0.8rem', fontFamily: 'monospace', color: w.restart_count > 0 ? '#FBBF24' : 'var(--text-muted)' }}>
                            {w.restart_count}
                          </td>
                          <td>
                            {w.isCrash ? (
                              <button
                                className="btn btn-primary"
                                onClick={() => handleSelfHeal(w.pod_name, w.namespace, 'restart')}
                                style={{ padding: '3px 8px', fontSize: '0.72rem', background: 'linear-gradient(135deg, #EF4444, #10B981)' }}
                              >
                                <Zap size={11} />
                                <span>Heal</span>
                              </button>
                            ) : w.isWarning ? (
                              <button
                                className="btn btn-secondary"
                                onClick={() => handleCopyCmd(`kubectl set resources deployment/${w.pod_name.split('-')[0]} -n ${w.namespace} --limits=memory=2Gi`, idx)}
                                style={{ padding: '3px 8px', fontSize: '0.72rem', borderColor: '#F59E0B', color: '#FBBF24' }}
                                title="Scale memory limit"
                              >
                                <PlusCircle size={11} />
                                <span>Scale Limit</span>
                              </button>
                            ) : (
                              <span style={{ fontSize: '0.75rem', color: '#34D399', display: 'flex', alignItems: 'center', gap: '3px' }}>
                                <Check size={12} />
                                <span>Optimal</span>
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        })()}

        {/* Tab Content: Events Timeline */}
        {activeTab === 'events' && (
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
                  <td style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{ev.timestamp}</td>
                  <td><span className="badge badge-warning">{ev.type}</span></td>
                  <td style={{ color: '#EF4444', fontWeight: 700 }}>{ev.reason}</td>
                  <td style={{ fontWeight: 600 }}>{ev.object}</td>
                  <td style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>{ev.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {/* Tab Content: Nodes */}
        {activeTab === 'nodes' && (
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
              {cluster.nodes.map((node, idx) => (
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
        )}

        {/* Tab Content: Namespaces Usage */}
        {activeTab === 'namespaces' && (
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
              {cluster.namespaces && cluster.namespaces.map((ns, idx) => (
                <tr key={idx}>
                  <td style={{ fontWeight: 600 }}>{ns.namespace}</td>
                  <td>{ns.pod_count} pods</td>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <Cpu size={14} color="var(--accent-blue)" />
                      <span>{ns.cpu_usage_cores} cores / {ns.cpu_request_cores} requested</span>
                    </div>
                  </td>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <HardDrive size={14} color="var(--accent-purple)" />
                      <span>{ns.memory_usage_mb} MB / {ns.memory_request_mb} MB</span>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {/* Tab Content: Security & Agent Token Registry */}
        {activeTab === 'security' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <div style={{
              background: 'rgba(15, 23, 42, 0.8)',
              border: '1px solid rgba(6, 182, 212, 0.3)',
              borderRadius: '12px',
              padding: '20px'
            }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <Shield size={22} color="var(--accent-cyan)" />
                  <div>
                    <h3 style={{ fontSize: '1.1rem', margin: 0 }}>Cluster Cryptographic Agent Authentication</h3>
                    <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
                      Cryptographic SHA-256 token isolation ensures telemetry is only accepted for this specific cluster ID ({cluster.cluster_id}).
                    </p>
                  </div>
                </div>
                <button
                  className="btn btn-secondary"
                  onClick={handleRotateToken}
                  disabled={rotatingToken}
                  style={{ fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '6px' }}
                >
                  <RefreshCw size={14} className={rotatingToken ? 'spin' : ''} />
                  <span>{rotatingToken ? 'Rotating...' : 'Rotate Token'}</span>
                </button>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '14px', marginTop: '16px' }}>
                <div style={{ background: 'rgba(0,0,0,0.4)', padding: '12px 16px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Token Prefix:</span>
                  <div style={{ fontSize: '0.95rem', fontWeight: 600, color: '#38BDF8', marginTop: '4px', fontFamily: 'monospace' }}>
                    {tokenInfo ? tokenInfo.token_prefix : (cluster.token_prefix || 'zq_live_••••••••')}
                  </div>
                </div>

                <div style={{ background: 'rgba(0,0,0,0.4)', padding: '12px 16px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Token Status:</span>
                  <div style={{ fontSize: '0.95rem', fontWeight: 600, color: '#4ADE80', marginTop: '4px', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <Lock size={14} />
                    <span>Active & Cryptographically Isolated</span>
                  </div>
                </div>
              </div>

              {freshToken && (
                <div style={{
                  marginTop: '16px',
                  padding: '14px',
                  borderRadius: '8px',
                  background: 'rgba(34, 197, 94, 0.1)',
                  border: '1px solid rgba(34, 197, 94, 0.4)'
                }}>
                  <div style={{ fontSize: '0.82rem', fontWeight: 700, color: '#4ADE80', marginBottom: '6px' }}>
                    🔑 Newly Issued Plaintext Token (Copy now — not stored in plaintext):
                  </div>
                  <div style={{
                    background: 'rgba(0,0,0,0.6)',
                    padding: '8px 12px',
                    borderRadius: '6px',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    fontFamily: 'monospace',
                    fontSize: '0.85rem',
                    color: '#FDE047'
                  }}>
                    <span>{freshToken}</span>
                    <button
                      className="btn btn-secondary"
                      onClick={() => {
                        navigator.clipboard.writeText(freshToken);
                        setCopiedToken(true);
                        setTimeout(() => setCopiedToken(false), 2000);
                      }}
                      style={{ padding: '3px 8px', fontSize: '0.75rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                    >
                      {copiedToken ? <Check size={12} color="#4ADE80" /> : <Copy size={12} />}
                      <span>{copiedToken ? 'Copied' : 'Copy Token'}</span>
                    </button>
                  </div>
                </div>
              )}

              {/* Agent Command Snippet */}
              <div style={{ marginTop: '18px' }}>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', textTransform: 'uppercase', marginBottom: '6px' }}>
                  Run Outbound Agent with this Cluster:
                </div>
                <div style={{
                  background: 'rgba(0,0,0,0.6)',
                  padding: '10px 14px',
                  borderRadius: '8px',
                  border: '1px solid var(--border-color)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  fontFamily: 'monospace',
                  fontSize: '0.8rem',
                  color: '#38BDF8'
                }}>
                  <span>python3 agent.py --cluster "{cluster.name}" --interval 10</span>
                  <button
                    className="btn btn-secondary"
                    onClick={() => handleCopyCmd(`python3 agent.py --cluster "${cluster.name}" --interval 10`, 'agent_run_cmd')}
                    style={{ padding: '3px 8px', fontSize: '0.75rem' }}
                  >
                    {copiedCmd === 'agent_run_cmd' ? <Check size={12} color="#4ADE80" /> : <Copy size={12} />}
                    <span>{copiedCmd === 'agent_run_cmd' ? 'Copied' : 'Copy'}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function getFallbackEvents() {
  return [];
}
