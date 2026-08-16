import React, { useState, useRef, useEffect } from 'react';
import { Terminal as TerminalIcon, X, Play, RefreshCw, Copy, Check, Zap, Globe, Shield, Trash2, ArrowUpRight } from 'lucide-react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { soundFx } from '../utils/audioFx';

export default function TerminalModal({ clusters = [], onClose }) {
  const [mode, setMode] = useState('WS_STREAM'); // Default to True Interactive PTY Cloud Shell!
  const [history, setHistory] = useState([
    { type: 'system', text: 'ZELQORA Hybrid SRE Cloud Shell [Version 2.5.0-DualEngine]' },
    { type: 'system', text: 'Pattern A (Fast REST CLI) + Pattern B (True Raw xterm.js PTY Cloud Shell) Active.' },
    { type: 'system', text: 'Type "help", "kubectl get all -A", "diagnose-cluster", or click a quick diagnostic pill below.\n' }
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
  const xtermContainerRef = useRef(null);
  const xtermInstanceRef = useRef(null);
  const fitAddonRef = useRef(null);

  // Auto-scroll for REST CLI
  useEffect(() => {
    if (mode === 'REST_CLI' && bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [history, mode]);

  useEffect(() => {
    if (mode === 'REST_CLI' && inputRef.current) {
      inputRef.current.focus();
    }
  }, [mode]);

  // Handle True Raw Interactive xterm.js PTY Shell for Mode B
  useEffect(() => {
    if (mode !== 'WS_STREAM') {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (xtermInstanceRef.current) {
        xtermInstanceRef.current.dispose();
        xtermInstanceRef.current = null;
      }
      setWsStatus('disconnected');
      return;
    }

    if (!xtermContainerRef.current) return;

    // Initialize xterm.js terminal instance
    const term = new Terminal({
      cursorBlink: true,
      cursorStyle: 'block',
      fontFamily: 'Consolas, Monaco, "Courier New", monospace',
      fontSize: 13,
      lineHeight: 1.25,
      theme: {
        background: '#070A12',
        foreground: '#F8FAFC',
        cursor: '#06B6D4',
        cursorAccent: '#070A12',
        selectionBackground: 'rgba(139, 92, 246, 0.35)',
        black: '#0F172A',
        red: '#F87171',
        green: '#34D399',
        yellow: '#FBBF24',
        blue: '#60A5FA',
        magenta: '#C084FC',
        cyan: '#22D3EE',
        white: '#F8FAFC',
        brightBlack: '#64748B',
        brightRed: '#EF4444',
        brightGreen: '#10B981',
        brightYellow: '#F59E0B',
        brightBlue: '#3B82F6',
        brightMagenta: '#A855F7',
        brightCyan: '#06B6D4',
        brightWhite: '#FFFFFF'
      }
    });

    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(xtermContainerRef.current);
    fitAddon.fit();

    xtermInstanceRef.current = term;
    fitAddonRef.current = fitAddon;

    const handleResize = () => {
      try {
        fitAddon.fit();
      } catch {}
    };
    window.addEventListener('resize', handleResize);

    // Universal Dynamic Socket Resolver (Zero Hardcoding - Works anywhere in the world)
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const hostname = window.location.hostname;
    const host = window.location.host;

    const primaryWsUrl = (import.meta.env && import.meta.env.VITE_WS_URL) || `${protocol}//${host}/api/v1/terminal/ws`;
    const fallbackWsUrl = `${protocol}//${hostname}:8000/api/v1/terminal/ws`;

    let reconnectAttempts = 0;
    let reconnectTimer = null;
    let isDisposed = false;

    setWsStatus('connecting');

    const connectSocket = (targetUrl, isFallback = false) => {
      if (isDisposed) return;
      try {
        const ws = new WebSocket(targetUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          if (isDisposed) { ws.close(); return; }
          reconnectAttempts = 0;
          setWsStatus('connected');
          soundFx.playToggle();
          term.focus();
        };

        ws.onmessage = (event) => {
          if (isDisposed) return;
          try {
            const msg = JSON.parse(event.data);
            if (msg.type === 'ping') {
              // Respond to server heartbeat
              if (ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: 'pong' }));
              }
              return;
            }
            if (msg.type === 'raw' && msg.data) {
              term.write(msg.data);
            } else if (msg.type === 'clear') {
              term.clear();
            } else if (msg.text) {
              term.write(msg.text.replace(/\n/g, '\r\n') + '\r\n');
            }
          } catch {
            term.write(event.data);
          }
        };

        ws.onerror = () => {
          if (!isFallback && targetUrl !== fallbackWsUrl && !isDisposed) {
            connectSocket(fallbackWsUrl, true);
          } else {
            setWsStatus('disconnected');
          }
        };

        ws.onclose = () => {
          setWsStatus('disconnected');
          if (!isDisposed && mode === 'WS_STREAM') {
            // Exponential backoff reconnect with jitter (1s -> 2s -> 4s -> max 16s)
            const delay = Math.min(1000 * Math.pow(2, reconnectAttempts) + Math.random() * 500, 16000);
            reconnectAttempts++;
            clearTimeout(reconnectTimer);
            reconnectTimer = setTimeout(() => {
              if (!isDisposed) {
                setWsStatus('connecting');
                connectSocket(fallbackWsUrl, true);
              }
            }, delay);
          }
        };

        term.onData((data) => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(data);
          }
        });
      } catch {
        if (!isFallback && targetUrl !== fallbackWsUrl && !isDisposed) {
          connectSocket(fallbackWsUrl, true);
        } else {
          setWsStatus('disconnected');
        }
      }
    };

    connectSocket(primaryWsUrl);

    return () => {
      window.removeEventListener('resize', handleResize);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (xtermInstanceRef.current) {
        xtermInstanceRef.current.dispose();
        xtermInstanceRef.current = null;
      }
    };
  }, [mode]);

  const handleCommand = async (cmd) => {
    const trimmed = cmd.trim();
    if (!trimmed) return;

    soundFx.playClick();

    // Mode 2: If in WebSocket Mode, forward to xterm.js & WebSocket
    if (mode === 'WS_STREAM') {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ command: trimmed }));
      }
      return;
    }

    // Mode 1: Fast REST CLI Execution
    const promptLine = { type: 'prompt', text: `zelqora@fleet-sre [REST]:~$ ${trimmed}` };
    setHistory((prev) => [...prev, promptLine]);
    setCommandHistory((prev) => [...prev, trimmed]);
    setHistoryIdx(-1);
    setInputVal('');

    if (trimmed === 'clear') {
      setHistory([]);
      return;
    }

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
    if (mode === 'WS_STREAM' && xtermInstanceRef.current) {
      xtermInstanceRef.current.selectAll();
      const selected = xtermInstanceRef.current.getSelection();
      navigator.clipboard.writeText(selected || 'ZELQORA Terminal Buffer');
      xtermInstanceRef.current.clearSelection();
    } else {
      const fullText = history.map((h) => h.text).join('\n');
      navigator.clipboard.writeText(fullText);
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const quickPills = [
    'kubectl get all -A',
    'diagnose-cluster',
    'ipconfig',
    'netstat',
    'git status',
    'self-heal cluster-01',
    'help'
  ];

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div 
        className="modal-content" 
        style={{ 
          maxWidth: '960px', 
          height: '600px', 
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
                color: mode === 'WS_STREAM' ? '#FFFFFF' : 'var(--text-muted)',
                transition: 'all 0.2s ease'
              }}
            >
              <Globe size={12} />
              <span>xterm.js PTY Shell (Pattern B)</span>
              <div style={{
                width: '7px',
                height: '7px',
                borderRadius: '50%',
                background: wsStatus === 'connected' ? '#10B981' : (wsStatus === 'connecting' ? '#F59E0B' : '#EF4444'),
                boxShadow: wsStatus === 'connected' ? '0 0 8px #10B981' : 'none'
              }} />
            </button>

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
                color: mode === 'REST_CLI' ? '#FFFFFF' : 'var(--text-muted)',
                transition: 'all 0.2s ease'
              }}
            >
              <Zap size={12} />
              <span>Fast SRE CLI (Pattern A)</span>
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
              onClick={() => {
                if (mode === 'WS_STREAM' && xtermInstanceRef.current) {
                  xtermInstanceRef.current.clear();
                } else {
                  setHistory([]);
                }
              }}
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

        {/* Mode 2: True Interactive xterm.js PTY Canvas Container */}
        {mode === 'WS_STREAM' ? (
          <div 
            style={{
              flex: 1,
              padding: '12px 16px',
              background: '#070A12',
              overflow: 'hidden',
              display: 'flex',
              flexDirection: 'column'
            }}
            onClick={() => xtermInstanceRef.current && xtermInstanceRef.current.focus()}
          >
            <div 
              ref={xtermContainerRef} 
              style={{ 
                flex: 1, 
                width: '100%', 
                height: '100%',
                overflow: 'hidden'
              }} 
            />
          </div>
        ) : (
          /* Mode 1: Fast REST CLI Batch View */
          <>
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

            {/* REST Mode Input Line */}
            <div style={{
              padding: '10px 18px',
              background: '#0B0F1D',
              borderTop: '1px solid var(--border-color)',
              display: 'flex',
              alignItems: 'center',
              gap: '10px'
            }}>
              <span style={{ color: '#C084FC', fontFamily: 'monospace', fontSize: '0.85rem', fontWeight: 700 }}>
                zelqora@fleet-sre:~$
              </span>
              <input 
                ref={inputRef}
                type="text" 
                value={inputVal} 
                onChange={(e) => setInputVal(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={isExecuting}
                placeholder="Type 'kubectl get all -A', 'ipconfig', 'git status'..."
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
                style={{ padding: '5px 14px', fontSize: '0.76rem', background: 'linear-gradient(135deg, #8B5CF6, #3B82F6)' }}
              >
                {isExecuting ? <RefreshCw size={12} className="spin" /> : <Play size={12} />}
                <span>{isExecuting ? 'Running...' : 'Run'}</span>
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
