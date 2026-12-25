import React, { useState } from 'react';
import { BookOpen, Copy, Check, Terminal, Shield, Server, ArrowRight, Zap, CheckCircle2 } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import Modal from './Modal';
import useSystemStatus from '../hooks/useSystemStatus';
import { helmInstallCommand, standaloneAgentCommand, tokenSecretCommand } from '../utils/agentInstall';

// The token is typed at a hidden prompt into a Secret: never put in a command line (shell history, process list).
const DOCS_HELM_CMD = [
  tokenSecretCommand(),
  helmInstallCommand({
    saasUrl: 'https://your-zelqora-host.example.com',
    clusterId: '<YOUR_CLUSTER_ID>',
    clusterName: 'Production-EKS-Cluster',
    profile: 'readonly',
    multiline: true,
  }),
].join('\n');

const DOCS_STANDALONE_CMD = standaloneAgentCommand({ saasUrl: 'http://127.0.0.1:8000', clusterName: 'Production-Cluster' });
const DOCS_DAEMON_CMD = standaloneAgentCommand({ saasUrl: 'http://127.0.0.1:8000', clusterName: 'Private-VPC-Fleet', interval: 10 });

const renderLines = (cmd) => cmd.split('\n').map((line, i) => (
  <React.Fragment key={i}>{line.replace(/^ {2}/, '\u00a0\u00a0')}<br /></React.Fragment>
));

export default function DocsModal({ onClose }) {
  const [activeDocTab, setActiveDocTab] = useState('quickstart');
  const [copiedSnippet, setCopiedSnippet] = useState(null);
  const { apiDocs } = useSystemStatus();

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
        background: 'var(--color-ink-850)',
        border: '1px solid rgba(var(--rgb-violet-500), 0.45)',
        padding: '0',
        overflow: 'hidden'
      }}
      headerStyle={{
        background: 'var(--color-slate-900)',
        padding: '16px 24px',
        borderBottom: '1px solid var(--border-color)',
        marginBottom: 0
      }}
      headerContent={(
        <div className="zq-row-md">
          <div style={{
            width: '34px',
            height: '34px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--accent-soft)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
            <BookOpen size={18} color="var(--color-white)" />
          </div>
          <div>
            <h3 id="docs-modal-title" style={{ fontSize: 'var(--text-lg)', color: 'var(--color-white)', fontWeight: 700, fontFamily: 'var(--font-heading)' }}>
              ZELQORA Setup & Live Cluster Manual
            </h3>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
              Step-by-step connection guides for cloud, local and private clusters
            </p>
          </div>
        </div>
      )}
    >

        {/* Tab Navigation */}
        <div style={{ display: 'flex', borderBottom: '1px solid var(--border-color)', background: 'var(--color-ink-900)' }}>
          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('quickstart'); }}
            style={{
              flex: 1,
              padding: '13px 16px',
              background: activeDocTab === 'quickstart' ? 'rgba(var(--rgb-violet-500), 0.15)' : 'transparent',
              border: 'none',
              borderBottom: `2px solid ${activeDocTab === 'quickstart' ? 'var(--color-violet-500)' : 'transparent'}`,
              color: activeDocTab === 'quickstart' ? 'var(--color-white)' : 'var(--text-muted)',
              fontSize: 'var(--text-sm)',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              transition: 'all 0.15s ease'
            }}
          >
            <Zap size={16} color={activeDocTab === 'quickstart' ? 'var(--color-violet-500)' : 'var(--text-muted)'} />
            1. Quickstart (Helm / Script)
          </button>

          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('local_kubeconfig'); }}
            style={{
              flex: 1,
              padding: '13px 16px',
              background: activeDocTab === 'local_kubeconfig' ? 'rgba(var(--rgb-violet-500), 0.15)' : 'transparent',
              border: 'none',
              borderBottom: `2px solid ${activeDocTab === 'local_kubeconfig' ? 'var(--color-violet-500)' : 'transparent'}`,
              color: activeDocTab === 'local_kubeconfig' ? 'var(--color-white)' : 'var(--text-muted)',
              fontSize: 'var(--text-sm)',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              transition: 'all 0.15s ease'
            }}
          >
            <Server size={16} color={activeDocTab === 'local_kubeconfig' ? 'var(--color-violet-500)' : 'var(--text-muted)'} />
            2. Local & Kubeconfig (KinD)
          </button>

          <button 
            onClick={() => { soundFx.playClick(); setActiveDocTab('agent_egress'); }}
            style={{
              flex: 1,
              padding: '13px 16px',
              background: activeDocTab === 'agent_egress' ? 'rgba(var(--rgb-violet-500), 0.15)' : 'transparent',
              border: 'none',
              borderBottom: `2px solid ${activeDocTab === 'agent_egress' ? 'var(--color-violet-500)' : 'transparent'}`,
              color: activeDocTab === 'agent_egress' ? 'var(--color-white)' : 'var(--text-muted)',
              fontSize: 'var(--text-sm)',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              transition: 'all 0.15s ease'
            }}
          >
            <Shield size={16} color={activeDocTab === 'agent_egress' ? 'var(--color-violet-500)' : 'var(--text-muted)'} />
            3. Private Networks (Agent Script)
          </button>
        </div>

        {/* Content Body */}
        <div style={{ padding: '24px', overflowY: 'auto', flex: 1, fontSize: 'var(--text-sm)', lineHeight: '1.6', color: 'var(--text-secondary)' }}>
          
          {/* ========================================================================= */}
          {/* TAB 1: QUICKSTART (HELM & SCRIPT) */}
          {/* ========================================================================= */}
          {activeDocTab === 'quickstart' && (
            <div className="zq-stack-lg">
              <div style={{ background: 'rgba(var(--rgb-emerald-500), 0.1)', border: '1px solid rgba(var(--rgb-emerald-500), 0.3)', borderRadius: 'var(--radius-sm)', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-emerald-400)', fontWeight: 700, fontSize: 'var(--text-base)', marginBottom: '4px' }}>
                  <CheckCircle2 size={16} />
                  Production clusters (AWS EKS • Google GKE • Azure AKS • self-managed)
                </div>
                <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-emerald-100)', margin: 0 }}>
                  Install the ZELQORA agent with Helm 3, or run it as a Python script. It sends its first report when it starts, then one every 30 seconds (every 15 as a script).
                </p>
              </div>

              {/* Step 1: Helm Install */}
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                  <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700 }}>Option A: Production Helm 3 Installation</h4>
                  <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--accent-purple-text)', background: 'rgba(var(--rgb-violet-500), 0.15)', padding: '2px 8px', borderRadius: 'var(--radius-sm)', fontWeight: 600 }}>Recommended</span>
                </div>
                <div style={{ position: 'relative', background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)' }}>
                  # Store the token in a Secret (pasted at a hidden prompt), then install the signed OCI chart from GHCR<br />
                  {renderLines(DOCS_HELM_CMD)}
                  <button 
                    onClick={() => copyToClipboard(DOCS_HELM_CMD, 'helm')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(var(--rgb-white), 0.1)', border: 'none', color: 'var(--color-white)', padding: '4px 10px', borderRadius: 'var(--radius-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: 'var(--text-2xs)' }}
                  >
                    {copiedSnippet === 'helm' ? <Check size={12} color="var(--color-emerald-500)" /> : <Copy size={12} />}
                    {copiedSnippet === 'helm' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', marginTop: '6px' }}>
                  Unique tokens (<code style={{ color: 'var(--accent-purple-text)' }}>zq_live_...</code>) are issued per cluster: <strong>Clusters → + Connect Cluster → Outbound Agent</strong>. It also shows these commands filled in for your cluster.
                  The agent installs read-only: to let it apply fixes, set <code>rbac.profile=remediation-namespaced</code> with
                  {' '}<code>{"rbac.remediationNamespaces={payments,web}"}</code>, or <code>rbac.profile=remediation</code> for every namespace.
                  Both also need <code>actionSigningPublicKey</code>, which the commands in <strong>+ Connect Cluster</strong> include.
                </p>
              </div>

              {/* Step 2: Zero-Dependency Python Agent Download */}
              <div>
                <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700, marginBottom: '8px' }}>Option B: 1-Liner Standalone Agent (No Helm Required)</h4>
                <div style={{ position: 'relative', background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)' }}>
                  {renderLines(DOCS_STANDALONE_CMD)}
                  <button 
                    onClick={() => copyToClipboard(DOCS_STANDALONE_CMD, 'kapply')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(var(--rgb-white), 0.1)', border: 'none', color: 'var(--color-white)', padding: '4px 10px', borderRadius: 'var(--radius-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: 'var(--text-2xs)' }}
                  >
                    {copiedSnippet === 'kapply' ? <Check size={12} color="var(--color-emerald-500)" /> : <Copy size={12} />}
                    {copiedSnippet === 'kapply' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              {/* Step 3: Verification */}
              <div style={{ background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
                <span style={{ fontWeight: 700, color: 'var(--color-cyan-400)', fontSize: 'var(--text-xs)' }}>Verify Agent Status:</span>
                <div style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-slate-200)', marginTop: '4px' }}>
                  kubectl get pods -n zelqora-system -l app=zelqora-agent
                </div>
              </div>
            </div>
          )}

          {/* ========================================================================= */}
          {/* TAB 2: LOCAL & KUBECONFIG (KinD / Minikube) */}
          {/* ========================================================================= */}
          {activeDocTab === 'local_kubeconfig' && (
            <div className="zq-stack-lg">
              <div style={{ background: 'rgba(var(--rgb-cyan-500), 0.1)', border: '1px solid rgba(var(--rgb-cyan-500), 0.3)', borderRadius: 'var(--radius-sm)', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-cyan-400)', fontWeight: 700, fontSize: 'var(--text-base)', marginBottom: '4px' }}>
                  <Server size={16} />
                  Local Development & Offline Demo Cluster
                </div>
                <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-blue-100)', margin: 0 }}>
                  Test ZELQORA locally with a real CNCF Kubernetes cluster (KinD) featuring simulated live OOMKilled and CrashLoopBackOff incidents.
                </p>
              </div>

              {/* Step 1: Prerequisites */}
              <div>
                <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700, marginBottom: '8px' }}>Step 1: Open Docker Desktop</h4>
                <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)', margin: 0 }}>
                  Make sure <strong>Docker Desktop</strong> is open on your workstation (bottom-left indicator says <em>Engine running</em>).
                </p>
              </div>

              {/* Step 2: Start KinD Cluster */}
              <div>
                <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700, marginBottom: '8px' }}>Step 2: Start the Live Kubernetes Cluster</h4>
                <div style={{ position: 'relative', background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)' }}>
                  npm run k8s:live
                  <button 
                    onClick={() => copyToClipboard('npm run k8s:live', 'k8slive')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(var(--rgb-white), 0.1)', border: 'none', color: 'var(--color-white)', padding: '4px 10px', borderRadius: 'var(--radius-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: 'var(--text-2xs)' }}
                  >
                    {copiedSnippet === 'k8slive' ? <Check size={12} color="var(--color-emerald-500)" /> : <Copy size={12} />}
                    {copiedSnippet === 'k8slive' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', marginTop: '4px' }}>
                  Takes ~15 seconds. Creates the cluster <code style={{ color: 'var(--color-cyan-400)' }}>zelqora-dev-fleet</code> and deploys live failing pods (<code style={{ color: 'var(--color-red-500)' }}>auth-api</code> Exit 1 & <code style={{ color: 'var(--color-red-500)' }}>payment-processor</code> OOMKilled).
                </p>
              </div>

              {/* Step 3: Stream Live Telemetry */}
              <div>
                <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700, marginBottom: '8px' }}>Step 3: Connect the Outbound Agent</h4>
                <div style={{ position: 'relative', background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)' }}>
                  npm run agent:live
                  <button 
                    onClick={() => copyToClipboard('npm run agent:live', 'agentlive')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(var(--rgb-white), 0.1)', border: 'none', color: 'var(--color-white)', padding: '4px 10px', borderRadius: 'var(--radius-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: 'var(--text-2xs)' }}
                  >
                    {copiedSnippet === 'agentlive' ? <Check size={12} color="var(--color-emerald-500)" /> : <Copy size={12} />}
                    {copiedSnippet === 'agentlive' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <p style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', marginTop: '4px' }}>
                  Or run manually: <code style={{ color: 'var(--color-emerald-200)' }}>python agent.py --cluster="Local KinD Fleet" --url=http://127.0.0.1:8000</code>
                </p>
              </div>

              {/* Step 4: Stop Cluster */}
              <div>
                <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700, marginBottom: '8px' }}>Step 4: Stop & Free RAM (When Finished)</h4>
                <div style={{ position: 'relative', background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)' }}>
                  npm run k8s:stop
                  <button 
                    onClick={() => copyToClipboard('npm run k8s:stop', 'k8sstop')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(var(--rgb-white), 0.1)', border: 'none', color: 'var(--color-white)', padding: '4px 10px', borderRadius: 'var(--radius-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: 'var(--text-2xs)' }}
                  >
                    {copiedSnippet === 'k8sstop' ? <Check size={12} color="var(--color-emerald-500)" /> : <Copy size={12} />}
                    {copiedSnippet === 'k8sstop' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              {/* Zero-Docker Sandbox Callout */}
              <div style={{ background: 'rgba(var(--rgb-green-500), 0.08)', border: '1px solid rgba(var(--rgb-green-500), 0.25)', borderRadius: 'var(--radius-sm)', padding: '14px' }}>
                <span style={{ fontWeight: 700, color: 'var(--color-emerald-400)', fontSize: 'var(--text-sm)' }}>No Docker or Virtualization on your PC?</span>
                <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-emerald-100)', margin: '4px 0 0 0' }}>
                  Click <strong>+ Connect Cluster → Demo Sandbox</strong> on the Clusters page to immediately launch an interactive 3-node simulation with 1-click self-healing and AI diagnostics with zero hardware requirements.
                </p>
              </div>
            </div>
          )}

          {/* ========================================================================= */}
          {/* TAB 3: PRIVATE NETWORKS (AGENT SCRIPT) */}
          {/* ========================================================================= */}
          {activeDocTab === 'agent_egress' && (
            <div className="zq-stack-lg">
              <div style={{ background: 'rgba(var(--rgb-violet-500), 0.1)', border: '1px solid rgba(var(--rgb-violet-500), 0.3)', borderRadius: 'var(--radius-sm)', padding: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-purple-400)', fontWeight: 700, fontSize: 'var(--text-base)', marginBottom: '4px' }}>
                  <Shield size={16} />
                  Zero Inbound Ports Security Architecture (Outbound Egress Only)
                </div>
                <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-violet-100)', margin: 0 }}>
                  For clusters in private networks and on-premises. The agent only makes <strong>outbound HTTPS requests</strong> to your ZELQORA address, so no port has to be opened to the cluster. If your firewall limits outgoing traffic, allow that address. A fully air-gapped cluster, with no route to ZELQORA, can&apos;t be connected.
                </p>
              </div>

              {/* Step 1: Run Python Daemon */}
              <div>
                <h4 style={{ color: 'var(--color-white)', fontSize: 'var(--text-base)', fontWeight: 700, marginBottom: '8px' }}>Run Zero-Dependency Python Daemon (`agent.py`):</h4>
                <div style={{ position: 'relative', background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px', fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)' }}>
                  {renderLines(DOCS_DAEMON_CMD)}
                  <button 
                    onClick={() => copyToClipboard(DOCS_DAEMON_CMD, 'pyagent')}
                    style={{ position: 'absolute', top: '10px', right: '10px', background: 'rgba(var(--rgb-white), 0.1)', border: 'none', color: 'var(--color-white)', padding: '4px 10px', borderRadius: 'var(--radius-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px', fontSize: 'var(--text-2xs)' }}
                  >
                    {copiedSnippet === 'pyagent' ? <Check size={12} color="var(--color-emerald-500)" /> : <Copy size={12} />}
                    {copiedSnippet === 'pyagent' ? 'Copied' : 'Copy'}
                  </button>
                </div>
              </div>

              {/* Explaining CLI Arguments */}
              <div style={{ background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', borderRadius: 'var(--radius-sm)', padding: '14px' }}>
                <h5 style={{ color: 'var(--color-white)', fontSize: 'var(--text-xs)', fontWeight: 700, marginBottom: '8px' }}>CLI Parameter Reference:</h5>
                <ul style={{ margin: 0, paddingLeft: '18px', fontSize: 'var(--text-xs)', color: 'var(--text-muted)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <li><code style={{ color: 'var(--color-cyan-400)' }}>--cluster</code>: The display name shown in your 3D Galaxy Orbit HUD.</li>
                  <li><code style={{ color: 'var(--color-cyan-400)' }}>--url</code>: The Zelqora cloud backend URL (e.g. <code style={{ color: 'var(--color-emerald-200)' }}>https://zelqora.yourcompany.com</code>).</li>
                  <li><code style={{ color: 'var(--color-cyan-400)' }}>CLUSTER_TOKEN</code> (environment variable): the per-cluster token issued by + Connect Cluster. Don&apos;t pass it with <code>--token</code>: command lines are kept in shell history and shown in the process list.</li>
                  <li><code style={{ color: 'var(--color-cyan-400)' }}>--interval</code>: Telemetry push frequency in seconds (default: 15s).</li>
                </ul>
              </div>

              {/* Two-Way Remediation Loop */}
              <div style={{ background: 'rgba(var(--rgb-cyan-500), 0.08)', border: '1px solid rgba(var(--rgb-cyan-500), 0.25)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
                <span style={{ fontWeight: 700, color: 'var(--color-cyan-400)', fontSize: 'var(--text-xs)' }}>Two-Way Remote Self-Healing:</span>
                <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-blue-100)', margin: '4px 0 0 0' }}>
                  During each push cycle, the agent automatically receives approved <strong>1-Click Self-Healing Tasks</strong> (memory scaling, rolling restarts, deployment rollbacks) and executes them natively using local <code style={{ color: 'var(--color-emerald-200)' }}>kubectl</code>.
                </p>
              </div>
            </div>
          )}

        </div>

        {/* Modal Footer: the API's own documentation, on servers that have it */}
        {apiDocs && <div style={{
          background: 'var(--color-slate-900)',
          padding: '14px 24px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          borderTop: '1px solid var(--border-color)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
            <Terminal size={14} color="var(--color-cyan-400)" />
            <span>Interactive OpenAPI 3.0 & Swagger Engine</span>
          </div>
          <a
            href="/docs"
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => soundFx.playClick()}
            style={{
              padding: '6px 14px',
              background: 'var(--accent)',
              color: 'var(--on-accent)',
              borderRadius: 'var(--radius-sm)',
              textDecoration: 'none',
              fontSize: 'var(--text-xs)',
              fontWeight: 700,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
            }}
          >
            <span>Open Swagger API Portal (/docs)</span>
            <ArrowRight size={14} />
          </a>
        </div>}
    </Modal>
  );
}
