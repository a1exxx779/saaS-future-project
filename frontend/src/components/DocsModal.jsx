import React, { useState } from 'react';
import { BookOpen, Copy, Check, Terminal, Shield, Server, ArrowRight, Zap, CheckCircle2 } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';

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
    <Modal
      onClose={onClose}
      maxWidth="920px"
      ariaLabelledBy="docs-modal-title"
      contentStyle={{
        maxHeight: '88vh',
        display: 'flex',
        flexDirection: 'column',
        background: '#0B0F19',
        border: '1px solid rgba(139, 92, 246, 0.45)',
        boxShadow: '0 0 60px rgba(139, 92, 246, 0.3)',
        padding: '0',
        overflow: 'hidden'
      }}
      headerStyle={{
        background: '#0F172A',
        padding: '16px 24px',
        borderBottom: '1px solid var(--border-color)',
        marginBottom: 0
      }}
      headerContent={(
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <div style={{
            width: '34px',
            height: '34px',
            borderRadius: '8px',
            background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 15px rgba(139, 92, 246, 0.4)'
          }}>
            <BookOpen size={18} color="#FFFFFF" />
          </div>
          <div>
            <h3 id="docs-modal-title" style={{ fontSize: '1.2rem', color: '#FFFFFF', fontWeight: 800, fontFamily: 'var(--font-heading)' }}>
              ZELQORA Setup & Live Cluster Manual
            </h3>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
              Accurate, step-by-step connection guides for Cloud, Local Dev, and Private Air-Gapped Fleets
            </p>
          </div>
        </div>
      )}
    >

        {/* Tab Navigation */}
        <div style={{ display: 'flex', borderBottom: '1px solid var(--border-color)', background: '#090D16' }}>
          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('quickstart'); }}
            style={{
              flex: 1,
              padding: '13px 16px',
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
              gap: '8px',
              transition: 'all 0.15s ease'
            }}
          >
            <Zap size={16} color={activeDocTab === 'quickstart' ? '#8B5CF6' : 'var(--text-muted)'} />
            1. Quickstart (Helm / YAML)
          </button>

          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('local_kubeconfig'); }}
            style={{
              flex: 1,
              padding: '13px 16px',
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
              gap: '8px',
              transition: 'all 0.15s ease'
            }}
          >
            <Server size={16} color={activeDocTab === 'local_kubeconfig' ? '#8B5CF6' : 'var(--text-muted)'} />
            2. Local & Kubeconfig (KinD)
          </button>

          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('agent_egress'); }}
            style={{
              flex: 1,
              padding: '13px 16px',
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
              gap: '8px',
              transition: 'all 0.15s ease'
            }}
          >
            <Shield size={16} color={activeDocTab === 'agent_egress' ? '#8B5CF6' : 'var(--text-muted)'} />
            3. Private VNet / Airgap Agent
          </button>
        </div>

        {/* Content Body */}
        <div style={{ padding: '24px', overflowY: 'auto', flex: 1, fontSize: '0.86rem', lineHeight: '1.6', color: 'var(--text-secondary)' }}>
          
          {/* ========================================================================= */}
          {/* TAB 1: QUICKSTART (HELM & YAML) */}
          {/* ========================================================================= */}
          {activeDocTab === 'quickstart' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
              <div style={{ background: 'rgba(16, 185, 129, 0.1)', border: '1px solid rgba(16, 185, 129, 0.3)', borderRadius: '10px', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#34D399', fontWeight: 700, fontSize: '0.9rem', marginBottom: '4px' }}>
                  <CheckCircle2 size={16} />
                  Production Cloud Standard (AWS EKS • Google GKE • Azure AKS • OpenShift)
                </div>
                <p style={{ fontSize: '0.82rem', color: '#D1FAE5', margin: 0 }}>
                  Deploy the lightweight ZELQORA Agent into any CNCF Kubernetes cluster using Helm 3 or a single kubectl manifest. It begins streaming telemetry in &lt; 5 seconds.
                </p>
              </div>

              {/* Step 1: Helm Install */}
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                  <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700 }}>Option A: Production Helm 3 Installation</h4>
                  <span style={{ fontSize: '0.72rem', color: 'var(--accent-purple)', background: 'rgba(139, 92, 246, 0.15)', padding: '2px 8px', borderRadius: '4px', fontWeight: 600 }}>Recommended</span>
                </div>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  # Install or upgrade the ZELQORA outbound agent chart<br />
                  helm upgrade --install k8s-pulse-agent ./charts/k8s-pulse-agent \<br />
                  &nbsp;&nbsp;--namespace zelqora-system --create-namespace \<br />
                  &nbsp;&nbsp;--set saasUrl="https://your-zelqora-host.example.com" \<br />
                  &nbsp;&nbsp;--set clusterToken="&lt;YOUR_CLUSTER_AGENT_TOKEN&gt;" \<br />
                  &nbsp;&nbsp;--set clusterId="&lt;YOUR_CLUSTER_ID&gt;" \<br />
                  &nbsp;&nbsp;--set clusterName="Production-EKS-Cluster" \<br />
                  &nbsp;&nbsp;--set rbac.profile="remediation"
                  <button 
                    onClick={() => copyToClipboard('helm upgrade --install k8s-pulse-agent ./charts/k8s-pulse-agent \\\n  --namespace zelqora-system --create-namespace \\\n  --set saasUrl="https://your-zelqora-host.example.com" \\\n  --set clusterToken="<YOUR_CLUSTER_AGENT_TOKEN>" \\\n  --set clusterId="<YOUR_CLUSTER_ID>" \\\n  --set clusterName="Production-EKS-Cluster" \\\n  --set rbac.profile="remediation"', 'helm')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 10px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'helm' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'helm' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '6px' }}>
                  💡 Unique tokens (<code style={{ color: 'var(--accent-purple)' }}>zq_live_...</code>) can be generated per-cluster in the <strong>Add Cluster → Outbound Agent</strong> modal.
                </p>
              </div>

              {/* Step 2: Zero-Dependency Python Agent Download */}
              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700, marginBottom: '8px' }}>Option B: 1-Liner Standalone Agent (No Helm Required)</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  curl -fsSL http://127.0.0.1:8000/agent.py -o agent.py && python3 agent.py --url="http://127.0.0.1:8000" --token="&lt;YOUR_CLUSTER_AGENT_TOKEN&gt;" --cluster="Production-Cluster"
                  <button 
                    onClick={() => copyToClipboard('curl -fsSL http://127.0.0.1:8000/agent.py -o agent.py && python3 agent.py --url="http://127.0.0.1:8000" --token="<YOUR_CLUSTER_AGENT_TOKEN>" --cluster="Production-Cluster"', 'kapply')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 10px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'kapply' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'kapply' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              {/* Step 3: Verification */}
              <div style={{ background: '#0F172A', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '12px' }}>
                <span style={{ fontWeight: 700, color: '#38BDF8', fontSize: '0.82rem' }}>✅ Verify Agent Status:</span>
                <div style={{ fontFamily: 'monospace', fontSize: '0.78rem', color: '#E2E8F0', marginTop: '4px' }}>
                  kubectl get pods -n zelqora-system -l app=k8s-pulse-agent
                </div>
              </div>
            </div>
          )}

          {/* ========================================================================= */}
          {/* TAB 2: LOCAL & KUBECONFIG (KinD / Minikube) */}
          {/* ========================================================================= */}
          {activeDocTab === 'local_kubeconfig' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
              <div style={{ background: 'rgba(59, 130, 246, 0.1)', border: '1px solid rgba(59, 130, 246, 0.3)', borderRadius: '10px', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#60A5FA', fontWeight: 700, fontSize: '0.9rem', marginBottom: '4px' }}>
                  <Server size={16} />
                  Local Development & Offline Demo Cluster
                </div>
                <p style={{ fontSize: '0.82rem', color: '#DBEAFE', margin: 0 }}>
                  Test ZELQORA locally with a real CNCF Kubernetes cluster (KinD) featuring simulated live OOMKilled and CrashLoopBackOff incidents.
                </p>
              </div>

              {/* Step 1: Prerequisites */}
              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700, marginBottom: '8px' }}>Step 1: Open Docker Desktop</h4>
                <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0 }}>
                  Make sure <strong>Docker Desktop</strong> is open on your workstation (bottom-left indicator says <em>Engine running</em>).
                </p>
              </div>

              {/* Step 2: Start KinD Cluster */}
              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700, marginBottom: '8px' }}>Step 2: Start the Live Kubernetes Cluster</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  npm run k8s:live
                  <button 
                    onClick={() => copyToClipboard('npm run k8s:live', 'k8slive')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 10px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'k8slive' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'k8slive' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '4px' }}>
                  Takes ~15 seconds. Creates the cluster <code style={{ color: '#38BDF8' }}>zelqora-dev-fleet</code> and deploys live failing pods (<code style={{ color: '#EF4444' }}>auth-api</code> Exit 1 & <code style={{ color: '#EF4444' }}>payment-processor</code> OOMKilled).
                </p>
              </div>

              {/* Step 3: Stream Live Telemetry */}
              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700, marginBottom: '8px' }}>Step 3: Connect the Outbound Agent</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  npm run agent:live
                  <button 
                    onClick={() => copyToClipboard('npm run agent:live', 'agentlive')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 10px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'agentlive' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'agentlive' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '4px' }}>
                  Or run manually: <code style={{ color: '#A7F3D0' }}>python agent.py --cluster="Local KinD Fleet" --url=http://127.0.0.1:8000</code>
                </p>
              </div>

              {/* Step 4: Stop Cluster */}
              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700, marginBottom: '8px' }}>Step 4: Stop & Free RAM (When Finished)</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  npm run k8s:stop
                  <button 
                    onClick={() => copyToClipboard('npm run k8s:stop', 'k8sstop')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 10px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'k8sstop' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'k8sstop' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              {/* Zero-Docker Sandbox Callout */}
              <div style={{ background: 'rgba(34, 197, 94, 0.08)', border: '1px solid rgba(34, 197, 94, 0.25)', borderRadius: '8px', padding: '14px' }}>
                <span style={{ fontWeight: 700, color: '#34D399', fontSize: '0.85rem' }}>✨ No Docker or Virtualization on your PC?</span>
                <p style={{ fontSize: '0.8rem', color: '#D1FAE5', margin: '4px 0 0 0' }}>
                  Click <strong>+ Add Cluster → Demo Sandbox</strong> on the dashboard to immediately launch an interactive 3-node simulation with 1-click self-healing and AI diagnostics with zero hardware requirements.
                </p>
              </div>
            </div>
          )}

          {/* ========================================================================= */}
          {/* TAB 3: PRIVATE VNET & AIRGAP AGENT */}
          {/* ========================================================================= */}
          {activeDocTab === 'agent_egress' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
              <div style={{ background: 'rgba(139, 92, 246, 0.1)', border: '1px solid rgba(139, 92, 246, 0.3)', borderRadius: '10px', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#C084FC', fontWeight: 700, fontSize: '0.9rem', marginBottom: '4px' }}>
                  <Shield size={16} />
                  Zero Inbound Ports Security Architecture (Outbound Egress Only)
                </div>
                <p style={{ fontSize: '0.82rem', color: '#EDE9FE', margin: 0 }}>
                  For private corporate VPCs, on-prem bare-metal, and air-gapped clusters. The agent only makes <strong>outbound HTTPS POST requests</strong> to the ZELQORA cloud. No firewall modifications or open ports needed.
                </p>
              </div>

              {/* Step 1: Run Python Daemon */}
              <div>
                <h4 style={{ color: '#FFFFFF', fontSize: '0.95rem', fontWeight: 700, marginBottom: '8px' }}>Run Zero-Dependency Python Daemon (`agent.py`):</h4>
                <div style={{ position: 'relative', background: '#070A12', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px', fontFamily: 'monospace', fontSize: '0.82rem', color: '#A7F3D0' }}>
                  python3 agent.py \<br />
                  &nbsp;&nbsp;--cluster="Private-VPC-Fleet" \<br />
                  &nbsp;&nbsp;--url="http://127.0.0.1:8000" \<br />
                  &nbsp;&nbsp;--token="&lt;YOUR_CLUSTER_AGENT_TOKEN&gt;" \<br />
                  &nbsp;&nbsp;--interval=10
                  <button 
                    onClick={() => copyToClipboard('python3 agent.py --cluster="Private-VPC-Fleet" --url="http://127.0.0.1:8000" --token="<YOUR_CLUSTER_AGENT_TOKEN>" --interval=10', 'pyagent')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(255,255,255,0.1)', border: 'none', color: '#FFFFFF', padding: '4px 10px', borderRadius: '6px', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: '0.75rem' }}
                  >
                    {copiedSnippet === 'pyagent' ? <Check size={12} color="#10B981" /> : <Copy size={12} />}
                    {copiedSnippet === 'pyagent' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              {/* Explaining CLI Arguments */}
              <div style={{ background: '#0F172A', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '14px' }}>
                <h5 style={{ color: '#FFFFFF', fontSize: '0.82rem', fontWeight: 700, marginBottom: '8px' }}>CLI Parameter Reference:</h5>
                <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '0.78rem', color: 'var(--text-muted)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <li><code style={{ color: '#38BDF8' }}>--cluster</code>: The display name shown in your 3D Galaxy Orbit HUD.</li>
                  <li><code style={{ color: '#38BDF8' }}>--url</code>: The Zelqora cloud backend URL (e.g. <code style={{ color: '#A7F3D0' }}>https://zelqora.yourcompany.com</code>).</li>
                  <li><code style={{ color: '#38BDF8' }}>--token</code>: Dynamic SHA-256 token issued in the Add Cluster modal.</li>
                  <li><code style={{ color: '#38BDF8' }}>--interval</code>: Telemetry push frequency in seconds (default: 15s).</li>
                </ul>
              </div>

              {/* Two-Way Remediation Loop */}
              <div style={{ background: 'rgba(59, 130, 246, 0.08)', border: '1px solid rgba(59, 130, 246, 0.25)', borderRadius: '8px', padding: '12px' }}>
                <span style={{ fontWeight: 700, color: '#60A5FA', fontSize: '0.82rem' }}>⚡ Two-Way Remote Self-Healing:</span>
                <p style={{ fontSize: '0.8rem', color: '#DBEAFE', margin: '4px 0 0 0' }}>
                  During each push cycle, the agent automatically receives approved <strong>1-Click Self-Healing Tasks</strong> (memory scaling, rolling restarts, deployment rollbacks) and executes them natively using local <code style={{ color: '#A7F3D0' }}>kubectl</code>.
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
    </Modal>
  );
}
