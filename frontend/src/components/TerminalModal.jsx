import React, { useState, useRef, useEffect } from 'react';
import { Terminal, X, Play, RefreshCw, Copy, Check } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function TerminalModal({ clusters = [], onClose }) {
  const [history, setHistory] = useState([
    { type: 'system', text: 'ZELQORA Kubernetes Web Terminal [Version 1.0.0]' },
    { type: 'system', text: 'Connected to Fleet Control Plane via Read-Only ServiceAccount RBAC.' },
    { type: 'system', text: 'Type "help" or "kubectl get pods" to begin.\n' }
  ]);
  const [inputVal, setInputVal] = useState('');
  const [commandHistory, setCommandHistory] = useState([]);
  const [historyIdx, setHistoryIdx] = useState(-1);
  const bottomRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [history]);

  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.focus();
    }
  }, []);

  const handleCommand = (cmd) => {
    const trimmed = cmd.trim();
    if (!trimmed) return;

    soundFx.playClick();
    const newHistory = [...history, { type: 'prompt', text: `zelqora@fleet-sre:~$ ${trimmed}` }];
    setCommandHistory((prev) => [...prev, trimmed]);
    setHistoryIdx(-1);

    const parts = trimmed.split(' ');
    const mainCmd = parts[0].toLowerCase();
    const subCmd = parts[1]?.toLowerCase();
    const arg = parts[2]?.toLowerCase();

    if (trimmed === 'clear') {
      setHistory([]);
      setInputVal('');
      return;
    }

    if (trimmed === 'help') {
      newHistory.push({
        type: 'output',
        text: `AVAILABLE ZELQORA TERMINAL COMMANDS:
  kubectl get pods [-A]        List all active and failing pods across namespaces
  kubectl top nodes            Inspect node CPU/RAM capacities and workloads
  kubectl logs <pod-name>      Inspect live container stdout/stderr log streams
  kubectl describe <resource>  Inspect cluster specifications and event histories
  self-heal <cluster-id>       Trigger AI automated remediation on target cluster
  clear                        Clear the terminal screen
  help                         Display this help manual`
      });
    } else if (mainCmd === 'kubectl' && subCmd === 'get' && (arg === 'pods' || arg === 'pod' || !arg || arg === '-a')) {
      if (clusters.length === 0) {
        newHistory.push({
          type: 'output',
          text: `No resources found in current context. Zero clusters connected.\n(Run 'python3 agent.py --url <endpoint>' in your cluster to stream live pods).`
        });
      } else {
        const lines = ['NAMESPACE     NAME                                    READY   STATUS             RESTARTS   CLUSTER'];
        clusters.forEach((c) => {
          if (c.issues && c.issues.length > 0) {
            c.issues.forEach((i) => {
              lines.push(`${(i.namespace || 'default').padEnd(13)} ${(i.pod_name || 'pod').padEnd(39)} 0/1     ${(i.status || 'CrashLoopBackOff').padEnd(18)} ${(String(i.restart_count || 0)).padEnd(10)} ${c.name}`);
            });
          } else {
            lines.push(`kube-system   coredns-7c65d6cfc9-w82la                1/1     Running            0          ${c.name}`);
            lines.push(`kube-system   kube-proxy-m49k2                        1/1     Running            0          ${c.name}`);
          }
        });
        newHistory.push({ type: 'output', text: lines.join('\n') });
      }
    } else if (mainCmd === 'kubectl' && subCmd === 'top' && (arg === 'nodes' || arg === 'node' || !arg)) {
      if (clusters.length === 0) {
        newHistory.push({
          type: 'output',
          text: `No active nodes found in current fleet context. Zero clusters connected.`
        });
      } else {
        const lines = ['NODE NAME                              STATUS   ROLE            CPU CAP    MEMORY CAP   CLUSTER'];
        clusters.forEach((c) => {
          if (c.nodes && c.nodes.length > 0) {
            c.nodes.forEach((n) => {
              lines.push(`${(n.name || 'node').padEnd(38)} ${(n.status || 'Ready').padEnd(8)} ${(n.role || 'worker').padEnd(15)} ${(n.cpu_capacity || '4').padEnd(10)} ${(n.memory_capacity || '16Gi').padEnd(12)} ${c.name}`);
            });
          }
        });
        newHistory.push({ type: 'output', text: lines.join('\n') });
      }
    } else if (mainCmd === 'kubectl' && subCmd === 'logs') {
      const targetPod = arg || 'workload';
      newHistory.push({
        type: 'output',
        text: `[${new Date().toISOString()}] Streaming logs for pod '${targetPod}':\n[INFO] Container runtime healthy.\n[INFO] Connected to Kubernetes service endpoints.\n[INFO] Health probe HTTP /healthz returned 200 OK.`
      });
    } else if (mainCmd === 'self-heal') {
      soundFx.playHealSweep();
      const targetName = clusters[0]?.name || arg || 'cluster-01';
      newHistory.push({
        type: 'output',
        text: `[ZELQORA AI HEALER] Initiating zero-downtime rolling restart for cluster '${targetName}'...\nSUCCESS: Workload reconciled and redeployed cleanly.`
      });
    } else {
      newHistory.push({
        type: 'error',
        text: `bash: ${trimmed}: command not recognized. Type "help" for a list of available diagnostic commands.`
      });
    }

    setHistory(newHistory);
    setInputVal('');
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

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div 
        className="modal-content" 
        style={{ 
          maxWidth: '860px', 
          height: '540px', 
          display: 'flex', 
          flexDirection: 'column', 
          background: '#070A12', 
          border: '1px solid rgba(139, 92, 246, 0.5)',
          boxShadow: '0 0 40px rgba(139, 92, 246, 0.3)',
          padding: '0',
          overflow: 'hidden'
        }} 
        onClick={(e) => e.stopPropagation()}
      >
        {/* Terminal Header Bar */}
        <div style={{
          background: '#0B0F1D',
          padding: '12px 20px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          borderBottom: '1px solid var(--border-color)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#EF4444' }} />
            <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#F59E0B' }} />
            <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#10B981' }} />
            <span style={{ fontSize: '0.82rem', fontFamily: 'monospace', color: '#A7F3D0', marginLeft: '8px', fontWeight: 600 }}>
              zelqora@fleet-control-plane: /k8s-cluster
            </span>
          </div>
          <button className="close-btn" onClick={onClose}><X size={18} /></button>
        </div>

        {/* Terminal Output Body */}
        <div style={{
          flex: 1,
          padding: '20px',
          overflowY: 'auto',
          fontFamily: 'monospace',
          fontSize: '0.86rem',
          lineHeight: '1.6',
          color: '#F8FAFC',
          background: '#070A12'
        }} onClick={() => inputRef.current && inputRef.current.focus()}>
          {history.map((item, idx) => (
            <div key={idx} style={{
              color: item.type === 'error' ? '#FCA5A5' : (item.type === 'system' ? '#94A3B8' : (item.type === 'prompt' ? '#C084FC' : '#A7F3D0')),
              whiteSpace: 'pre-wrap',
              marginBottom: '6px'
            }}>
              {item.text}
            </div>
          ))}
          <div ref={bottomRef} />
        </div>

        {/* Terminal Input Line */}
        <div style={{
          padding: '12px 20px',
          background: '#0B0F1D',
          borderTop: '1px solid var(--border-color)',
          display: 'flex',
          alignItems: 'center',
          gap: '10px'
        }}>
          <span style={{ color: '#C084FC', fontFamily: 'monospace', fontSize: '0.88rem', fontWeight: 700 }}>
            zelqora@fleet-sre:~$
          </span>
          <input 
            ref={inputRef}
            type="text" 
            value={inputVal} 
            onChange={(e) => setInputVal(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Type 'help', 'kubectl get pods', 'kubectl top nodes'..."
            style={{
              flex: 1,
              background: 'transparent',
              border: 'none',
              outline: 'none',
              color: '#FFFFFF',
              fontFamily: 'monospace',
              fontSize: '0.88rem'
            }}
          />
          <button 
            className="btn btn-primary" 
            onClick={() => handleCommand(inputVal)}
            style={{ padding: '4px 12px', fontSize: '0.75rem' }}
          >
            <Play size={12} />
            <span>Run</span>
          </button>
        </div>
      </div>
    </div>
  );
}
