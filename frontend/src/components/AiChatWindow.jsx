import React, { useState, useEffect, useRef } from 'react';
import { Bot, Send, Trash2, X, Minimize2, Maximize2, Sparkles, Check, Copy, Terminal, Shield, Cpu, RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function AiChatWindow({
  clusters = [],
  triggerToast,
  onOpenTerminal,
  onOpenReport
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [isMinimized, setIsMinimized] = useState(false);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [copiedCode, setCopiedCode] = useState(null);
  const [aiProviderLabel, setAiProviderLabel] = useState('Built-in SRE Engine');

  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      content: "👋 Hello! I am your **Autonomous SRE Copilot**.\n\nI have real-time telemetry visibility across your Kubernetes fleet. Ask me about **pod crashes, root-cause fixes, FinOps cost leaks, or SLA compliance**.",
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const messagesEndRef = useRef(null);

  // Fetch configured AI provider
  useEffect(() => {
    fetch('/api/v1/settings/ai-config')
      .then(res => res.json())
      .then(data => {
        if (data && data.enabled && data.api_key_configured) {
          setAiProviderLabel(`Enterprise AI (${data.model_name || 'gpt-4o'})`);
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

    try {
      const res = await fetch('/api/v1/copilot/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          messages: newMessages.map(m => ({ role: m.role, content: m.content })),
          fleet_context: {
            total_clusters: totalClusters,
            total_pods: totalPods,
            crashing_pods: crashingPods,
            clusters_summary: clustersSummary
          }
        })
      });

      if (res.ok) {
        const data = await res.json();
        soundFx.playAiActivate();
        setMessages(prev => [
          ...prev,
          {
            role: 'assistant',
            content: data.content,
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
    const parts = content.split(/(```[\s\S]*?```)/g);

    return parts.map((part, pIdx) => {
      if (part.startsWith('```')) {
        const cleanCode = part.replace(/^```[a-z]*\n?/i, '').replace(/\n?```$/, '').trim();
        const codeId = `${msgIdx}-${pIdx}`;
        return (
          <div key={pIdx} style={{
            background: 'rgba(0, 0, 0, 0.7)',
            border: '1px solid rgba(139, 92, 246, 0.3)',
            borderRadius: '8px',
            margin: '10px 0',
            overflow: 'hidden'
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
                <Terminal size={12} color="#A78BFA" /> bash command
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
          </div>
        );
      }

      // Format bold and line breaks for normal text
      const lines = part.split('\n');
      return (
        <div key={pIdx} style={{ lineHeight: '1.55' }}>
          {lines.map((line, lIdx) => {
            const formattedLine = line.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
            return (
              <span key={lIdx}>
                <span dangerouslySetInnerHTML={{ __html: formattedLine }} />
                {lIdx < lines.length - 1 && <br />}
              </span>
            );
          })}
        </div>
      );
    });
  };

  return (
    <>
      {/* Floating Trigger Button (Bottom Right) */}
      {!isOpen && (
        <button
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
                boxShadow: '0 0 10px rgba(139, 92, 246, 0.4)'
              }}>
                <Bot size={18} color="#FFFFFF" />
              </div>
              <div>
                <div style={{ fontSize: '0.92rem', fontWeight: 700, color: '#FFFFFF', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  ZELQORA SRE Copilot
                  <span style={{ fontSize: '0.68rem', padding: '2px 6px', borderRadius: '4px', background: 'rgba(16, 185, 129, 0.15)', color: '#34D399', border: '1px solid rgba(16, 185, 129, 0.3)' }}>
                    LIVE
                  </span>
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                  {aiProviderLabel}
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              {!isMinimized && (
                <button
                  onClick={clearChat}
                  title="Clear conversation"
                  style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: '6px' }}
                >
                  <Trash2 size={15} />
                </button>
              )}
              <button
                onClick={() => setIsMinimized(!isMinimized)}
                title={isMinimized ? "Maximize" : "Minimize"}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: '6px' }}
              >
                {isMinimized ? <Maximize2 size={15} /> : <Minimize2 size={15} />}
              </button>
              <button
                onClick={() => setIsOpen(false)}
                title="Close"
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px', borderRadius: '6px' }}
              >
                <X size={16} />
              </button>
            </div>
          </div>

          {/* Conversation History Area */}
          {!isMinimized && (
            <>
              <div style={{
                flex: 1,
                overflowY: 'auto',
                padding: '16px',
                display: 'flex',
                flexDirection: 'column',
                gap: '14px'
              }}>
                {messages.map((m, idx) => (
                  <div
                    key={idx}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: m.role === 'user' ? 'flex-end' : 'flex-start',
                      maxWidth: '100%'
                    }}
                  >
                    <div style={{
                      maxWidth: '88%',
                      padding: '12px 16px',
                      borderRadius: m.role === 'user' ? '16px 16px 4px 16px' : '16px 16px 16px 4px',
                      background: m.role === 'user' 
                        ? 'linear-gradient(135deg, #7C3AED, #4F46E5)' 
                        : 'rgba(30, 41, 59, 0.85)',
                      border: `1px solid ${m.role === 'user' ? 'rgba(139, 92, 246, 0.5)' : 'rgba(255, 255, 255, 0.08)'}`,
                      color: '#F8FAFC',
                      fontSize: '0.86rem',
                      boxShadow: '0 4px 12px rgba(0, 0, 0, 0.2)'
                    }}>
                      {renderMessageContent(m.content, idx)}
                    </div>
                    <span style={{ fontSize: '0.68rem', color: 'var(--text-muted)', marginTop: '4px', padding: '0 4px' }}>
                      {m.timestamp}
                    </span>
                  </div>
                ))}

                {loading && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '10px 14px', background: 'rgba(30, 41, 59, 0.6)', borderRadius: '12px', width: 'fit-content', border: '1px solid rgba(255, 255, 255, 0.06)' }}>
                    <RefreshCw size={14} className="spin" color="#A78BFA" />
                    <span style={{ fontSize: '0.8rem', color: '#A78BFA' }}>Analyzing fleet telemetry...</span>
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>

              {/* Quick Starter Prompts (if chat is fresh) */}
              {messages.length <= 2 && (
                <div style={{ padding: '0 16px 10px 16px', display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  {[
                    "🚨 Any crashing pods?",
                    "💰 FinOps cost waste?",
                    "📊 Executive SLA status",
                    "⚡ Fix Exit 137 OOM"
                  ].map((p, idx) => (
                    <button
                      key={idx}
                      onClick={() => handleSend(p.replace(/^[^\s]+\s/, ''))}
                      style={{
                        background: 'rgba(139, 92, 246, 0.12)',
                        border: '1px solid rgba(139, 92, 246, 0.3)',
                        borderRadius: '12px',
                        padding: '4px 10px',
                        fontSize: '0.74rem',
                        color: '#C084FC',
                        cursor: 'pointer'
                      }}
                    >
                      {p}
                    </button>
                  ))}
                </div>
              )}

              {/* Input Footer */}
              <form
                onSubmit={(e) => { e.preventDefault(); handleSend(); }}
                style={{
                  padding: '12px 16px',
                  background: 'rgba(0, 0, 0, 0.35)',
                  borderTop: '1px solid rgba(255, 255, 255, 0.06)',
                  display: 'flex',
                  gap: '8px',
                  alignItems: 'center'
                }}
              >
                <input
                  type="text"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Ask SRE Copilot (e.g. diagnose pod, cost waste)..."
                  disabled={loading}
                  style={{
                    flex: 1,
                    padding: '10px 14px',
                    background: '#0B1120',
                    border: '1px solid rgba(139, 92, 246, 0.35)',
                    borderRadius: '10px',
                    color: '#FFFFFF',
                    fontSize: '0.85rem',
                    outline: 'none'
                  }}
                />

                <button
                  type="submit"
                  disabled={!input.trim() || loading}
                  style={{
                    padding: '10px 14px',
                    background: input.trim() ? 'linear-gradient(135deg, #8B5CF6, #06B6D4)' : 'rgba(255, 255, 255, 0.1)',
                    border: 'none',
                    borderRadius: '10px',
                    color: '#FFFFFF',
                    cursor: input.trim() ? 'pointer' : 'default',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    transition: 'all 0.2s ease'
                  }}
                >
                  <Send size={16} />
                </button>
              </form>
            </>
          )}
        </div>
      )}
    </>
  );
}
