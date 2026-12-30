import React, { useState, useRef, useEffect } from 'react';
import { apiFetch } from '../api/client';
import { X, Copy, Check, Trash2 } from 'lucide-react';
import { Terminal } from '@xterm/xterm';
import type { IDisposable } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { soundFx } from '../utils/audioFx';
import { copyText } from '../utils/clipboard';
import { paletteColor, paletteRgba } from '../utils/palette';
import Modal from './Modal';
import StateBadge from './StateBadge';
import type { ClusterHealth } from '../utils/clusterHealth';
import '../styles/dialogs.css';

type WsStatus = 'connected' | 'connecting' | 'disconnected';

const CONNECTION: Record<WsStatus, [ClusterHealth, string]> = {
  connected: ['healthy', 'Connected'],
  connecting: ['offline', 'Connecting…'],
  disconnected: ['critical', 'Disconnected'],
};

export default function TerminalModal({ onClose }: { onClose: () => void }) {
  const [wsStatus, setWsStatus] = useState<WsStatus>('connecting');
  const [copied, setCopied] = useState('');

  const wsRef = useRef<WebSocket | null>(null);
  const xtermContainerRef = useRef<HTMLDivElement>(null);
  const xtermInstanceRef = useRef<Terminal | null>(null);
  const fitAddonRef = useRef<FitAddon | null>(null);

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
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let isDisposed = false;
    let dataDisposable: IDisposable | null = null;

    setWsStatus('connecting');

    const connectSocket = (targetUrl: string, isFallback = false, fallbackUrl: string | null = null) => {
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

        ws.onmessage = (event: MessageEvent<string>) => {
          if (isDisposed) return;
          try {
            const msg: { type?: string; data?: string; text?: string } = JSON.parse(event.data);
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

  const handleQuickCommand = (cmd: string) => {
    soundFx.playClick();
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(cmd + '\r');
    }
    if (xtermInstanceRef.current) {
      xtermInstanceRef.current.focus();
    }
  };

  const copyTerminalOutput = async () => {
    soundFx.playClick();
    const term = xtermInstanceRef.current;
    if (!term) return;
    term.selectAll();
    const output = term.getSelection();
    term.clearSelection();
    setCopied((await copyText(output)) ? 'Copied' : 'Couldn’t copy');
    setTimeout(() => setCopied(''), 2000);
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

  const [health, connection] = CONNECTION[wsStatus];

  return (
    <Modal
      onClose={onClose}
      maxWidth="980px"
      ariaLabel="Terminal"
      showCloseButton={false}
      contentClassName="modal-content zq-terminal"
    >
      <div className="zq-terminal-head">
        <h2>Terminal</h2>
        <span role="status"><StateBadge health={health}>{connection}</StateBadge></span>
        <button type="button" className="btn btn-secondary zq-btn-sm" onClick={copyTerminalOutput} title="Copy the output">
          {copied === 'Copied' ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          <span>{copied || 'Copy'}</span>
        </button>
        <button
          type="button"
          className="btn btn-secondary zq-btn-sm"
          onClick={() => xtermInstanceRef.current?.clear()}
          title="Clear the terminal"
          aria-label="Clear the terminal"
        >
          <Trash2 size={14} aria-hidden="true" />
        </button>
        <button type="button" className="close-btn" onClick={onClose} aria-label="Close terminal"><X size={20} /></button>
      </div>

      {/* Commands to start with */}
      <div className="zq-shell-commands">
        <span>Commands:</span>
        {quickPills.map((pill) => (
          <button
            key={pill}
            type="button"
            className="btn btn-secondary zq-btn-sm"
            onClick={() => handleQuickCommand(pill)}
            disabled={wsStatus !== 'connected'}
          >
            {pill}
          </button>
        ))}
      </div>

      <div className="zq-terminal-screen" onClick={() => xtermInstanceRef.current && xtermInstanceRef.current.focus()}>
        <div ref={xtermContainerRef} />
      </div>
    </Modal>
  );
}
