import React, { useState, useMemo } from 'react';
import { 
  Search, 
  HelpCircle, 
  ShieldCheck, 
  Zap, 
  Globe, 
  DollarSign, 
  Bot, 
  Rocket, 
  ChevronDown, 
  ChevronUp, 
  Copy, 
  Check, 
  Terminal, 
  ExternalLink,
  MessageSquare,
  Lock,
  Cpu,
  Layers,
  Server
} from 'lucide-react';
import { soundFx } from '../utils/audioFx';

const FAQ_DATA = [
  // 1. GETTING STARTED
  {
    id: 'connect-first-cluster',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(59, 130, 246, 0.2)',
    badgeBorder: 'rgba(59, 130, 246, 0.4)',
    badgeText: '#60A5FA',
    question: 'How do I connect my first Kubernetes cluster in under 60 seconds?',
    tags: ['quickstart', 'helm', 'agent', 'yaml', 'connect', 'setup'],
    answer: `You can connect any Kubernetes cluster across AWS EKS, Azure AKS, Google GKE, OpenShift, or local KinD using 3 flexible methods:`,
    steps: [
      {
        title: 'Option A: Zero-Dependency Python Daemon (Easiest for Local / KinD)',
        code: 'python agent.py --cluster="My-Cluster" --url=http://127.0.0.1:8000/api/v1/telemetry/push'
      },
      {
        title: 'Option B: Production Helm 3 Chart',
        code: 'helm repo add zelqora https://charts.zelqora.io\nhelm install zelqora-agent zelqora/k8s-pulse --set zelqora.endpoint="https://your-zelqora.app/api/v1/telemetry/push" --set zelqora.token="<YOUR_TOKEN>"'
      },
      {
        title: 'Option C: Standalone Kubernetes Manifest',
        code: 'kubectl apply -f https://raw.githubusercontent.com/a1exxx779/saaS-future-project/main/deploy/agent-daemonset.yaml'
      }
    ],
    tip: 'Once started, your cluster appears in your 3D Galaxy view in under 5 seconds.'
  },
  {
    id: 'demo-sandbox',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(59, 130, 246, 0.2)',
    badgeBorder: 'rgba(59, 130, 246, 0.4)',
    badgeText: '#60A5FA',
    question: 'What if I do not have a live Kubernetes cluster or Docker running on my machine?',
    tags: ['demo', 'sandbox', 'testing', 'simulation', 'mock'],
    answer: `You can use the built-in **1-Click Demo Sandbox** mode. Click **"+ Add Cluster"** in the top right header, select the **"Demo Sandbox"** tab, and click **"Launch Demo Cluster"**.`,
    tip: 'This launches an instant interactive simulation with live node metrics, simulated pod crash loops, and AI diagnostics with zero hardware requirements.'
  },
  {
    id: '3d-galaxy-navigation',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(59, 130, 246, 0.2)',
    badgeBorder: 'rgba(59, 130, 246, 0.4)',
    badgeText: '#60A5FA',
    question: 'How do I navigate the 3D Galaxy View and search for specific clusters?',
    tags: ['3d', 'galaxy', 'controls', 'orbit', 'navigation', 'search'],
    answer: `The 3D Universe HUD provides full spatial navigation across all connected infrastructure:`,
    bulletPoints: [
      '**Rotate Camera:** Click and drag anywhere on the 3D canvas with your mouse.',
      '**Hover Tooltip:** Hover over any cluster planet to inspect its real-time nodes, total pods, and active crash loops.',
      '**Select & Inspect:** Click directly on any planet to open the full Telemetry Inspector modal.',
      '**Instant Search:** Use the search dock at the bottom to filter planets by name, cloud provider, or health status.'
    ]
  },
  {
    id: 'health-colors',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(59, 130, 246, 0.2)',
    badgeBorder: 'rgba(59, 130, 246, 0.4)',
    badgeText: '#60A5FA',
    question: 'What do the cluster health colors (Green, Amber, Red) mean?',
    tags: ['status', 'colors', 'health', 'warning', 'critical', 'healthy'],
    answer: `Cluster badges and 3D planet glows dynamically reflect real-time infrastructure state:`,
    bulletPoints: [
      '🟢 **Healthy (Green):** 100% of nodes are in Ready state and 0 pods are failing across all namespaces.',
      '🟡 **Warning (Amber):** Minor non-critical issue detected (1–2 pods in restart loop, or agent heartbeat temporarily delayed).',
      '🔴 **Critical (Red):** Severe outage risk detected (multiple pods in CrashLoopBackOff, memory OOMKilled, or node offline).'
    ]
  },
  {
    id: 'web-terminal',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(59, 130, 246, 0.2)',
    badgeBorder: 'rgba(59, 130, 246, 0.4)',
    badgeText: '#60A5FA',
    question: 'Can I execute manual kubectl commands directly from ZELQORA?',
    tags: ['terminal', 'kubectl', 'shell', 'cli', 'debug'],
    answer: `**Yes.** Click **"Terminal"** in the top navigation bar to open the **ZELQORA Fleet Shell**. You can inspect running pods across namespaces, view live logs, and test remediation commands without needing SSH access or local kubectl installation.`,
    steps: [
      {
        title: 'Example Terminal Commands',
        code: 'kubectl get pods -A\nkubectl describe pod payment-service -n production\nself-heal cluster-01'
      }
    ]
  },

  // 2. SECURITY & RBAC
  {
    id: 'rce-backdoor-security',
    category: 'security',
    categoryLabel: '🔒 Security & RBAC',
    badgeColor: 'rgba(16, 185, 129, 0.2)',
    badgeBorder: 'rgba(16, 185, 129, 0.4)',
    badgeText: '#34D399',
    question: 'Is the Outbound Push Agent a security risk or backdoor for Remote Code Execution (RCE)?',
    tags: ['security', 'rce', 'backdoor', 'ciso', 'infosec', 'whitelist'],
    answer: `**No.** ZELQORA enforces a strict, non-evaluating action whitelist. The in-cluster agent physically cannot execute arbitrary shell commands, scripts, or \`kubectl exec\`. It only accepts three hardcoded operational actions:`,
    bulletPoints: [
      '**1. \`rollout restart\`:** Graceful, zero-downtime container recycling using native Kubernetes rolling restart.',
      '**2. \`set resources\`:** Safely scaling container memory or CPU limits to remediate active OOM crashes.',
      '**3. \`rollout undo\`:** Rolling back a failed deployment to its previous stable revision.'
    ],
    tip: 'All outbound communication is strictly authenticated with per-cluster SHA-256 tokens over TLS 1.3.'
  },
  {
    id: 'secrets-and-pii',
    category: 'security',
    categoryLabel: '🔒 Security & RBAC',
    badgeColor: 'rgba(16, 185, 129, 0.2)',
    badgeBorder: 'rgba(16, 185, 129, 0.4)',
    badgeText: '#34D399',
    question: 'Does ZELQORA have access to our Kubernetes Secrets, ConfigMaps, or Customer Data?',
    tags: ['secrets', 'privacy', 'pii', 'gdpr', 'rbac', 'configmaps'],
    answer: `**Zero access.** The ZELQORA agent operates under a scoped, least-privilege Kubernetes \`ClusterRole\`. It is explicitly forbidden from reading \`secrets\`, \`configmaps\`, database tables, or persistent volume storage payloads. Only high-level infrastructure telemetry (pod status, restart counts, crash exit codes like 137, and node CPU/memory gauges) is collected.`
  },
  {
    id: 'outbound-vs-inbound',
    category: 'security',
    categoryLabel: '🔒 Security & RBAC',
    badgeColor: 'rgba(16, 185, 129, 0.2)',
    badgeBorder: 'rgba(16, 185, 129, 0.4)',
    badgeText: '#34D399',
    question: 'Why does ZELQORA use an Outbound-Only Egress architecture instead of Inbound APIs?',
    tags: ['egress', 'inbound', 'firewall', 'ports', 'vpn', 'nat'],
    answer: `Opening inbound firewall ports exposes your internal VPC to public IP port scanning, DDoS attacks, and unauthorized intrusion. Outbound-only polling is the **same enterprise security model used by Datadog, CrowdStrike, and GitHub Actions Runners**, ensuring your private VPC maintains **zero open listening ports** to the outside world.`
  },

  // 3. SELF-HEALING & AUTOMATION
  {
    id: 'self-healing-safeguards',
    category: 'self-healing',
    categoryLabel: '⚡ 1-Click Self-Healing',
    badgeColor: 'rgba(245, 158, 11, 0.2)',
    badgeBorder: 'rgba(245, 158, 11, 0.4)',
    badgeText: '#FBBF24',
    question: 'How does 1-Click Self-Healing prevent cascading outages or accidental downtime?',
    tags: ['self-healing', 'pdb', 'rolling', 'safeguards', 'blast-radius'],
    answer: `Every remediation action adheres to native Kubernetes resilience safeguards:`,
    bulletPoints: [
      '**Human-in-the-Loop Control:** Actions are queued for explicit engineer approval on the dashboard.',
      '**PodDisruptionBudget Compliance:** Rolling restarts respect your cluster\'s \`PodDisruptionBudgets\` (\`maxUnavailable: 25%\`), guaranteeing application availability during container cycling.',
      '**Anti-Flapping Backoff:** If a pod continues crashing after remediation, automated alerts trigger an exponential backoff to prevent restart loops.'
    ]
  },
  {
    id: 'gitops-argocd-drift',
    category: 'self-healing',
    categoryLabel: '⚡ 1-Click Self-Healing',
    badgeColor: 'rgba(245, 158, 11, 0.2)',
    badgeBorder: 'rgba(245, 158, 11, 0.4)',
    badgeText: '#FBBF24',
    question: 'How does ZELQORA interact with GitOps tools like ArgoCD or Flux?',
    tags: ['gitops', 'argocd', 'flux', 'drift', 'sync', 'git'],
    answer: `ZELQORA includes a built-in **GitOps Drift Sentinel**. If an emergency in-cluster change occurs (e.g. increasing a memory limit during an active OOM storm), ZELQORA flags the configuration drift against your target Git repository branch and provides the exact diff needed to synchronize your Git state.`
  },

  // 4. MULTI-CLOUD & CONNECTIVITY
  {
    id: 'airgapped-proxies',
    category: 'connectivity',
    categoryLabel: '🌐 Multi-Cloud & VNets',
    badgeColor: 'rgba(139, 92, 246, 0.2)',
    badgeBorder: 'rgba(139, 92, 246, 0.4)',
    badgeText: '#A78BFA',
    question: 'Can ZELQORA monitor air-gapped clusters, on-prem bare-metal, or strict corporate proxies?',
    tags: ['airgap', 'proxy', 'on-prem', 'bare-metal', 'vpc', 'nat'],
    answer: `**Yes.** Because the agent only requires standard outbound HTTPS (Port 443), it functions seamlessly behind corporate NATs, forward HTTP/HTTPS proxies (\`HTTP_PROXY\` / \`HTTPS_PROXY\`), and isolated private subnets with standard egress routing across AWS, Azure, GCP, and on-premise infrastructure.`
  },
  {
    id: 'agent-disconnect-sentinel',
    category: 'connectivity',
    categoryLabel: '🌐 Multi-Cloud & VNets',
    badgeColor: 'rgba(139, 92, 246, 0.2)',
    badgeBorder: 'rgba(139, 92, 246, 0.4)',
    badgeText: '#A78BFA',
    question: 'What happens when an agent loses network connectivity or powers down?',
    tags: ['heartbeat', 'sentinel', 'disconnect', 'offline', 'timeout'],
    answer: `ZELQORA operates a continuous **Heartbeat Liveness Sentinel**. If a cluster stops reporting telemetry past the configured heartbeat threshold, the platform dynamically flags the cluster as \`Disconnected (Heartbeat Lost)\` and broadcasts a real-time event to the dashboard and notification webhooks without requiring manual pinging.`
  },

  // 5. FINOPS & PERFORMANCE
  {
    id: 'finops-cost-calculation',
    category: 'finops',
    categoryLabel: '💰 FinOps Cost Engine',
    badgeColor: 'rgba(6, 182, 212, 0.2)',
    badgeBorder: 'rgba(6, 182, 212, 0.4)',
    badgeText: '#22D3EE',
    question: 'How does ZELQORA dynamically calculate FinOps Cloud Waste and Cost Leaks?',
    tags: ['finops', 'cost', 'waste', 'pvc', 'loadbalancer', 'savings'],
    answer: `The FinOps Radar dynamically evaluates live cluster state against provider resource rates:`,
    bulletPoints: [
      '**Unattached Persistent Volumes (PVCs):** Identifies provisioned storage disks not mounted by any running pod, calculating waste based on disk type and allocated capacity ($/GB/month).',
      '**Over-Provisioned Resource Requests:** Analyzes the delta between requested CPU/Memory limits versus actual container utilization.',
      '**Unused Cloud LoadBalancers:** Scans for cloud LoadBalancer services that have zero active backend pod endpoints.'
    ]
  },
  {
    id: 'agent-overhead',
    category: 'finops',
    categoryLabel: '💰 FinOps Cost Engine',
    badgeColor: 'rgba(6, 182, 212, 0.2)',
    badgeBorder: 'rgba(6, 182, 212, 0.4)',
    badgeText: '#22D3EE',
    question: 'What is the CPU and memory footprint of running the agent inside our cluster?',
    tags: ['overhead', 'cpu', 'memory', 'performance', 'footprint'],
    answer: `The agent is a zero-dependency, lightweight daemon written in native Python standard library:`,
    bulletPoints: [
      '**Memory Consumption:** Minimal execution footprint (sub-30MB).',
      '**CPU Consumption:** Less than 0.5% CPU (sleeps between scanning intervals).',
      '**Zero External Dependencies:** Requires no \`pip install\` or third-party binaries beyond standard \`kubectl\`.'
    ]
  },

  // 6. AI SRE COPILOT
  {
    id: 'ai-diagnostics-privacy',
    category: 'ai-copilot',
    categoryLabel: '🤖 AI SRE Copilot',
    badgeColor: 'rgba(236, 72, 153, 0.2)',
    badgeBorder: 'rgba(236, 72, 153, 0.4)',
    badgeText: '#F472B6',
    question: 'How does the AI Copilot diagnose root causes without reading application logs?',
    tags: ['ai', 'copilot', 'privacy', 'telemetry', 'rca', 'llm'],
    answer: `ZELQORA uses **Telemetry-Grounded Diagnostics**. Rather than ingesting sensitive application logs or customer payloads, the AI analyzes structured failure signatures: \`Pod Name + Namespace + Exit Code (e.g. OOM 137 / Error 1) + Last State Reason + Resource Limits vs Usage\`. This provides accurate root-cause identification while preserving 100% data privacy.`
  }
];

const CATEGORIES = [
  { id: 'all', label: 'All FAQs', icon: Layers, count: FAQ_DATA.length },
  { id: 'getting-started', label: '🚀 Getting Started', icon: Rocket, count: FAQ_DATA.filter(f => f.category === 'getting-started').length },
  { id: 'security', label: '🔒 Security & RBAC', icon: ShieldCheck, count: FAQ_DATA.filter(f => f.category === 'security').length },
  { id: 'self-healing', label: '⚡ Self-Healing', icon: Zap, count: FAQ_DATA.filter(f => f.category === 'self-healing').length },
  { id: 'connectivity', label: '🌐 Multi-Cloud', icon: Globe, count: FAQ_DATA.filter(f => f.category === 'connectivity').length },
  { id: 'finops', label: '💰 FinOps Radar', icon: DollarSign, count: FAQ_DATA.filter(f => f.category === 'finops').length },
  { id: 'ai-copilot', label: '🤖 AI Copilot', icon: Bot, count: FAQ_DATA.filter(f => f.category === 'ai-copilot').length },
];

export default function FaqPage({ onOpenCopilot, onOpenDocs }) {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('all');
  const [expandedId, setExpandedId] = useState('connect-first-cluster');
  const [copiedCodeId, setCopiedCodeId] = useState(null);

  const toggleAccordion = (id) => {
    soundFx.playClick();
    setExpandedId(prev => (prev === id ? null : id));
  };

  const copyCode = (code, id) => {
    soundFx.playClick();
    navigator.clipboard.writeText(code);
    setCopiedCodeId(id);
    setTimeout(() => setCopiedCodeId(null), 2000);
  };

  const filteredFaqs = useMemo(() => {
    return FAQ_DATA.filter(faq => {
      const matchesCategory = selectedCategory === 'all' || faq.category === selectedCategory;
      const q = searchQuery.toLowerCase().trim();
      if (!q) return matchesCategory;

      const matchesSearch = 
        faq.question.toLowerCase().includes(q) ||
        faq.answer.toLowerCase().includes(q) ||
        faq.tags.some(tag => tag.toLowerCase().includes(q));

      return matchesCategory && matchesSearch;
    });
  }, [selectedCategory, searchQuery]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      {/* Hero Header */}
      <div style={{
        background: 'linear-gradient(135deg, rgba(30, 41, 59, 0.8), rgba(15, 23, 42, 0.95))',
        border: '1px solid var(--border-color)',
        borderRadius: '16px',
        padding: '28px 32px',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '20px',
        position: 'relative',
        overflow: 'hidden'
      }}>
        {/* Glow Accent */}
        <div style={{
          position: 'absolute',
          top: '-40px',
          right: '-40px',
          width: '200px',
          height: '200px',
          background: 'radial-gradient(circle, rgba(139, 92, 246, 0.25) 0%, transparent 70%)',
          borderRadius: '50%',
          pointerEvents: 'none'
        }} />

        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' }}>
            <div style={{
              width: '36px',
              height: '36px',
              borderRadius: '10px',
              background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 15px rgba(139, 92, 246, 0.4)'
            }}>
              <HelpCircle size={20} color="#FFFFFF" />
            </div>
            <h2 style={{ fontSize: '1.4rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>
              ZELQORA Knowledge Base & FAQ
            </h2>
            <span className="badge" style={{ background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.3)', color: '#34D399', fontSize: '0.72rem' }}>
              Enterprise Certified
            </span>
          </div>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', margin: 0, maxWidth: '650px', lineHeight: '1.45' }}>
            Authoritative answers on security, zero-inbound egress architecture, 1-click self-healing, multi-cloud setup, and FinOps cost optimization.
          </p>
        </div>

        {/* Quick Action Buttons */}
        <div style={{ display: 'flex', gap: '10px' }}>
          {onOpenDocs && (
            <button 
              className="btn btn-secondary"
              onClick={() => { soundFx.playClick(); onOpenDocs(); }}
              style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 14px', fontSize: '0.82rem' }}
            >
              <ExternalLink size={14} />
              <span>Setup Manual</span>
            </button>
          )}
          {onOpenCopilot && (
            <button 
              className="btn btn-primary"
              onClick={() => { soundFx.playClick(); onOpenCopilot(); }}
              style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 14px', fontSize: '0.82rem' }}
            >
              <Bot size={14} />
              <span>Ask AI Copilot</span>
            </button>
          )}
        </div>
      </div>

      {/* Search Bar & Category Filter Strip */}
      <div style={{
        background: 'var(--bg-card)',
        border: '1px solid var(--border-color)',
        borderRadius: '16px',
        padding: '20px 24px',
        display: 'flex',
        flexDirection: 'column',
        gap: '16px'
      }}>
        {/* Search Input */}
        <div style={{ position: 'relative', width: '100%' }}>
          <Search size={18} color="var(--text-muted)" style={{ position: 'absolute', left: '14px', top: '50%', transform: 'translateY(-50%)' }} />
          <input 
            type="text"
            placeholder="Search FAQs (e.g. 'RCE backdoor', 'secrets', 'helm', 'ArgoCD drift', 'disconnect')..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            style={{
              width: '100%',
              padding: '12px 14px 12px 42px',
              background: '#090D16',
              border: '1px solid var(--border-color)',
              borderRadius: '10px',
              color: '#FFFFFF',
              fontSize: '0.9rem',
              outline: 'none'
            }}
          />
          {searchQuery && (
            <button 
              onClick={() => setSearchQuery('')}
              style={{
                position: 'absolute',
                right: '12px',
                top: '50%',
                transform: 'translateY(-50%)',
                background: 'transparent',
                border: 'none',
                color: 'var(--text-muted)',
                cursor: 'pointer',
                fontSize: '0.8rem'
              }}
            >
              Clear
            </button>
          )}
        </div>

        {/* Category Filter Pills */}
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          {CATEGORIES.map(cat => {
            const Icon = cat.icon;
            const isSelected = selectedCategory === cat.id;
            return (
              <button
                key={cat.id}
                onClick={() => { soundFx.playClick(); setSelectedCategory(cat.id); }}
                style={{
                  background: isSelected ? 'linear-gradient(135deg, #3B82F6, #8B5CF6)' : '#090D16',
                  color: isSelected ? '#FFFFFF' : 'var(--text-muted)',
                  border: isSelected ? '1px solid #8B5CF6' : '1px solid var(--border-color)',
                  borderRadius: '8px',
                  padding: '7px 14px',
                  fontSize: '0.8rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  transition: 'all 0.2s ease',
                  boxShadow: isSelected ? '0 0 12px rgba(139, 92, 246, 0.3)' : 'none'
                }}
              >
                <Icon size={14} />
                <span>{cat.label}</span>
                <span style={{
                  background: isSelected ? 'rgba(255,255,255,0.2)' : 'rgba(255,255,255,0.06)',
                  borderRadius: '10px',
                  padding: '1px 6px',
                  fontSize: '0.7rem'
                }}>
                  {cat.count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* FAQ Accordion List */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {filteredFaqs.length === 0 ? (
          <div style={{
            background: 'var(--bg-card)',
            border: '1px solid var(--border-color)',
            borderRadius: '16px',
            padding: '40px',
            textAlign: 'center'
          }}>
            <HelpCircle size={36} color="var(--text-muted)" style={{ margin: '0 auto 12px auto' }} />
            <h4 style={{ color: '#FFFFFF', margin: '0 0 6px 0' }}>No matching questions found</h4>
            <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '0 0 16px 0' }}>
              Try searching with different terms or ask the AI SRE Copilot directly.
            </p>
            {onOpenCopilot && (
              <button 
                className="btn btn-primary"
                onClick={() => { soundFx.playClick(); onOpenCopilot(); }}
                style={{ padding: '8px 16px', fontSize: '0.85rem' }}
              >
                Ask AI Copilot
              </button>
            )}
          </div>
        ) : (
          filteredFaqs.map(faq => {
            const isExpanded = expandedId === faq.id;
            return (
              <div
                key={faq.id}
                style={{
                  background: 'var(--bg-card)',
                  border: isExpanded ? '1px solid rgba(139, 92, 246, 0.5)' : '1px solid var(--border-color)',
                  borderRadius: '12px',
                  overflow: 'hidden',
                  transition: 'border-color 0.2s ease, box-shadow 0.2s ease',
                  boxShadow: isExpanded ? '0 4px 20px rgba(0,0,0,0.3)' : 'none'
                }}
              >
                {/* Accordion Question Header */}
                <div
                  onClick={() => toggleAccordion(faq.id)}
                  style={{
                    padding: '18px 24px',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    cursor: 'pointer',
                    userSelect: 'none',
                    background: isExpanded ? 'rgba(139, 92, 246, 0.05)' : 'transparent'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '14px', flex: 1, paddingRight: '12px' }}>
                    <span 
                      style={{
                        background: faq.badgeColor,
                        border: `1px solid ${faq.badgeBorder}`,
                        color: faq.badgeText,
                        fontSize: '0.72rem',
                        fontWeight: 700,
                        padding: '3px 8px',
                        borderRadius: '6px',
                        whiteSpace: 'nowrap'
                      }}
                    >
                      {faq.categoryLabel}
                    </span>
                    <h4 style={{ 
                      fontSize: '0.96rem', 
                      fontWeight: 700, 
                      color: isExpanded ? '#FFFFFF' : '#E2E8F0', 
                      margin: 0,
                      lineHeight: '1.4'
                    }}>
                      {faq.question}
                    </h4>
                  </div>

                  <div style={{ color: isExpanded ? 'var(--accent-cyan)' : 'var(--text-muted)' }}>
                    {isExpanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
                  </div>
                </div>

                {/* Accordion Expanded Content */}
                {isExpanded && (
                  <div style={{
                    padding: '0 24px 24px 24px',
                    borderTop: '1px solid rgba(255, 255, 255, 0.05)',
                    color: '#CBD5E1',
                    fontSize: '0.88rem',
                    lineHeight: '1.6'
                  }}>
                    <p style={{ margin: '16px 0 12px 0' }}>
                      {faq.answer}
                    </p>

                    {/* Bullet Points if any */}
                    {faq.bulletPoints && (
                      <ul style={{ margin: '8px 0 14px 20px', padding: 0 }}>
                        {faq.bulletPoints.map((pt, idx) => (
                          <li key={idx} style={{ marginBottom: '6px' }}>
                            <span dangerouslySetInnerHTML={{ 
                              __html: pt.replace(/\*\*(.*?)\*\*/g, '<strong style="color: #FFFFFF;">$1</strong>') 
                            }} />
                          </li>
                        ))}
                      </ul>
                    )}

                    {/* Steps / Code Snippets if any */}
                    {faq.steps && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '12px' }}>
                        {faq.steps.map((step, idx) => {
                          const codeKey = `${faq.id}-${idx}`;
                          const isCopied = copiedCodeId === codeKey;
                          return (
                            <div key={idx} style={{
                              background: '#090D16',
                              border: '1px solid var(--border-color)',
                              borderRadius: '8px',
                              padding: '12px 16px'
                            }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                                <span style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--accent-cyan)' }}>
                                  {step.title}
                                </span>
                                <button
                                  onClick={(e) => { e.stopPropagation(); copyCode(step.code, codeKey); }}
                                  style={{
                                    background: isCopied ? 'rgba(16, 185, 129, 0.2)' : 'rgba(255, 255, 255, 0.06)',
                                    border: isCopied ? '1px solid #10B981' : '1px solid var(--border-color)',
                                    color: isCopied ? '#34D399' : 'var(--text-muted)',
                                    borderRadius: '6px',
                                    padding: '4px 8px',
                                    fontSize: '0.72rem',
                                    cursor: 'pointer',
                                    display: 'flex',
                                    alignItems: 'center',
                                    gap: '4px'
                                  }}
                                >
                                  {isCopied ? <Check size={12} /> : <Copy size={12} />}
                                  <span>{isCopied ? 'Copied' : 'Copy'}</span>
                                </button>
                              </div>
                              <pre style={{
                                margin: 0,
                                fontFamily: 'monospace',
                                fontSize: '0.8rem',
                                color: '#A7F3D0',
                                overflowX: 'auto',
                                whiteSpace: 'pre-wrap',
                                wordBreak: 'break-all'
                              }}>
                                {step.code}
                              </pre>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* Pro Tip / Security Note */}
                    {faq.tip && (
                      <div style={{
                        marginTop: '14px',
                        background: 'rgba(59, 130, 246, 0.08)',
                        border: '1px solid rgba(59, 130, 246, 0.25)',
                        borderRadius: '8px',
                        padding: '10px 14px',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '10px',
                        fontSize: '0.82rem',
                        color: '#93C5FD'
                      }}>
                        <ShieldCheck size={16} color="#60A5FA" style={{ flexShrink: 0 }} />
                        <span>{faq.tip}</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Bottom CTA Card */}
      <div style={{
        background: 'linear-gradient(135deg, rgba(139, 92, 246, 0.15), rgba(59, 130, 246, 0.15))',
        border: '1px solid rgba(139, 92, 246, 0.3)',
        borderRadius: '16px',
        padding: '24px 32px',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '16px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '42px',
            height: '42px',
            borderRadius: '12px',
            background: 'linear-gradient(135deg, #8B5CF6, #EC4899)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 15px rgba(236, 72, 153, 0.4)'
          }}>
            <MessageSquare size={20} color="#FFFFFF" />
          </div>
          <div>
            <h4 style={{ fontSize: '1.05rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>
              Have a custom cluster question?
            </h4>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
              The AI SRE Copilot is grounded in your active telemetry to answer real-time questions about your workloads.
            </p>
          </div>
        </div>

        {onOpenCopilot && (
          <button 
            className="btn btn-primary"
            onClick={() => { soundFx.playClick(); onOpenCopilot(); }}
            style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '10px 18px', fontSize: '0.85rem' }}
          >
            <Bot size={16} />
            <span>Open SRE Copilot</span>
          </button>
        )}
      </div>
    </div>
  );
}
