import React, { useState, useEffect, useRef } from 'react';
import { apiFetch } from '../api/client';
import { Bot, Send, Trash2, X, Minimize2, Maximize2, Check, Copy, Terminal, RefreshCw, Zap, ShieldAlert, CheckCircle2, XCircle } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { inferDeploymentName } from '../utils/deploymentName';
import RestartImpactNote from './RestartImpactNote';
import FixPlanNote from './FixPlanNote';

/** Namespace, target workload and remediation action named in a proposed kubectl command. */
function parseRemediationCommand(codeText) {
  const nsMatch = codeText.match(/-n\s+([a-zA-Z0-9_-]+)/);
  const deployMatch = codeText.match(/deployment\/([a-zA-Z0-9_-]+)/) || codeText.match(/pod\/([a-zA-Z0-9_-]+)/) || codeText.match(/pod\s+([a-zA-Z0-9_-]+)/);
  let action = null; // a command ZELQORA can't run as a fix (describe, logs, apply...) maps to no action
  if (codeText.includes('set resources') || codeText.includes('limits=memory')) action = 'scale_memory';
  else if (codeText.includes('rollout undo')) action = 'rollback';
  else if (codeText.includes('finalizers')) action = 'clear_finalizers';
  else if (codeText.includes('delete pod')) action = 'delete';
  else if (codeText.includes('rollout restart')) action = codeText.includes('deployment/coredns -n kube-system') ? 'coredns_reload' : 'restart';
  return {
    namespace: nsMatch ? nsMatch[1] : 'default',
    targetName: deployMatch ? deployMatch[1] : null,
    action,
  };
}

/** The open issue (and its cluster) that a command targets, matched by namespace and pod or deployment name. */
function findIssueForTarget(clusters, targetName, namespace) {
  if (!targetName) return null;
  for (const cluster of clusters || []) {
    const issue = (cluster.issues || []).find(
      (i) => i.namespace === namespace && (i.pod_name === targetName || inferDeploymentName(i.pod_name) === targetName),
    );
    if (issue) return { cluster, issue };
  }
  return null;
}

export default function AiChatWindow({
  clusters = [],
  triggerToast,
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [isMinimized, setIsMinimized] = useState(false);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [copiedCode, setCopiedCode] = useState(null);
  const [aiProviderLabel, setAiProviderLabel] = useState('Built-in SRE Engine');
  const [actionDecisions, setActionDecisions] = useState({});

  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      content: "👋 Hello! I am your **ZELQORA SRE Copilot**.\n\nI have real-time telemetry visibility across your Kubernetes fleet. Ask me about **pod crashes, root-cause fixes, FinOps cost leaks, or incident history**.",
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const messagesEndRef = useRef(null);

  // Fetch configured AI provider
  useEffect(() => {
    apiFetch('/api/v1/settings/ai-config')
      .then(res => res.json())
      .then(data => {
        if (data && data.enabled && (data.api_key_configured || data.provider === 'ollama' || data.ready)) {
          const provName = data.provider === 'groq'
            ? '⚡ Groq (Llama 3.3 70B)'
            : data.provider === 'ollama'
              ? `🦙 Local Ollama (${data.model_name || 'llama3.2'})`
              : `Enterprise AI (${data.model_name || 'gpt-4o'})`;
          setAiProviderLabel(provName);
        } else {
          setAiProviderLabel('Built-in SRE Engine');
        }
      })
      .catch(() => {});
  }, [isOpen]);

  useEffect(() => {
    if (isOpen && !isMinimized) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isOpen, isMinimized, loading]);

  const handleSend = async (textToSend) => {
    const text = textToSend || input;
    if (!text || !text.trim() || loading) return;

    soundFx.playClick();

    const userMsg = {
      role: 'user',
      content: text.trim(),
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    const newMessages = [...messages, userMsg];
    setMessages(newMessages);
    setInput('');
    setLoading(true);

    // Compute live fleet context
    const totalClusters = clusters.length;
    const totalPods = clusters.reduce((s, c) => s + (c.total_pods || 0), 0);
    const crashingPods = clusters.flatMap(c => 
      (c.issues || []).map(i => ({ pod_name: i.pod_name || i.pod, namespace: i.namespace || 'default', status: i.status || 'Error' }))
    );
    const clustersSummary = clusters.map(c => `${c.name} (${c.overall_status})`).join(', ');

    const fleetCtx = {
      total_clusters: totalClusters,
      total_pods: totalPods,
      crashing_pods: crashingPods,
      clusters_summary: clustersSummary
    };

    try {
      const outboundMessages = newMessages
        .filter((m) => (m.role === 'user' || m.role === 'assistant') && String(m.content || '').trim().length > 0)
        .slice(-20)
        .map((m) => ({ role: m.role, content: String(m.content).slice(0, 8000) }));

      const res = await apiFetch('/api/v1/copilot/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          messages: outboundMessages,
          fleet_context: fleetCtx
        })
      });

      if (res.ok) {
        const data = await res.json();
        soundFx.playAiActivate();
        setMessages(prev => [
          ...prev,
          {
            role: 'assistant',
            content: String(data.content || '').trim() || 'No response content returned by AI provider.',
            provider: data.provider,
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
          }
        ]);
      } else {
        throw new Error(`HTTP ${res.status}`);
      }
    } catch (e) {
      setMessages(prev => [
        ...prev,
        {
          role: 'assistant',
          content: `⚠️ Unable to connect to Copilot backend (${e.message}). All clusters remain monitored in offline mode.`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        }
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = (codeText, id) => {
    soundFx.playClick();
    navigator.clipboard.writeText(codeText);
    setCopiedCode(id);
    if (triggerToast) triggerToast("Command copied to clipboard!", "success");
    setTimeout(() => setCopiedCode(null), 2000);
  };

  const handleApproveRemediation = async (codeText, codeId) => {
    soundFx.playClick();
    setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'EXECUTING' } }));

    const { namespace, targetName, action } = parseRemediationCommand(codeText);

    // Find the cluster that runs this workload. Guessing (e.g. the first cluster) could change the wrong one.
    const matchingCluster = targetName
      ? (findIssueForTarget(clusters, targetName, namespace)?.cluster || (clusters.length === 1 ? clusters[0] : null))
      : null;

    if (!targetName || !action || !matchingCluster) {
      const reason = !targetName
        ? "Could not determine target workload from command."
        : !action
          ? "ZELQORA can't run this command as a fix. Copy it and run it yourself."
          : `Couldn't tell which cluster runs ${targetName}. Use the Heal button on that cluster instead.`;
      setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'FAILED', error: reason } }));
      if (triggerToast) triggerToast(reason, "error");
      return;
    }

    const clusterId = matchingCluster.cluster_id || matchingCluster.id;

    try {
      const res = await apiFetch(`/api/v1/clusters/${clusterId}/self-heal?pod_name=${encodeURIComponent(targetName)}&namespace=${encodeURIComponent(namespace)}&action=${encodeURIComponent(action)}`, {
        method: 'POST'
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || ['BLOCKED_BY_POLICY', 'THROTTLED', 'ERROR', 'MANUAL_REQUIRED'].includes(data?.status)) {
        const errMsg = data?.detail || data?.message || data?.policy_reason || `Remediation rejected (HTTP ${res.status})`;
        setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'FAILED', error: errMsg, result: data } }));
        if (triggerToast) triggerToast(errMsg, "error");
        return;
      }
      soundFx.playHealSweep();
      setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'APPROVED', result: data } }));
      if (triggerToast) {
        const impactNote = data?.restart_impact?.summary ? ` ${data.restart_impact.summary}` : '';
        const msg = data?.status === 'PENDING_APPROVAL'
          ? `Remediation queued for approval on ${targetName}.${impactNote}`
          : data?.verification_state === 'SIMULATED'
            ? `Demo cluster: fix simulated for ${targetName}.`
            : `Fix sent to the agent for ${targetName}. The cluster view shows whether it worked.${impactNote}`;
        triggerToast(msg, "success");
      }
    } catch {
      const errMsg = "Network error while contacting backend for remediation.";
      setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'FAILED', error: errMsg } }));
      if (triggerToast) triggerToast(errMsg, "error");
    }
  };

  const handleDismissRemediation = (codeId) => {
    soundFx.playClick();
    setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'DISMISSED' } }));
    if (triggerToast) triggerToast("Action proposal dismissed. Zero changes made to cluster.", "info");
  };

  const clearChat = () => {
    soundFx.playClick();
    setMessages([
      {
        role: 'assistant',
        content: "🧹 Conversation history cleared. Ready for your next Kubernetes SRE question!",
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      }
    ]);
  };

  // Helper to render markdown-like bold, lists, and bash code blocks
  const renderMessageContent = (content, msgIdx) => {
    if (!content) return null;
    const parts = content.split(/(```[\s\S]*?```)/g);

    return parts.map((part, pIdx) => {
      if (part.startsWith('```')) {
        const cleanCode = part.replace(/^```[a-z]*\n?/i, '').replace(/\n?```$/, '').trim();
        const codeId = `${msgIdx}-${pIdx}`;
        // Only commands that map to an action the agent can run get an Approve card; others are copy-only.
        const isK8sAction = cleanCode.includes('kubectl') && parseRemediationCommand(cleanCode).action !== null;

        const currentDecision = actionDecisions[codeId];
        const isExecuting = currentDecision?.status === 'EXECUTING';
        const isApproved = currentDecision?.status === 'APPROVED';
        const isDismissed = currentDecision?.status === 'DISMISSED';
        const isFailed = currentDecision?.status === 'FAILED';

        return (
          <div key={pIdx} style={{
            background: 'rgba(0, 0, 0, 0.7)',
            border: isApproved 
              ? '1px solid #10B981' 
              : isDismissed 
                ? '1px solid rgba(100, 116, 139, 0.3)' 
                : isK8sAction 
                  ? '1px solid rgba(139, 92, 246, 0.5)' 
                  : '1px solid rgba(139, 92, 246, 0.3)',
            borderRadius: '10px',
            margin: '12px 0',
            overflow: 'hidden',
            boxShadow: isK8sAction && !isApproved && !isDismissed ? '0 0 15px rgba(139, 92, 246, 0.2)' : 'none'
          }}>
            <div style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              padding: '6px 12px',
              background: 'rgba(255, 255, 255, 0.05)',
              borderBottom: '1px solid rgba(255, 255, 255, 0.05)',
              fontSize: '0.72rem',
              color: 'var(--text-muted)'
            }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <Terminal size={12} color="#A78BFA" /> {isK8sAction ? '⚡ Proposed K8s Remediation' : 'bash command'}
              </span>
              <button
                onClick={() => handleCopy(cleanCode, codeId)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: copiedCode === codeId ? '#34D399' : '#A78BFA',
                  fontSize: '0.72rem',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '4px'
                }}
              >
                {copiedCode === codeId ? <Check size={12} /> : <Copy size={12} />}
                <span>{copiedCode === codeId ? 'Copied' : 'Copy'}</span>
              </button>
            </div>
            <pre style={{
              margin: 0,
              padding: '10px 12px',
              fontFamily: 'monospace',
              fontSize: '0.8rem',
              color: '#A7F3D0',
              overflowX: 'auto',
              whiteSpace: 'pre-wrap'
            }}>
              <code>{cleanCode}</code>
            </pre>

            {/* Human-in-the-Loop Action Review Card */}
            {isK8sAction && (
              <div style={{
                background: isApproved 
                  ? 'rgba(16, 185, 129, 0.12)' 
                  : isDismissed 
                    ? 'rgba(100, 116, 139, 0.08)' 
                    : 'linear-gradient(135deg, rgba(139, 92, 246, 0.15), rgba(6, 182, 212, 0.12))',
                borderTop: '1px solid rgba(255, 255, 255, 0.08)',
                padding: '10px 14px',
                display: 'flex',
                flexDirection: 'column',
                gap: '8px'
              }}>
                {isApproved ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#34D399', fontSize: '0.78rem', fontWeight: 600 }}>
                    <CheckCircle2 size={15} color="#10B981" />
                    <span>✅ Authorized by Engineer • Remediation dispatched!</span>
                  </div>
                ) : isFailed ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#F87171', fontSize: '0.78rem', fontWeight: 600 }}>
                    <XCircle size={15} color="#EF4444" />
                    <span>{currentDecision?.error || 'Remediation failed.'}</span>
                  </div>
                ) : isDismissed ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-muted)', fontSize: '0.76rem' }}>
                    <XCircle size={14} color="#94A3B8" />
                    <span>🚫 Action Dismissed • Zero changes dispatched to cluster infrastructure.</span>
                  </div>
                ) : (
                  <>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.76rem', color: '#A78BFA', fontWeight: 700 }}>
                        <ShieldAlert size={14} color="var(--accent-cyan)" />
                        <span>AI Action Proposal (Awaiting Your Authorization)</span>
                      </div>
                    </div>
                    {(() => {
                      const { namespace: ns, targetName: target, action: proposed } = parseRemediationCommand(cleanCode);
                      const issue = findIssueForTarget(clusters, target, ns)?.issue;
                      // Say so when this proposal differs from ZELQORA's own diagnosis of the pod.
                      const differs = issue?.fix_plan && issue.fix_plan.action !== proposed;
                      return (
                        <>
                          {differs && <FixPlanNote plan={issue.fix_plan} />}
                          <RestartImpactNote impact={proposed ? issue?.restart_impact : null} />
                        </>
                      );
                    })()}

                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '2px' }}>
                      <button
                        className="btn"
                        onClick={() => handleApproveRemediation(cleanCode, codeId)}
                        disabled={isExecuting}
                        style={{
                          flex: 1,
                          padding: '6px 12px',
                          fontSize: '0.78rem',
                          fontWeight: 700,
                          background: 'linear-gradient(135deg, #10B981, #059669)',
                          color: '#FFFFFF',
                          border: 'none',
                          borderRadius: '6px',
                          cursor: isExecuting ? 'not-allowed' : 'pointer',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: '6px',
                          boxShadow: '0 0 12px rgba(16, 185, 129, 0.3)'
                        }}
                      >
                        {isExecuting ? <RefreshCw size={13} className="spin" /> : <Zap size={13} />}
                        <span>{isExecuting ? 'Dispatching Fix...' : '✓ Approve & 1-Click Self-Heal'}</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleDismissRemediation(codeId)}
                        disabled={isExecuting}
                        style={{
                          padding: '6px 12px',
                          fontSize: '0.76rem',
                          color: 'var(--text-muted)',
                          background: 'rgba(255, 255, 255, 0.05)',
                          border: '1px solid rgba(255, 255, 255, 0.1)',
                          borderRadius: '6px',
                          cursor: 'pointer',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '4px'
                        }}
                      >
                        <X size={13} />
                        <span>Dismiss</span>
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        );
      }

      // Safe React inline markdown renderer (zero dangerouslySetInnerHTML / XSS risk)
      const renderInlineTokens = (lineText) => {
        const tokens = lineText.split(/(\*\*.*?\*\*|`[^`]+`)/g);
        return tokens.map((tok, tIdx) => {
          if (tok.startsWith('**') && tok.endsWith('**') && tok.length > 4) {
            return <strong key={tIdx}>{tok.slice(2, -2)}</strong>;
          }
          if (tok.startsWith('`') && tok.endsWith('`') && tok.length > 2) {
            return (
              <code
                key={tIdx}
                style={{
                  background: 'rgba(139, 92, 246, 0.18)',
                  padding: '1px 5px',
                  borderRadius: '4px',
                  fontFamily: 'monospace',
                  fontSize: '0.82em',
                }}
              >
                {tok.slice(1, -1)}
              </code>
            );
          }
          return <React.Fragment key={tIdx}>{tok}</React.Fragment>;
        });
      };

      const lines = part.split('\n');
      return (
        <div key={pIdx} style={{ lineHeight: '1.55' }}>
          {lines.map((line, lIdx) => (
            <span key={lIdx}>
              <span>{renderInlineTokens(line)}</span>
              {lIdx < lines.length - 1 && <br />}
            </span>
          ))}
        </div>
      );
    });
  };

  return (
    <>
      {/* Floating Trigger Button (Bottom Right) */}
      {!isOpen && (
        <button
          id="ai-copilot-fab"
          onClick={() => {
            soundFx.playClick();
            setIsOpen(true);
            setIsMinimized(false);
          }}
          style={{
            position: 'fixed',
            bottom: '24px',
            right: '28px',
            zIndex: 600,
            background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)',
            color: '#FFFFFF',
            border: '1px solid rgba(255, 255, 255, 0.2)',
            borderRadius: '30px',
            padding: '12px 20px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
            fontWeight: 700,
            fontSize: '0.9rem',
            boxShadow: '0 10px 30px rgba(139, 92, 246, 0.45)',
            cursor: 'pointer',
            transition: 'all 0.2s ease',
            transform: 'scale(1)'
          }}
        >
          <div style={{ position: 'relative' }}>
            <Bot size={20} />
            <span style={{
              position: 'absolute',
              top: '-2px',
              right: '-2px',
              width: '8px',
              height: '8px',
              borderRadius: '50%',
              background: '#10B981',
              boxShadow: '0 0 6px #10B981'
            }} />
          </div>
          <span>AI SRE Copilot</span>
        </button>
      )}

      {/* Interactive Chat Window */}
      {isOpen && (
        <div style={{
          position: 'fixed',
          bottom: '24px',
          right: '28px',
          width: isMinimized ? '340px' : '440px',
          height: isMinimized ? '58px' : '620px',
          maxHeight: 'calc(100vh - 48px)',
          maxWidth: 'calc(100vw - 40px)',
          zIndex: 600,
          background: 'rgba(15, 23, 42, 0.96)',
          backdropFilter: 'blur(20px)',
          border: '1px solid rgba(139, 92, 246, 0.35)',
          borderRadius: '18px',
          boxShadow: '0 25px 60px rgba(0, 0, 0, 0.7), 0 0 30px rgba(139, 92, 246, 0.15)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          transition: 'all 0.25s cubic-bezier(0.16, 1, 0.3, 1)'
        }}>
          {/* Header */}
          <div style={{
            padding: '14px 18px',
            background: 'linear-gradient(135deg, rgba(139, 92, 246, 0.18), rgba(6, 182, 212, 0.12))',
            borderBottom: '1px solid rgba(139, 92, 246, 0.25)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            userSelect: 'none'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <div style={{
                width: '32px',
                height: '32px',
                borderRadius: '8px',
                background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                boxShadow: '0 0 12px rgba(139, 92, 246, 0.4)'
              }}>
                <Bot size={18} color="#FFFFFF" />
              </div>
              <div>
                <div style={{ fontSize: '0.88rem', fontWeight: 800, color: '#FFFFFF', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  ZELQORA SRE COPILOT
                </div>
                <div style={{ fontSize: '0.68rem', color: '#34D399', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '4px' }}>
                  <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#34D399' }} />
                  {aiProviderLabel}
                </div>
              </div>
            </div>

            {/* Header Actions */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              {!isMinimized && (
                <button
                  onClick={clearChat}
                  title="Clear history"
                  style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: '4px' }}
                >
                  <Trash2 size={15} />
                </button>
              )}

              <button
                onClick={() => { soundFx.playClick(); setIsMinimized(!isMinimized); }}
                title={isMinimized ? "Maximize" : "Minimize"}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: '4px' }}
              >
                {isMinimized ? <Maximize2 size={15} /> : <Minimize2 size={15} />}
              </button>

              <button
                onClick={() => { soundFx.playClick(); setIsOpen(false); }}
                title="Close chat"
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: '4px' }}
              >
                <X size={16} />
              </button>
            </div>
          </div>

          {/* Chat Body */}
          {!isMinimized && (
            <>
              <div style={{
                flex: 1,
                padding: '16px',
                overflowY: 'auto',
                display: 'flex',
                flexDirection: 'column',
                gap: '14px'
              }}>
                {messages.map((msg, idx) => (
                  <div
                    key={idx}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: msg.role === 'user' ? 'flex-end' : 'flex-start',
                      gap: '4px'
                    }}
                  >
                    <div style={{
                      maxWidth: '90%',
                      padding: '12px 14px',
                      borderRadius: msg.role === 'user' ? '14px 14px 2px 14px' : '14px 14px 14px 2px',
                      background: msg.role === 'user' 
                        ? 'linear-gradient(135deg, #3B82F6, #8B5CF6)' 
                        : 'rgba(30, 41, 59, 0.85)',
                      border: msg.role === 'user' 
                        ? '1px solid rgba(255,255,255,0.2)' 
                        : '1px solid rgba(255,255,255,0.08)',
                      color: '#FFFFFF',
                      fontSize: '0.84rem',
                      boxShadow: msg.role === 'user' 
                        ? '0 4px 14px rgba(59, 130, 246, 0.3)' 
                        : '0 4px 14px rgba(0, 0, 0, 0.3)'
                    }}>
                      {renderMessageContent(msg.content, idx)}
                    </div>
                    <span style={{ fontSize: '0.66rem', color: 'var(--text-muted)', margin: '0 4px' }}>
                      {msg.timestamp} {msg.provider && `• ${msg.provider}`}
                    </span>
                  </div>
                ))}

                {/* Loading indicator */}
                {loading && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 12px', background: 'rgba(30, 41, 59, 0.5)', borderRadius: '10px', width: 'fit-content' }}>
                    <div style={{ display: 'flex', gap: '4px' }}>
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#8B5CF6', animation: 'pulse 1s infinite' }} />
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#06B6D4', animation: 'pulse 1s infinite 0.2s' }} />
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#10B981', animation: 'pulse 1s infinite 0.4s' }} />
                    </div>
                    <span style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                      SRE Copilot analyzing...
                    </span>
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>

              {/* Starter Prompt Chips */}
              {messages.length <= 1 && (
                <div style={{ padding: '0 16px 8px 16px', display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                  {[
                    "Are any pods failing?",
                    "How to fix Exit Code 137?",
                    "Show FinOps cost waste",
                    "kubectl cheat sheet"
                  ].map((chip, i) => (
                    <button
                      key={i}
                      onClick={() => handleSend(chip)}
                      style={{
                        background: 'rgba(139, 92, 246, 0.12)',
                        border: '1px solid rgba(139, 92, 246, 0.3)',
                        borderRadius: '12px',
                        padding: '4px 10px',
                        color: '#C084FC',
                        fontSize: '0.72rem',
                        cursor: 'pointer'
                      }}
                    >
                      {chip}
                    </button>
                  ))}
                </div>
              )}

              {/* Input Footer */}
              <div style={{
                padding: '12px 16px',
                background: 'rgba(15, 23, 42, 0.85)',
                borderTop: '1px solid rgba(255, 255, 255, 0.08)',
                display: 'flex',
                gap: '8px',
                alignItems: 'center'
              }}>
                <input
                  type="text"
                  maxLength={8000}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                  placeholder="Ask SRE Copilot (e.g. Exit 137, FinOps, scale pods)..."
                  disabled={loading}
                  style={{
                    flex: 1,
                    background: '#0B1120',
                    border: '1px solid rgba(139, 92, 246, 0.3)',
                    borderRadius: '10px',
                    padding: '10px 14px',
                    color: '#FFFFFF',
                    fontSize: '0.82rem',
                    outline: 'none'
                  }}
                />
                <button
                  onClick={() => handleSend()}
                  disabled={!input.trim() || loading}
                  style={{
                    background: input.trim() && !loading ? 'linear-gradient(135deg, #8B5CF6, #06B6D4)' : 'rgba(255, 255, 255, 0.1)',
                    border: 'none',
                    borderRadius: '10px',
                    padding: '10px 14px',
                    color: '#FFFFFF',
                    cursor: input.trim() && !loading ? 'pointer' : 'not-allowed',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center'
                  }}
                >
                  <Send size={16} />
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </>
  );
}
