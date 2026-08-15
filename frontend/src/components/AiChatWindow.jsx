import React, { useState, useEffect, useRef } from 'react';
import { Bot, Send, Trash2, X, Minimize2, Maximize2, Sparkles, Check, Copy, Terminal, Shield, Cpu, RefreshCw, Zap } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { isWebGPUSupported, streamWebLlmChat, DEFAULT_WEBGPU_MODEL } from '../services/webLlmService';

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
  
  // WebGPU Neural Engine States
  const [useWebLlm, setUseWebLlm] = useState(false);
  const [webLlmProgress, setWebLlmProgress] = useState(null);
  const [webGpuAvailable, setWebGpuAvailable] = useState(false);

  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      content: "👋 Hello! I am your **ZELQORA SRE Copilot**.\n\nI have real-time telemetry visibility across your Kubernetes fleet. Ask me about **pod crashes, root-cause fixes, FinOps cost leaks, or SLA compliance**.",
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const messagesEndRef = useRef(null);

  useEffect(() => {
    setWebGpuAvailable(isWebGPUSupported());
  }, []);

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
  }, [messages, isOpen, isMinimized, loading, webLlmProgress]);

  const handleToggleWebLlm = () => {
    soundFx.playClick();
    if (!webGpuAvailable) {
      if (triggerToast) triggerToast("WebGPU is not enabled in this browser. Using Built-in SRE Engine.", "warning");
      return;
    }
    const nextState = !useWebLlm;
    setUseWebLlm(nextState);
    if (nextState) {
      if (triggerToast) triggerToast("⚡ Activated In-Browser WebGPU Neural AI (100% Client-Side)", "success");
    } else {
      if (triggerToast) triggerToast("Switched to Built-in SRE Engine", "info");
    }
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

    // 1. IN-BROWSER WEBGPU NEURAL ENGINE PATH
    if (useWebLlm && webGpuAvailable) {
      try {
        // Create an empty assistant bubble for live streaming tokens
        const assistantPlaceholder = {
          role: 'assistant',
          content: '',
          provider: 'In-Browser WebGPU Neural AI',
          model: 'SmolLM2 (Local)',
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        };
        setMessages(prev => [...prev, assistantPlaceholder]);

        await streamWebLlmChat({
          messages: newMessages.map(m => ({ role: m.role, content: m.content })),
          fleetContext: fleetCtx,
          onProgress: (prog) => {
            setWebLlmProgress(prog);
          },
          onTokenChunk: (fullTextSoFar) => {
            setWebLlmProgress(null);
            setMessages(prev => {
              const updated = [...prev];
              updated[updated.length - 1] = {
                ...updated[updated.length - 1],
                content: fullTextSoFar
              };
              return updated;
            });
          }
        });
        soundFx.playAiActivate();
      } catch (err) {
        console.warn("WebLLM generation error, falling back to server:", err);
        // Fallback to backend chat
        await executeBackendChat(newMessages, fleetCtx);
      } finally {
        setWebLlmProgress(null);
        setLoading(false);
      }
      return;
    }

    // 2. SERVER BACKEND SRE & ENTERPRISE AI PATH
    await executeBackendChat(newMessages, fleetCtx);
  };

  const executeBackendChat = async (currentMessages, fleetCtx) => {
    try {
      const res = await fetch('/api/v1/copilot/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          messages: currentMessages.map(m => ({ role: m.role, content: m.content })),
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
    if (!content) return null;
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
          width: isMinimized ? '340px' : '460px',
          height: isMinimized ? '58px' : '640px',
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
            padding: '12px 18px',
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
                  {useWebLlm ? '⚡ In-Browser Neural AI (WebGPU)' : aiProviderLabel}
                </div>
              </div>
            </div>

            {/* Header Actions */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              {/* WebGPU Toggle Button */}
              {webGpuAvailable && (
                <button
                  onClick={handleToggleWebLlm}
                  title={useWebLlm ? "Switch to Built-in SRE Engine" : "Switch to In-Browser WebGPU Neural AI"}
                  style={{
                    background: useWebLlm ? 'rgba(16, 185, 129, 0.2)' : 'rgba(255, 255, 255, 0.06)',
                    border: `1px solid ${useWebLlm ? '#10B981' : 'rgba(255, 255, 255, 0.1)'}`,
                    color: useWebLlm ? '#34D399' : 'var(--text-muted)',
                    borderRadius: '6px',
                    padding: '4px 8px',
                    fontSize: '0.68rem',
                    fontWeight: 700,
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px'
                  }}
                >
                  <Zap size={11} />
                  <span>{useWebLlm ? "WebGPU ON" : "WebGPU"}</span>
                </button>
              )}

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
                {/* WebGPU Loading Progress Banner */}
                {webLlmProgress && (
                  <div style={{
                    background: 'rgba(139, 92, 246, 0.15)',
                    border: '1px solid rgba(139, 92, 246, 0.4)',
                    borderRadius: '10px',
                    padding: '10px 14px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '6px'
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: '#C084FC', fontWeight: 600 }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                        <RefreshCw size={12} className="animate-spin" />
                        {webLlmProgress.text}
                      </span>
                      <span>{webLlmProgress.progress}%</span>
                    </div>
                    <div style={{ width: '100%', height: '4px', background: 'rgba(255,255,255,0.1)', borderRadius: '2px', overflow: 'hidden' }}>
                      <div style={{
                        width: `${webLlmProgress.progress}%`,
                        height: '100%',
                        background: 'linear-gradient(90deg, #8B5CF6, #06B6D4)',
                        transition: 'width 0.3s ease'
                      }} />
                    </div>
                  </div>
                )}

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

                {/* Loading indicator when waiting for backend response */}
                {loading && !webLlmProgress && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 12px', background: 'rgba(30, 41, 59, 0.5)', borderRadius: '10px', width: 'fit-content' }}>
                    <div style={{ display: 'flex', gap: '4px' }}>
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#8B5CF6', animation: 'pulse 1s infinite' }} />
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#06B6D4', animation: 'pulse 1s infinite 0.2s' }} />
                      <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#10B981', animation: 'pulse 1s infinite 0.4s' }} />
                    </div>
                    <span style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                      {useWebLlm ? "WebGPU Neural Brain reasoning..." : "SRE Copilot analyzing..."}
                    </span>
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>

              {/* Starter Prompt Chips (only if chat is fresh) */}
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
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                  placeholder={useWebLlm ? "Ask WebGPU Neural Brain anything..." : "Ask SRE Copilot (e.g. Exit 137, FinOps)..."}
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
