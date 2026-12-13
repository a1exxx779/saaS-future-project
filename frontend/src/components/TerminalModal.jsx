import React, { useState, useRef, useEffect } from 'react';
import { apiFetch } from '../api/client';
import { X, Copy, Check, Trash2, ArrowUpRight } from 'lucide-react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { soundFx } from '../utils/audioFx';
import { paletteColor, paletteRgba } from '../utils/palette';
import Modal from './Modal';

export default function TerminalModal({ onClose }) {
  const [wsStatus, setWsStatus] = useState('connecting'); // 'connected', 'connecting', 'disconnected'
  const [copied, setCopied] = useState(false);

  const wsRef = useRef(null);
  const xtermContainerRef = useRef(null);
  const xtermInstanceRef = useRef(null);
  const fitAddonRef = useRef(null);

  // Initialize the xterm.js fleet console (simulated shell over snapshots, not a PTY)
  useEffect(() => {
    if (!xtermContainerRef.current) return;

    const prefersReducedMotion = Boolean(
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)')?.matches
    );

    const term = new Terminal({
      cursorBlink: !prefersReducedMotion,
      cursorStyle: 'block',
      fontFamily: 'Consolas, Monaco, "Courier New", monospace',
      fontSize: 13,
      lineHeight: 1.25,
      theme: {
        // xterm parses these itself, so they are real colours read from the palette tokens.
        background: paletteColor('ink-950'),
        foreground: paletteColor('slate-50'),
        cursor: paletteColor('cyan-500'),
        cursorAccent: paletteColor('ink-950'),
        selectionBackground: paletteRgba('violet-500', 0.35),
        black: paletteColor('slate-900'),
        red: paletteColor('red-400'),
        green: paletteColor('emerald-400'),
        yellow: paletteColor('amber-400'),
        blue: paletteColor('blue-400'),
        magenta: paletteColor('purple-400'),
        cyan: paletteColor('cyan-400'),
        white: paletteColor('slate-50'),
        brightBlack: paletteColor('slate-500'),
        brightRed: paletteColor('red-500'),
        brightGreen: paletteColor('emerald-500'),
        brightYellow: paletteColor('amber-500'),
        brightBlue: paletteColor('blue-500'),
        brightMagenta: paletteColor('purple-500'),
        brightCyan: paletteColor('cyan-500'),
        brightWhite: paletteColor('white')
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

    // Universal Dynamic Socket Resolver
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const hostname = window.location.hostname;
    const host = window.location.host;

    const startTerminalSocket = async () => {
      const bearer = localStorage.getItem('zelqora_token') || '';
      let streamToken = '';
      if (bearer) {
        try {
          const stRes = await apiFetch('/api/v1/auth/stream-token', {
            method: 'POST',
            headers: { Authorization: `Bearer ${bearer}` },
          });
          if (stRes.ok) {
            const stData = await stRes.json();
            streamToken = stData?.stream_token || '';
          }
        } catch {}
      }
      if (isDisposed) return;
      const tokenParam = streamToken ? `?token=${encodeURIComponent(streamToken)}` : '';
      const primaryWsUrl = ((import.meta.env && import.meta.env.VITE_WS_URL) || `${protocol}//${host}/api/v1/terminal/ws`) + tokenParam;
      const fallbackWsUrl = `${protocol}//${hostname}:8000/api/v1/terminal/ws` + tokenParam;
      connectSocket(primaryWsUrl, false, fallbackWsUrl);
    };

    let reconnectAttempts = 0;
    let reconnectTimer = null;
    let isDisposed = false;
    let dataDisposable = null;

    setWsStatus('connecting');

    const connectSocket = (targetUrl, isFallback = false, fallbackUrl = null) => {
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
          if (!isFallback && fallbackUrl && targetUrl !== fallbackUrl && !isDisposed) {
            connectSocket(fallbackUrl, true, fallbackUrl);
          } else {
            setWsStatus('disconnected');
          }
        };

        ws.onclose = () => {
          setWsStatus('disconnected');
          if (!isDisposed) {
            const delay = Math.min(1000 * Math.pow(2, reconnectAttempts) + Math.random() * 500, 16000);
            reconnectAttempts++;
            clearTimeout(reconnectTimer);
            reconnectTimer = setTimeout(() => {
              if (!isDisposed) {
                setWsStatus('connecting');
                startTerminalSocket();
              }
            }, delay);
          }
        };

        if (dataDisposable) {
          dataDisposable.dispose();
          dataDisposable = null;
        }
        dataDisposable = term.onData((data) => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(data);
          }
        });
      } catch {
        if (!isFallback && fallbackUrl && targetUrl !== fallbackUrl && !isDisposed) {
          connectSocket(fallbackUrl, true, fallbackUrl);
        } else {
          setWsStatus('disconnected');
        }
      }
    };

    startTerminalSocket();

    return () => {
      isDisposed = true;
      clearTimeout(reconnectTimer);
      window.removeEventListener('resize', handleResize);
      if (dataDisposable) {
        dataDisposable.dispose();
        dataDisposable = null;
      }
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (xtermInstanceRef.current) {
        xtermInstanceRef.current.dispose();
        xtermInstanceRef.current = null;
      }
    };
  }, []);

  const handleQuickCommand = (cmd) => {
    soundFx.playClick();
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(cmd + '\r');
    }
    if (xtermInstanceRef.current) {
      xtermInstanceRef.current.focus();
    }
  };

  const copyTerminalOutput = () => {
    soundFx.playClick();
    if (xtermInstanceRef.current) {
      xtermInstanceRef.current.selectAll();
      const selected = xtermInstanceRef.current.getSelection();
      navigator.clipboard.writeText(selected || 'ZELQORA Terminal Buffer');
      xtermInstanceRef.current.clearSelection();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const quickPills = [
    'kubectl get all -A',
    'kubectl get pods -A',
    'kubectl get nodes -o wide',
    'kubectl top nodes',
    'kubectl get deploy -A',
    'kubectl get events -A',
    'help'
  ];

  return (
    <Modal
      onClose={onClose}
      maxWidth="980px"
      ariaLabel="ZELQORA Fleet Shell"
      showCloseButton={false}
      contentStyle={{
        height: '620px',
        display: 'flex',
        flexDirection: 'column',
        background: 'var(--color-ink-950)',
        border: '1px solid rgba(var(--rgb-violet-500), 0.5)',
        boxShadow: '0 0 50px rgba(var(--rgb-violet-500), 0.25)',
        padding: '0',
        overflow: 'hidden'
      }}
    >
        {/* Top Header Bar */}
        <div style={{
          background: 'var(--color-ink-750)',
          padding: '12px 18px',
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
              <div style={{ width: '11px', height: '11px', borderRadius: '50%', background: 'var(--color-red-500)' }} />
              <div style={{ width: '11px', height: '11px', borderRadius: '50%', background: 'var(--color-amber-500)' }} />
              <div style={{ width: '11px', height: '11px', borderRadius: '50%', background: 'var(--color-emerald-500)' }} />
            </div>
            <span style={{ fontSize: '0.86rem', fontFamily: 'monospace', color: 'var(--color-emerald-200)', fontWeight: 800, marginLeft: '6px' }}>
              ZELQORA Fleet Shell
            </span>
          </div>

          {/* Center: console WebSocket status */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            background: 'rgba(var(--rgb-black), 0.4)',
            padding: '4px 12px',
            borderRadius: '20px',
            border: '1px solid rgba(var(--rgb-white), 0.08)',
            fontSize: '0.74rem'
          }}>
            <div style={{
              width: '8px',
              height: '8px',
              borderRadius: '50%',
              background: wsStatus === 'connected' ? 'var(--color-emerald-500)' : (wsStatus === 'connecting' ? 'var(--color-amber-500)' : 'var(--color-red-500)'),
              boxShadow: wsStatus === 'connected' ? '0 0 8px var(--color-emerald-500)' : 'none',
              animation: wsStatus === 'connecting' ? 'pulse 1s infinite' : 'none'
            }} />
            <span style={{ color: wsStatus === 'connected' ? 'var(--color-emerald-200)' : (wsStatus === 'connecting' ? 'var(--color-amber-200)' : 'var(--color-red-300)'), fontWeight: 600 }}>
              {wsStatus === 'connected' ? 'Console Connected' : (wsStatus === 'connecting' ? 'Connecting Socket...' : 'Shell Disconnected')}
            </span>
          </div>

          {/* Right: Actions */}
          <div className="zq-row">
            <button
              className="btn btn-secondary"
              onClick={copyTerminalOutput}
              style={{ padding: '4px 10px', fontSize: '0.74rem', display: 'flex', alignItems: 'center', gap: '5px' }}
              title="Copy terminal buffer"
            >
              {copied ? <Check size={12} color="var(--color-emerald-400)" /> : <Copy size={12} />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
            <button
              className="btn btn-secondary"
              onClick={() => {
                if (xtermInstanceRef.current) {
                  xtermInstanceRef.current.clear();
                }
              }}
              style={{ padding: '4px 8px', fontSize: '0.74rem' }}
              title="Clear terminal buffer"
            >
              <Trash2 size={13} />
            </button>
            <button type="button" className="close-btn" onClick={onClose} aria-label="Close terminal"><X size={16} /></button>
          </div>
        </div>

        {/* Quick SRE Command Pills Ribbon */}
        <div style={{
          background: 'rgba(var(--rgb-ink-750), 0.6)',
          padding: '8px 16px',
          display: 'flex',
          gap: '8px',
          overflowX: 'auto',
          borderBottom: '1px solid rgba(var(--rgb-white), 0.05)',
          alignItems: 'center'
        }}>
          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.5px', fontWeight: 700 }}>
            Live Commands:
          </span>
          {quickPills.map((pill) => (
            <button
              key={pill}
              onClick={() => handleQuickCommand(pill)}
              disabled={wsStatus !== 'connected'}
              style={{
                background: 'rgba(var(--rgb-violet-500), 0.12)',
                border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
                color: 'var(--color-purple-400)',
                padding: '3px 10px',
                borderRadius: '5px',
                fontSize: '0.74rem',
                fontFamily: 'monospace',
                cursor: wsStatus === 'connected' ? 'pointer' : 'not-allowed',
                whiteSpace: 'nowrap',
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                opacity: wsStatus === 'connected' ? 1 : 0.6,
                transition: 'all 0.15s ease'
              }}
            >
              <span>{pill}</span>
              <ArrowUpRight size={11} />
            </button>
          ))}
        </div>

        {/* xterm.js console canvas container */}
        <div 
          style={{
            flex: 1,
            padding: '12px 16px',
            background: 'var(--color-ink-950)',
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
    </Modal>
  );
}
