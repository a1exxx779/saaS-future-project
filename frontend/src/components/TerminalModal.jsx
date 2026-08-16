import React, { useState, useRef, useEffect } from 'react';
import { Terminal, X, Play, RefreshCw, Copy, Check, Zap, Globe, Shield, Trash2, ArrowUpRight } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function TerminalModal({ clusters = [], onClose }) {
  const [mode, setMode] = useState('REST_CLI'); // 'REST_CLI' (Pattern A) or 'WS_STREAM' (Pattern B)
  const [history, setHistory] = useState([
    { type: 'system', text: 'ZELQORA Hybrid SRE Cloud Shell [Version 2.0.0-DualEngine]' },
    { type: 'system', text: 'Pattern A (Fast REST CLI) + Pattern B (WebSocket Streaming) Active.' },
    { type: 'system', text: 'Type "help", "kubectl get pods", or click a quick diagnostic pill below.\n' }
  ]);
  const [inputVal, setInputVal] = useState('');
  const [commandHistory, setCommandHistory] = useState([]);
  const [historyIdx, setHistoryIdx] = useState(-1);
  const [isExecuting, setIsExecuting] = useState(false);
  const [wsStatus, setWsStatus] = useState('disconnected'); // 'connected', 'connecting', 'disconnected'
  const [copied, setCopied] = useState(false);

  const bottomRef = useRef(null);
  const inputRef = useRef(null);
  const wsRef = useRef(null);

  useEffect(() => {
    if (bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [history]);

  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.focus();
    }
  }, [mode]);

  // Handle WebSocket Lifecycle for Mode B
  useEffect(() => {
    if (mode === 'WS_STREAM') {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${protocol}//${window.location.host}/api/v1/terminal/ws`;
      setWsStatus('connecting');

      try {
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          setWsStatus('connected');
          soundFx.playToggle();
        };

        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);
            if (data.type === 'clear') {
              setHistory([]);
            } else {
              setHistory((prev) => [...prev, {
                type: data.type || (data.exit_code === 0 ? 'output' : 'error'),
                text: data.text || JSON.stringify(data),
                exit_code: data.exit_code
              }]);
            }
          } catch {
            setHistory((prev) => [...prev, { type: 'output', text: event.data }]);
          }
        };

        ws.onerror = () => {
          setWsStatus('disconnected');
        };

        ws.onclose = () => {
          setWsStatus('disconnected');
        };

        return () => {
          if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
            ws.close();
          }
        };
      } catch {
        setWsStatus('disconnected');
      }
    } else {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      setWsStatus('disconnected');
    }
  }, [mode]);

  const handleCommand = async (cmd) => {
    const trimmed = cmd.trim();
    if (!trimmed) return;

    soundFx.playClick();
    const promptLine = { type: 'prompt', text: `zelqora@fleet-sre [${mode === 'REST_CLI' ? 'REST' : 'WS'}]:~$ ${trimmed}` };
    setHistory((prev) => [...prev, promptLine]);
    setCommandHistory((prev) => [...prev, trimmed]);
    setHistoryIdx(-1);
    setInputVal('');

    if (trimmed === 'clear') {
      setHistory([]);
      return;
    }

    // Pattern B (WebSocket Streaming Mode)
    if (mode === 'WS_STREAM' && wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ command: trimmed }));
      return;
    }

    // Pattern A (Fast Dynamic REST CLI Execution)
    setIsExecuting(true);
    try {
      const res = await fetch('/api/v1/terminal/exec', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          command: trimmed,
          cluster_id: clusters[0]?.id || undefined
        })
      });

      const data = await res.json();
      if (res.ok) {
        if (!data.is_safe) {
          setHistory((prev) => [...prev, {
            type: 'error',
            text: data.stderr || 'Command blocked by security policy.',
            timing: `${data.execution_ms}ms`
          }]);
        } else if (data.exit_code === 0) {
          setHistory((prev) => [...prev, {
            type: 'output',
            text: data.stdout || '(Command executed successfully with no output)',
            timing: `${data.execution_ms}ms`
          }]);
        } else {
          setHistory((prev) => [...prev, {
            type: 'error',
            text: data.stderr || data.stdout || `Process exited with code ${data.exit_code}`,
            timing: `${data.execution_ms}ms`
          }]);
        }
      } else {
        setHistory((prev) => [...prev, {
          type: 'error',
          text: `HTTP ${res.status}: Failed to dispatch terminal command.`
        }]);
      }
    } catch (err) {
      setHistory((prev) => [...prev, {
        type: 'error',
        text: `Network Error: ${err.message || 'Unable to reach backend terminal runner.'}`
      }]);
    } finally {
      setIsExecuting(false);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter') {
      handleCommand(inputVal);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (commandHistory.length > 0) {
        const nextIdx = historyIdx === -1 ? commandHistory.length - 1 : Math.max(0, historyIdx - 1);
        setHistoryIdx(nextIdx);
        setInputVal(commandHistory[nextIdx]);
      }
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (historyIdx !== -1) {
        const nextIdx = historyIdx + 1;
        if (nextIdx < commandHistory.length) {
          setHistoryIdx(nextIdx);
          setInputVal(commandHistory[nextIdx]);
        } else {
          setHistoryIdx(-1);
          setInputVal('');
        }
      }
    }
  };

  const copyTerminalOutput = () => {
    soundFx.playClick();
    const fullText = history.map((h) => h.text).join('\n');
    navigator.clipboard.writeText(fullText);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const quickPills = [
    'kubectl get all -A',
    'diagnose-cluster',
    'ipconfig',
    'netstat',
    'git status',
    'self-heal',
    'help'
  ];

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div 
        className="modal-content" 
        style={{ 
          maxWidth: '920px', 
          height: '580px', 
          display: 'flex', 
          flexDirection: 'column', 
          background: '#070A12', 
          border: '1px solid rgba(139, 92, 246, 0.5)',
          boxShadow: '0 0 50px rgba(139, 92, 246, 0.25)',
          padding: '0',
          overflow: 'hidden'
        }} 
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Header Bar */}
        <div style={{
          background: '#0B0F1D',
          padding: '10px 18px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          borderBottom: '1px solid var(--border-color)',
          flexWrap: 'wrap',
          gap: '10px'
        }}>
          {/* Left: Window Controls & Title */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <div style={{ display: 'flex', gap: '6px' }}>
              <div style={{ width: '11px', height: '11px', borderRadius: '50%', background: '#EF4444' }} />
              <div style={{ width: '11px', height: '11px', borderRadius: '50%', background: '#F59E0B' }} />
              <div style={{ width: '11px', height: '11px', borderRadius: '50%', background: '#10B981' }} />
            </div>
            <span style={{ fontSize: '0.82rem', fontFamily: 'monospace', color: '#A7F3D0', fontWeight: 700, marginLeft: '6px' }}>
              ZELQORA Fleet Shell
            </span>
          </div>

          {/* Center: Dual-Engine Switcher (Pattern A vs Pattern B) */}
          <div style={{ display: 'flex', background: 'rgba(0,0,0,0.5)', padding: '3px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.08)' }}>
            <button
              onClick={() => { soundFx.playClick(); setMode('REST_CLI'); }}
              style={{
                padding: '4px 10px',
                fontSize: '0.74rem',
                fontWeight: 600,
                border: 'none',
                borderRadius: '6px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                background: mode === 'REST_CLI' ? 'linear-gradient(135deg, #8B5CF6, #3B82F6)' : 'transparent',
                color: mode === 'REST_CLI' ? '#FFFFFF' : 'var(--text-muted)'
              }}
            >
              <Zap size={12} />
              <span>Fast SRE CLI (Pattern A)</span>
            </button>

            <button
              onClick={() => { soundFx.playClick(); setMode('WS_STREAM'); }}
              style={{
                padding: '4px 10px',
                fontSize: '0.74rem',
                fontWeight: 600,
                border: 'none',
                borderRadius: '6px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                background: mode === 'WS_STREAM' ? 'linear-gradient(135deg, #06B6D4, #10B981)' : 'transparent',
                color: mode === 'WS_STREAM' ? '#FFFFFF' : 'var(--text-muted)'
              }}
            >
              <Globe size={12} />
              <span>WebSocket Cloud Shell (Pattern B)</span>
              {mode === 'WS_STREAM' && (
                <span style={{
                  width: '6px',
                  height: '6px',
                  borderRadius: '50%',
                  background: wsStatus === 'connected' ? '#34D399' : (wsStatus === 'connecting' ? '#FBBF24' : '#F87171')
                }} />
              )}
            </button>
          </div>

          {/* Right: Actions */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <button
              className="btn btn-secondary"
              onClick={copyTerminalOutput}
              style={{ padding: '4px 8px', fontSize: '0.72rem', display: 'flex', alignItems: 'center', gap: '4px' }}
              title="Copy terminal buffer"
            >
              {copied ? <Check size={12} color="#34D399" /> : <Copy size={12} />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
            <button
              className="btn btn-secondary"
              onClick={() => setHistory([])}
              style={{ padding: '4px 8px', fontSize: '0.72rem' }}
              title="Clear terminal buffer"
            >
              <Trash2 size={12} />
            </button>
            <button className="close-btn" onClick={onClose}><X size={16} /></button>
          </div>
        </div>

        {/* Quick SRE Command Pills Ribbon */}
        <div style={{
          background: 'rgba(11, 15, 29, 0.6)',
          padding: '6px 16px',
          display: 'flex',
          gap: '8px',
          overflowX: 'auto',
          borderBottom: '1px solid rgba(255, 255, 255, 0.05)',
          alignItems: 'center'
        }}>
          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.5px', fontWeight: 700 }}>
            Quick Diagnostics:
          </span>
          {quickPills.map((pill) => (
            <button
              key={pill}
              onClick={() => handleCommand(pill)}
              disabled={isExecuting}
              style={{
                background: 'rgba(139, 92, 246, 0.12)',
                border: '1px solid rgba(139, 92, 246, 0.3)',
                color: '#C084FC',
                padding: '2px 8px',
                borderRadius: '4px',
                fontSize: '0.72rem',
                fontFamily: 'monospace',
                cursor: 'pointer',
                whiteSpace: 'nowrap',
                display: 'flex',
                alignItems: 'center',
                gap: '4px'
              }}
            >
              <span>{pill}</span>
              <ArrowUpRight size={10} />
            </button>
          ))}
        </div>

        {/* Terminal Output Body */}
        <div 
          style={{
            flex: 1,
            padding: '16px 20px',
            overflowY: 'auto',
            fontFamily: 'monospace',
            fontSize: '0.84rem',
            lineHeight: '1.6',
            color: '#F8FAFC',
            background: '#070A12'
          }} 
          onClick={() => inputRef.current && inputRef.current.focus()}
        >
          {history.map((item, idx) => (
            <div key={idx} style={{
              color: item.type === 'error' ? '#FCA5A5' : (item.type === 'system' ? '#94A3B8' : (item.type === 'prompt' ? '#C084FC' : '#A7F3D0')),
              whiteSpace: 'pre-wrap',
              marginBottom: '6px',
              position: 'relative'
            }}>
              {item.text}
              {item.timing && (
                <span style={{ float: 'right', fontSize: '0.68rem', color: 'var(--text-muted)', opacity: 0.8 }}>
                  ⏱️ {item.timing}
                </span>
              )}
            </div>
          ))}
          {isExecuting && (
            <div style={{ color: 'var(--accent-cyan)', display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.8rem' }}>
              <RefreshCw size={12} className="spin" />
              <span>Executing SRE command on fleet control plane...</span>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Terminal Input Line */}
        <div style={{
          padding: '10px 18px',
          background: '#0B0F1D',
          borderTop: '1px solid var(--border-color)',
          display: 'flex',
          alignItems: 'center',
          gap: '10px'
        }}>
          <span style={{ color: mode === 'REST_CLI' ? '#C084FC' : '#34D399', fontFamily: 'monospace', fontSize: '0.85rem', fontWeight: 700 }}>
            zelqora@fleet-sre:~$
          </span>
          <input 
            ref={inputRef}
            type="text" 
            value={inputVal} 
            onChange={(e) => setInputVal(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isExecuting}
            placeholder={mode === 'REST_CLI' ? "Type 'kubectl get pods', 'git status', 'helm list'..." : "Type live WebSocket command..."}
            style={{
              flex: 1,
              background: 'transparent',
              border: 'none',
              outline: 'none',
              color: '#FFFFFF',
              fontFamily: 'monospace',
              fontSize: '0.86rem'
            }}
          />
          <button 
            className="btn btn-primary" 
            onClick={() => handleCommand(inputVal)}
            disabled={isExecuting || !inputVal.trim()}
            style={{ padding: '5px 14px', fontSize: '0.76rem', background: mode === 'REST_CLI' ? 'linear-gradient(135deg, #8B5CF6, #3B82F6)' : 'linear-gradient(135deg, #06B6D4, #10B981)' }}
          >
            {isExecuting ? <RefreshCw size={12} className="spin" /> : <Play size={12} />}
            <span>{isExecuting ? 'Running...' : 'Run'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
