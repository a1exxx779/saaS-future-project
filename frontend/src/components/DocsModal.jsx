import React, { useState } from 'react';
import { BookOpen, X, Copy, Check, Terminal, Shield, Server, ArrowRight, Zap, CheckCircle } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function DocsModal({ onClose }) {
  const [activeDocTab, setActiveDocTab] = useState('quickstart');
  const [copiedSnippet, setCopiedSnippet] = useState(null);

  const copyToClipboard = (text, id) => {
    soundFx.playClick();
    navigator.clipboard.writeText(text);
    setCopiedSnippet(id);
    setTimeout(() => setCopiedSnippet(null), 2500);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div 
        className="modal-content" 
        style={{ 
          maxWidth: '880px', 
          maxHeight: '85vh', 
          display: 'flex', 
          flexDirection: 'column', 
          background: '#0B0F19', 
          border: '1px solid rgba(139, 92, 246, 0.4)',
          boxShadow: '0 0 50px rgba(139, 92, 246, 0.25)',
          padding: '0',
          overflow: 'hidden'
        }} 
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div style={{
          background: '#0F172A',
          padding: '16px 24px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          borderBottom: '1px solid var(--border-color)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div style={{
              width: '32px',
              height: '32px',
              borderRadius: '8px',
              background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center'
            }}>
              <BookOpen size={18} color="#FFFFFF" />
            </div>
            <div>
              <h3 style={{ fontSize: '1.15rem', color: '#FFFFFF', fontWeight: 800 }}>
                ZELQORA Setup & Live Cluster Manual
              </h3>
              <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                Step-by-step instructions for connecting live Kubernetes & OpenShift clusters
              </p>
            </div>
          </div>
          <button className="close-btn" onClick={onClose}><X size={18} /></button>
        </div>

        {/* Tab Navigation */}
        <div style={{ display: 'flex', borderBottom: '1px solid var(--border-color)', background: '#090D16' }}>
          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('quickstart'); }}
            style={{
              flex: 1,
              padding: '12px 16px',
              background: activeDocTab === 'quickstart' ? 'rgba(139, 92, 246, 0.15)' : 'transparent',
              border: 'none',
              borderBottom: `2px solid ${activeDocTab === 'quickstart' ? '#8B5CF6' : 'transparent'}`,
              color: activeDocTab === 'quickstart' ? '#FFFFFF' : 'var(--text-muted)',
              fontSize: '0.85rem',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px'
            }}
          >
            <Zap size={16} color={activeDocTab === 'quickstart' ? '#8B5CF6' : 'var(--text-muted)'} />
            1. Quickstart (Helm / YAML)
          </button>

          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('local_kubeconfig'); }}
            style={{
              flex: 1,
              padding: '12px 16px',
              background: activeDocTab === 'local_kubeconfig' ? 'rgba(139, 92, 246, 0.15)' : 'transparent',
              border: 'none',
              borderBottom: `2px solid ${activeDocTab === 'local_kubeconfig' ? '#8B5CF6' : 'transparent'}`,
              color: activeDocTab === 'local_kubeconfig' ? '#FFFFFF' : 'var(--text-muted)',
              fontSize: '0.85rem',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px'
            }}
          >
            <Server size={16} color={activeDocTab === 'local_kubeconfig' ? '#8B5CF6' : 'var(--text-muted)'} />
            2. Local & Kubeconfig
          </button>

          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('agent_egress'); }}
            style={{
              flex: 1,
              padding: '12px 16px',
              background: activeDocTab === 'agent_egress' ? 'rgba(139, 92, 246, 0.15)' : 'transparent',
              border: 'none',
              borderBottom: `2px solid ${activeDocTab === 'agent_egress' ? '#8B5CF6' : 'transparent'}`,
              color: activeDocTab === 'agent_egress' ? '#FFFFFF' : 'var(--text-muted)',
              fontSize: '0.85rem',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px'
            }}
          >
            <Shield size={16} color={activeDocTab === 'agent_egress' ? '#8B5CF6' : 'var(--text-muted)'} />
            3. Private VNet Agent
          </button>
        </div>

        {/* Content Body */}
        <div style={{ padding: '24px', overflowY: 'auto', flex: 1, fontSize: '0.88rem', lineHeight: '1.6', color: 'var(--text-secondary)' }}>
          {/* TAB 1: QUICKSTART HELM */}
          {activeDocTab === 'quickstart' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
              <div style={{ background: 'rgba(16, 185, 129, 0.1)', border: '1px solid rgba(16, 185, 129, 0.3)', borderRadius: '10px', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#34D399', fontWeight: 700, fontSize: '0.9rem', marginBottom: '4px' }}>
                  <CheckCircle size={16} />
                  Fastest Installation Method
                </div>
                <p style={{ fontSize: '0.82rem', color: '#D1FAE5', margin: 0 }}>
                  Deploy the lightweight ZELQORA Agent into any Kubernetes, EKS, GKE, or Red Hat OpenShift cluster using Helm or Python.
                </p>
              </div>

              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', marginBottom: '8px' }}>Step 1: Install via Helm 3</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  helm repo add zelqora https://charts.zelqora.io<br />
                  helm install zelqora-agent zelqora/k8s-pulse \<br />
                  &nbsp;&nbsp;--set serverUrl="http://127.0.0.1:8000" \<br />
                  &nbsp;&nbsp;--set agentToken="&lt;YOUR_CLUSTER_TOKEN&gt;" \<br />
                  &nbsp;&nbsp;--set clusterName="my-production-aks"
                  <button 
                    onClick={() => copyToClipboard('helm repo add zelqora https://charts.zelqora.io\nhelm install zelqora-agent zelqora/k8s-pulse --set serverUrl="http://127.0.0.1:8000" --set agentToken="<YOUR_CLUSTER_TOKEN>" --set clusterName="my-production-aks"', 'helm')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 8px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'helm' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'helm' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '6px' }}>
                  💡 Unique tokens (<code style={{ color: 'var(--accent-purple)' }}>zq_live_...</code>) are generated dynamically in the <strong>Add Cluster → Outbound Agent</strong> wizard.
                </p>
              </div>

              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', marginBottom: '8px' }}>Step 2: Alternative 1-Liner Kubectl Manifest</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  kubectl apply -f https://raw.githubusercontent.com/a1exxx779/saaS-future-project/main/charts/k8s-pulse/templates/deployment.yaml
                  <button 
                    onClick={() => copyToClipboard('kubectl apply -f https://raw.githubusercontent.com/a1exxx779/saaS-future-project/main/charts/k8s-pulse/templates/deployment.yaml', 'kapply')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 8px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'kapply' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'kapply' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: LOCAL KUBECONFIG */}
          {activeDocTab === 'local_kubeconfig' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
              <p>
                When running the ZELQORA backend locally on your workstation, it automatically validates and discovers your active Kubernetes context from <code>~/.kube/config</code> (Minikube, Kind, Docker Desktop, or Cloud Kubeconfigs).
              </p>

              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', marginBottom: '8px' }}>1. Verify your active cluster context:</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '12px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  kubectl config current-context<br />
                  kubectl get nodes
                  <button 
                    onClick={() => copyToClipboard('kubectl config current-context\nkubectl get nodes', 'ctx')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 8px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'ctx' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'ctx' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', marginBottom: '8px' }}>2. Start ZELQORA Backend:</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '12px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  cd backend<br />
                  python -m uvicorn app.main:app --reload --port 8000
                  <button 
                    onClick={() => copyToClipboard('cd backend\npython -m uvicorn app.main:app --reload --port 8000', 'uvicorn')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 8px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'uvicorn' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'uvicorn' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              <div style={{ background: 'rgba(34, 197, 94, 0.08)', border: '1px solid rgba(34, 197, 94, 0.25)', borderRadius: '8px', padding: '12px' }}>
                <span style={{ fontWeight: 700, color: '#34D399', fontSize: '0.82rem' }}>✨ 1-Click Demo Sandbox:</span>
                <span style={{ fontSize: '0.8rem', color: '#D1FAE5', marginLeft: '6px' }}>
                  No Kubernetes cluster installed? Click <strong>Add Cluster → Demo Sandbox</strong> to immediately launch an interactive 3-node simulation with self-healing AI diagnostics.
                </span>
              </div>
            </div>
          )}

          {/* TAB 3: AGENT EGRESS */}
          {activeDocTab === 'agent_egress' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
              <div style={{ background: 'rgba(59, 130, 246, 0.1)', border: '1px solid rgba(59, 130, 246, 0.3)', borderRadius: '10px', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#60A5FA', fontWeight: 700, fontSize: '0.9rem', marginBottom: '4px' }}>
                  <Shield size={16} />
                  Zero Open Inbound Ports Security
                </div>
                <p style={{ fontSize: '0.82rem', color: '#DBEAFE', margin: 0 }}>
                  For private corporate VNets, Killercoda playgrounds, Azure ARO, and air-gapped clusters. The agent only initiates <strong>outbound HTTPS POST requests</strong> to the ZELQORA backend.
                </p>
              </div>

              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', marginBottom: '8px' }}>Run Python Telemetry Daemon (`agent.py`):</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  python3 agent.py \<br />
                  &nbsp;&nbsp;--server "http://127.0.0.1:8000" \<br />
                  &nbsp;&nbsp;--cluster "prod-openshift-aro" \<br />
                  &nbsp;&nbsp;--provider "Red Hat OpenShift (Azure ARO)" \<br />
                  &nbsp;&nbsp;--token "&lt;YOUR_CLUSTER_TOKEN&gt;" \<br />
                  &nbsp;&nbsp;--interval 10
                  <button 
                    onClick={() => copyToClipboard('python3 agent.py --server "http://127.0.0.1:8000" --cluster "prod-openshift-aro" --provider "Red Hat OpenShift (Azure ARO)" --token "<YOUR_CLUSTER_TOKEN>" --interval 10', 'pyagent')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 8px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'pyagent' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'pyagent' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              <div style={{ background: 'rgba(139, 92, 246, 0.08)', border: '1px solid rgba(139, 92, 246, 0.25)', borderRadius: '8px', padding: '12px' }}>
                <span style={{ fontWeight: 700, color: '#C084FC', fontSize: '0.82rem' }}>🌐 Remote Playgrounds (Killercoda / EKS):</span>
                <p style={{ fontSize: '0.8rem', color: '#E2E8F0', margin: '4px 0 0 0' }}>
                  If testing from an external playground to a local backend, start a public tunnel (<code style={{ color: '#38BDF8' }}>npx localtunnel --port 8000</code>) and pass the tunnel URL to <code style={{ color: '#38BDF8' }}>--server</code>.
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Modal Footer: Interactive Swagger Documentation */}
        <div style={{
          background: '#0F172A',
          padding: '14px 24px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          borderTop: '1px solid var(--border-color)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.8rem', color: 'var(--text-muted)' }}>
            <Terminal size={14} color="#38BDF8" />
            <span>Interactive OpenAPI 3.0 & Swagger Engine</span>
          </div>
          <a
            href="http://localhost:8000/docs"
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => soundFx.playClick()}
            style={{
              padding: '6px 14px',
              background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
              color: '#FFFFFF',
              borderRadius: '6px',
              textDecoration: 'none',
              fontSize: '0.8rem',
              fontWeight: 700,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              boxShadow: '0 2px 10px rgba(59, 130, 246, 0.3)'
            }}
          >
            <span>Open Swagger API Portal (/docs)</span>
            <ArrowRight size={14} />
          </a>
        </div>

      </div>
    </div>
  );
}
