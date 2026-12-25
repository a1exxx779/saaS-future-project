import React, { useState, useEffect, useRef } from 'react';
import { apiFetch } from '../api/client';
import { Bot, Send, Trash2, X, Minimize2, Maximize2, Check, Copy, Terminal, RefreshCw, Zap, ShieldAlert, CheckCircle2, XCircle } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { clustersFailing } from '../utils/proposedFix';
import { formatAiProviderLabel } from '../utils/aiProviders';
import ProposedFixNotes from './ProposedFixNotes';

/** What happened to an approved fix. A demo cluster has no agent, so there it is only simulated. */
const sentMessage = (result) => {
  if (result?.status === 'PENDING_APPROVAL') return 'Sent for approval. It waits on the Approvals page.';
  return result?.verification_state === 'SIMULATED' ? 'Approved. This is a demo cluster, so the fix was simulated.' : 'Approved. The fix was sent.';
};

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

export const COPILOT_BUTTON_ID = 'copilot-button';

/**
 * @param {{
 *   clusters?: Array<object>,
 *   triggerToast?: (...args: any[]) => any,
 *   view: 'closed' | 'open' | 'minimized',
 *   onViewChange: (view: 'closed' | 'open' | 'minimized') => void,
 * }} props The button that opens it is in the header, where it covers nothing.
 */
export default function AiChatWindow({
  clusters = [],
  triggerToast,
  view,
  onViewChange,
}) {
  const isOpen = view !== 'closed';
  const isMinimized = view === 'minimized';
  const windowRef = useRef(null);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [copiedCode, setCopiedCode] = useState(null);
  const [aiProviderLabel, setAiProviderLabel] = useState('Built-in answers');
  const [actionDecisions, setActionDecisions] = useState({});

  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      content: "I can see what your clusters last reported. Ask me why a pod fails, how to fix it, or what is idle.",
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const messagesEndRef = useRef(null);

  // Which AI answers: asked each time the window opens
  useEffect(() => {
    if (!isOpen) return;
    apiFetch('/api/v1/settings/ai-config')
      .then(res => res.json())
      .then(data => {
        if (data && data.enabled && (data.api_key_configured || data.provider === 'ollama' || data.ready)) {
          setAiProviderLabel(formatAiProviderLabel(data.provider, data.model_name));
        } else {
          setAiProviderLabel('Built-in answers');
        }
      })
      .catch(() => {});
  }, [isOpen]);

  useEffect(() => {
    if (isOpen && !isMinimized) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isOpen, isMinimized, loading]);

  // The button is far from the window in the page, so the keyboard follows: in when it opens, back when it closes.
  useEffect(() => {
    if (isOpen) windowRef.current?.focus();
  }, [isOpen]);

  const close = () => {
    soundFx.playClick();
    onViewChange('closed');
    document.getElementById(COPILOT_BUTTON_ID)?.focus();
  };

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

    // The server reads the fleet itself, failing pods included; it uses this only for an organization without clusters.
    const totalClusters = clusters.length;
    const totalPods = clusters.reduce((s, c) => s + (c.total_pods || 0), 0);
    const clustersSummary = clusters.map(c => `${c.name} (${c.overall_status})`).join(', ');

    const fleetCtx = {
      total_clusters: totalClusters,
      total_pods: totalPods,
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
          content: `The copilot couldn’t be reached (${e.message}). Try again.`,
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
    if (triggerToast) triggerToast("Command copied.", "success");
    setTimeout(() => setCopiedCode(null), 2000);
  };

  const handleApproveRemediation = async (codeText, codeId) => {
    soundFx.playClick();
    setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'EXECUTING' } }));

    const { namespace, targetName, action } = parseRemediationCommand(codeText);

    // Find the cluster that runs this workload. Guessing (e.g. the first cluster) could change the wrong one.
    let clusterId = null;
    let several = false;
    if (targetName && action) {
      try {
        const failing = await clustersFailing(targetName, namespace);
        several = failing.length > 1;
        if (failing.length === 1) clusterId = failing[0];
        else if (!several && clusters.length === 1) clusterId = clusters[0].cluster_id || clusters[0].id;
      } catch (err) {
        const reason = `Nothing was sent: couldn't check which cluster runs ${targetName}. ${err.message}`;
        setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'FAILED', error: reason } }));
        if (triggerToast) triggerToast(reason, "error");
        return;
      }
    }

    if (!targetName || !action || !clusterId) {
      const reason = !targetName
        ? "Could not determine target workload from command."
        : !action
          ? "ZELQORA can't run this command as a fix. Copy it and run it yourself."
          : several
            ? `${targetName} is failing in more than one cluster. Use the Heal button on the one you mean.`
            : `Couldn't tell which cluster runs ${targetName}. Use the Heal button on that cluster instead.`;
      setActionDecisions(prev => ({ ...prev, [codeId]: { status: 'FAILED', error: reason } }));
      if (triggerToast) triggerToast(reason, "error");
      return;
    }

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
    if (triggerToast) triggerToast("Dismissed. Nothing was changed.", "info");
  };

  const clearChat = () => {
    soundFx.playClick();
    setMessages([
      {
        role: 'assistant',
        content: "The conversation was cleared.",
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
            background: 'rgba(var(--rgb-black), 0.7)',
            border: isApproved 
              ? '1px solid var(--color-emerald-500)' 
              : isDismissed 
                ? '1px solid rgba(var(--rgb-slate-500), 0.3)' 
                : isK8sAction 
                  ? '1px solid rgba(var(--rgb-violet-500), 0.5)' 
                  : '1px solid rgba(var(--rgb-violet-500), 0.3)',
            borderRadius: 'var(--radius-sm)',
            margin: '12px 0',
            overflow: 'hidden',
          }}>
            <div style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              padding: '6px 12px',
              background: 'rgba(var(--rgb-white), 0.05)',
              borderBottom: '1px solid rgba(var(--rgb-white), 0.05)',
              fontSize: 'var(--text-2xs)',
              color: 'var(--text-muted)'
            }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <Terminal size={12} color="var(--color-violet-400)" /> {isK8sAction ? 'Proposed K8s Remediation' : 'bash command'}
              </span>
              <button
                onClick={() => handleCopy(cleanCode, codeId)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: copiedCode === codeId ? 'var(--color-emerald-400)' : 'var(--color-violet-400)',
                  fontSize: 'var(--text-2xs)',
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
              fontFamily: 'var(--font-mono)',
              fontSize: 'var(--text-xs)',
              color: 'var(--color-emerald-200)',
              overflowX: 'auto',
              whiteSpace: 'pre-wrap'
            }}>
              <code>{cleanCode}</code>
            </pre>

            {/* Human-in-the-Loop Action Review Card */}
            {isK8sAction && (
              <div style={{
                background: isApproved 
                  ? 'rgba(var(--rgb-emerald-500), 0.12)' 
                  : isDismissed 
                    ? 'rgba(var(--rgb-slate-500), 0.08)' 
                    : 'rgba(var(--rgb-violet-500), 0.15)',
                borderTop: '1px solid rgba(var(--rgb-white), 0.08)',
                padding: '10px 14px',
                display: 'flex',
                flexDirection: 'column',
                gap: '8px'
              }}>
                {isApproved ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-emerald-400)', fontSize: 'var(--text-xs)', fontWeight: 600 }}>
                    <CheckCircle2 size={15} color="var(--color-emerald-500)" />
                    <span>{sentMessage(currentDecision?.result)}</span>
                  </div>
                ) : isFailed ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-red-400)', fontSize: 'var(--text-xs)', fontWeight: 600 }}>
                    <XCircle size={15} color="var(--color-red-500)" />
                    <span>{currentDecision?.error || 'Remediation failed.'}</span>
                  </div>
                ) : isDismissed ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-muted)', fontSize: 'var(--text-2xs)' }}>
                    <XCircle size={14} color="var(--color-slate-400)" />
                    <span>Dismissed. Nothing was changed.</span>
                  </div>
                ) : (
                  <>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-2xs)', color: 'var(--color-violet-400)', fontWeight: 700 }}>
                        <ShieldAlert size={14} color="var(--accent-cyan)" />
                        <span>Proposed fix: nothing happens until you approve it</span>
                      </div>
                    </div>
                    {(() => {
                      const { namespace: ns, targetName: target, action: proposed } = parseRemediationCommand(cleanCode);
                      return <ProposedFixNotes target={target} namespace={ns} action={proposed} />;
                    })()}

                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '2px' }}>
                      <button
                        className="btn"
                        onClick={() => handleApproveRemediation(cleanCode, codeId)}
                        disabled={isExecuting}
                        style={{
                          flex: 1,
                          padding: '6px 12px',
                          fontSize: 'var(--text-xs)',
                          fontWeight: 700,
                          background: 'var(--accent)',
                          color: 'var(--on-accent)',
                          border: 'none',
                          borderRadius: 'var(--radius-sm)',
                          cursor: isExecuting ? 'not-allowed' : 'pointer',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: '6px',
                        }}
                      >
                        {isExecuting ? <RefreshCw size={13} className="spin" /> : <Zap size={13} />}
                        <span>{isExecuting ? 'Sending the fix…' : 'Approve and send the fix'}</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleDismissRemediation(codeId)}
                        disabled={isExecuting}
                        style={{
                          padding: '6px 12px',
                          fontSize: 'var(--text-2xs)',
                          color: 'var(--text-muted)',
                          background: 'rgba(var(--rgb-white), 0.05)',
                          border: '1px solid rgba(var(--rgb-white), 0.1)',
                          borderRadius: 'var(--radius-sm)',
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
                  background: 'rgba(var(--rgb-violet-500), 0.18)',
                  padding: '1px 5px',
                  borderRadius: 'var(--radius-sm)',
                  fontFamily: 'var(--font-mono)',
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
      {/* The chat window */}
      {isOpen && (
        <div ref={windowRef} role="region" aria-label="Copilot" tabIndex={-1} className={`copilot-window ${isMinimized ? 'is-minimized' : ''}`}>
          {/* Header */}
          <div style={{
            padding: '14px 18px',
            background: 'rgba(var(--rgb-violet-500), 0.18)',
            borderBottom: '1px solid rgba(var(--rgb-violet-500), 0.25)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            userSelect: 'none'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <div style={{
                width: '32px',
                height: '32px',
                borderRadius: 'var(--radius-sm)',
                background: 'var(--selected-soft)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}>
                <Bot size={18} color="var(--color-white)" />
              </div>
              <div>
                <div style={{ fontSize: 'var(--text-sm)', fontWeight: 700, color: 'var(--color-white)', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  Copilot
                </div>
                <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--color-emerald-400)', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '4px' }}>
                  <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-emerald-400)' }} />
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
                  style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: 'var(--radius-sm)' }}
                >
                  <Trash2 size={15} />
                </button>
              )}

              <button
                onClick={() => { soundFx.playClick(); onViewChange(isMinimized ? 'open' : 'minimized'); }}
                title={isMinimized ? "Maximize" : "Minimize"}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: 'var(--radius-sm)' }}
              >
                {isMinimized ? <Maximize2 size={15} /> : <Minimize2 size={15} />}
              </button>

              <button
                onClick={close}
                title="Close chat"
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: 'var(--radius-sm)' }}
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
                      borderRadius: 'var(--radius-sm)',
                      background: msg.role === 'user' 
                        ? 'rgba(var(--rgb-violet-500), 0.28)' 
                        : 'rgba(var(--rgb-slate-800), 0.85)',
                      border: msg.role === 'user' 
                        ? '1px solid rgba(var(--rgb-white), 0.2)' 
                        : '1px solid rgba(var(--rgb-white), 0.08)',
                      color: 'var(--color-white)',
                      fontSize: 'var(--text-sm)'
                    }}>
                      {renderMessageContent(msg.content, idx)}
                    </div>
                    <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', margin: '0 4px' }}>
                      {msg.timestamp} {msg.provider && `• ${msg.provider}`}
                    </span>
                  </div>
                ))}

                {/* Loading indicator */}
                {loading && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 12px', background: 'rgba(var(--rgb-slate-800), 0.5)', borderRadius: 'var(--radius-sm)', width: 'fit-content' }}>
                    <div style={{ display: 'flex', gap: '4px' }}>
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-violet-500)', animation: 'pulse 1s infinite' }} />
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-cyan-500)', animation: 'pulse 1s infinite 0.2s' }} />
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-emerald-500)', animation: 'pulse 1s infinite 0.4s' }} />
                    </div>
                    <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>
                      Thinking…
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
                    "What is idle and costs money?",
                    "kubectl cheat sheet"
                  ].map((chip, i) => (
                    <button
                      key={i}
                      onClick={() => handleSend(chip)}
                      style={{
                        background: 'rgba(var(--rgb-violet-500), 0.12)',
                        border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
                        borderRadius: 'var(--radius-lg)',
                        padding: '4px 10px',
                        color: 'var(--color-purple-400)',
                        fontSize: 'var(--text-2xs)',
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
                background: 'rgba(var(--rgb-slate-900), 0.85)',
                borderTop: '1px solid rgba(var(--rgb-white), 0.08)',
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
                  placeholder="Ask about your clusters"
                  disabled={loading}
                  style={{
                    flex: 1,
                    background: 'var(--color-ink-700)',
                    border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
                    borderRadius: 'var(--radius-sm)',
                    padding: '10px 14px',
                    color: 'var(--color-white)',
                    fontSize: 'var(--text-xs)',
                    outline: 'none'
                  }}
                />
                <button
                  onClick={() => handleSend()}
                  disabled={!input.trim() || loading}
                  style={{
                    background: input.trim() && !loading ? 'var(--accent)' : 'rgba(var(--rgb-white), 0.1)',
                    border: 'none',
                    borderRadius: 'var(--radius-sm)',
                    padding: '10px 14px',
                    color: input.trim() && !loading ? 'var(--on-accent)' : 'var(--text-secondary)',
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
