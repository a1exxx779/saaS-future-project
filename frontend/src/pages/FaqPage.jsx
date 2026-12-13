import React, { useState, useMemo, useRef, useEffect, useId } from 'react';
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
  ExternalLink,
  Layers,
  ArrowRight
} from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';
import { helmInstallCommand, standaloneAgentCommand, tokenSecretCommand } from '../utils/agentInstall';

const FAQ_DATA = [
  // 1. GETTING STARTED
  {
    id: 'connect-first-cluster',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(var(--rgb-blue-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-blue-500), 0.4)',
    badgeText: 'var(--color-blue-400)',
    question: 'How do I connect my first Kubernetes cluster in under 60 seconds?',
    tags: ['quickstart', 'helm', 'agent', 'yaml', 'connect', 'setup'],
    answer: `You can connect any Kubernetes cluster across AWS EKS, Azure AKS, Google GKE, OpenShift, or local KinD using 3 flexible methods:`,
    steps: [
      {
        title: 'Option A: Zero-Dependency Python Daemon (Easiest for Local / KinD)',
        code: standaloneAgentCommand({ saasUrl: 'http://127.0.0.1:8000', clusterName: 'My-Cluster' })
      },
      {
        title: 'Option B: Production Helm Chart, read-only (the default: monitors and diagnoses, changes nothing)',
        code: `${tokenSecretCommand()}\n${helmInstallCommand({ saasUrl: 'https://your-zelqora.app', clusterName: 'My-Cluster', profile: 'readonly', multiline: true })}`
      },
      {
        title: 'Option C: Let the agent apply fixes, only in the namespaces you list (create the Secret as in B first)',
        code: helmInstallCommand({ saasUrl: 'https://your-zelqora.app', clusterName: 'Production-Cluster', profile: 'remediation-namespaced', namespaces: ['payments', 'web'], multiline: true })
      }
    ],
    tip: 'The token is pasted at a hidden prompt, so it never lands in shell history or the process list. Use rbac.profile=remediation to allow fixes in every namespace. Once started, your cluster appears in your 3D Galaxy view in under 5 seconds.'
  },
  {
    id: 'demo-sandbox',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(var(--rgb-blue-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-blue-500), 0.4)',
    badgeText: 'var(--color-blue-400)',
    question: 'What if I do not have a live Kubernetes cluster or Docker running on my machine?',
    tags: ['demo', 'sandbox', 'testing', 'simulation', 'mock'],
    answer: `You can use the built-in **1-Click Demo Sandbox** mode. Click **"+ Add Cluster"** in the top right header, select the **"Demo Sandbox"** tab, and click **"Launch Demo Cluster"**.`,
    tip: 'This launches an instant interactive simulation with live node metrics, simulated pod crash loops, and AI diagnostics with zero hardware requirements.'
  },
  {
    id: '3d-galaxy-navigation',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(var(--rgb-blue-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-blue-500), 0.4)',
    badgeText: 'var(--color-blue-400)',
    question: 'How do I navigate the 3D Galaxy View and search for specific clusters?',
    tags: ['3d', 'galaxy', 'controls', 'orbit', 'navigation', 'search', 'magnetic'],
    answer: `The 3D Universe HUD provides smooth spatial navigation across all connected infrastructure:`,
    bulletPoints: [
      '**Rotate Camera:** Click and drag anywhere on the 3D canvas with your mouse.',
      '**Magnetic Hover Pause:** Hovering over any planet freezes its orbit in place so you can inspect and click it effortlessly.',
      '**Select & Inspect:** Click directly on any planet sphere or its text name badge to open the full Telemetry Inspector modal.',
      '**Instant Search Dock:** Use the search dock at the bottom to filter planets by name, cloud provider, or health status.'
    ]
  },
  {
    id: 'health-colors',
    category: 'getting-started',
    categoryLabel: '🚀 Getting Started',
    badgeColor: 'rgba(var(--rgb-blue-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-blue-500), 0.4)',
    badgeText: 'var(--color-blue-400)',
    question: 'What do the cluster health colors (Green, Amber, Red) mean?',
    tags: ['status', 'colors', 'health', 'warning', 'critical', 'healthy'],
    answer: `Cluster badges and 3D planet glows dynamically reflect real-time infrastructure state:`,
    bulletPoints: [
      '🟢 **Healthy (Green):** 100% of nodes are in Ready state and 0 pods are failing across all namespaces.',
      '🟡 **Warning (Amber):** Minor non-critical issue detected (1–2 pods in restart loop, or agent heartbeat temporarily delayed).',
      '🔴 **Critical (Red):** Severe outage risk detected (multiple pods in CrashLoopBackOff, memory OOMKilled, or node offline).'
    ]
  },

  // 2. SECURITY & RBAC
  {
    id: 'rce-and-security',
    category: 'security',
    categoryLabel: '🔒 Security & RBAC',
    badgeColor: 'rgba(var(--rgb-emerald-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-emerald-500), 0.4)',
    badgeText: 'var(--color-emerald-400)',
    question: 'Is the Outbound Push Agent a security risk or backdoor for Remote Code Execution (RCE)?',
    tags: ['security', 'rce', 'backdoor', 'ciso', 'infosec', 'whitelist'],
    answer: `**No.** ZELQORA enforces a strict, non-evaluating action whitelist. The in-cluster agent physically cannot execute arbitrary shell commands, scripts, or \`kubectl exec\`. It only accepts specific, hardcoded operational actions:`,
    bulletPoints: [
      '**1. `rollout restart`:** Replaces pods one at a time using the native Kubernetes rolling restart.',
      '**2. `set resources`:** Safely scaling container memory or CPU limits to remediate active OOM crashes.',
      '**3. `rollout undo`:** Rolling back a failed deployment to its previous stable revision.',
      '**4. `patch finalizers`:** Clearing unmounted storage locks on stuck terminating pods.'
    ],
    tip: 'All outbound communication is strictly authenticated with per-cluster SHA-256 tokens over TLS 1.3.'
  },
  {
    id: 'secrets-and-pii',
    category: 'security',
    categoryLabel: '🔒 Security & RBAC',
    badgeColor: 'rgba(var(--rgb-emerald-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-emerald-500), 0.4)',
    badgeText: 'var(--color-emerald-400)',
    question: 'Does ZELQORA have access to our Kubernetes Secrets, ConfigMaps, or Customer Data?',
    tags: ['secrets', 'privacy', 'pii', 'gdpr', 'rbac', 'configmaps'],
    answer: `**Kubernetes Secrets and application databases are never read.** The ZELQORA agent operates under a scoped, least-privilege Kubernetes \`ClusterRole\` with zero permissions on \`secrets\` or persistent volume payloads. Referenced \`configmaps\` are hashed locally in-cluster using SHA-256 strictly to detect configuration drift—raw ConfigMap values are never transmitted to ZELQORA.`
  },
  {
    id: 'outbound-vs-inbound',
    category: 'security',
    categoryLabel: '🔒 Security & RBAC',
    badgeColor: 'rgba(var(--rgb-emerald-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-emerald-500), 0.4)',
    badgeText: 'var(--color-emerald-400)',
    question: 'Why does ZELQORA use an Outbound-Only Egress architecture instead of Inbound APIs?',
    tags: ['egress', 'inbound', 'firewall', 'ports', 'vpn', 'nat'],
    answer: `Opening inbound firewall ports exposes your internal VPC to public IP port scanning, DDoS attacks, and unauthorized intrusion. Outbound-only polling is the **same enterprise security model used by Datadog, CrowdStrike, and GitHub Actions Runners**, ensuring your private VPC maintains **zero open listening ports** to the outside world.`
  },

  // 3. SELF-HEALING & AUTOMATION
  {
    id: 'self-healing-tailored-scenarios',
    category: 'self-healing',
    categoryLabel: '⚡ 1-Click Self-Healing',
    badgeColor: 'rgba(var(--rgb-amber-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-amber-500), 0.4)',
    badgeText: 'var(--color-amber-400)',
    question: 'Which errors does Self-Heal fix, and what does it do for each?',
    tags: ['scenarios', 'oom', 'exit 137', 'imagepullbackoff', 'finalizers', 'terminating', 'pending', 'crashloop', 'self-healing'],
    answer: `Every failing pod shows what is wrong and what the button will do before you click. Where no automatic fix would help, the button is disabled and ZELQORA says what to do instead:`,
    bulletPoints: [
      '💥 **Out of memory (OOMKilled):** raises the memory limit of the crashing container by 50% of its current value, then replaces the pods one at a time.',
      '🚫 **Image can’t be downloaded (ImagePullBackOff / ErrImagePull):** rolls the deployment back to its previous version. If the registry refuses the login, or there is no earlier version, it tells you to fix the image or pull secret instead.',
      '🔄 **Crash loop after a new version:** when the new version crashes while older copies still run, rolls back to the previous version.',
      '🔁 **Other crash loops:** offers a restart, and says plainly that it only helps if the cause was temporary. The last error from the logs is shown.',
      '🧟 **Stuck deleting (Terminating):** clears the pod’s finalizers, after asking you to confirm. Automatic healing always waits for approval for this one.',
      '✋ **No automatic fix:** waiting for a node (Pending), a missing secret or config map, failing health checks, a lost node, and pods outside a Deployment. A restart can’t fix these, so ZELQORA shows the cause and a command to start from.'
    ]
  },
  {
    id: 'self-healing-cluster-safety',
    category: 'self-healing',
    categoryLabel: '⚡ 1-Click Self-Healing',
    badgeColor: 'rgba(var(--rgb-amber-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-amber-500), 0.4)',
    badgeText: 'var(--color-amber-400)',
    question: 'Could clicking 1-Click Self-Heal ever cause downtime or crash my Kubernetes cluster?',
    tags: ['safety', 'pdb', 'rolling restart', 'downtime', 'rbac', 'idempotency', 'guardrails', 'blast-radius'],
    answer: `**It can't crash the cluster, but a restart can briefly interrupt a single-copy app — and ZELQORA tells you which case applies before you click.** Every action is non-destructive:`,
    bulletPoints: [
      '**Rolling restarts:** Kubernetes starts each replacement pod and waits for its readiness probe before stopping an old one. With 2 or more ready copies, the others keep serving.',
      '**Single-copy apps:** with only 1 ready copy, requests in progress can fail during the swap, and if the new copy does not start the app is down. Every Self-Heal button shows a note with the case that applies, from the agent\'s latest report.',
      '**Recreate strategy:** deployments set to `strategy: Recreate` stop every copy before starting new ones, so a restart always causes a short outage. This is flagged too.',
      '**Backend Idempotency Deduplication:** Clicking the button multiple times will only queue 1 single remediation task, preventing thundering herds.',
      '**Strict Least-Privilege RBAC:** The agent cannot delete namespaces, read secrets, or touch persistent database disks (PVCs).'
    ]
  },
  {
    id: 'self-healing-deterministic-engine',
    category: 'self-healing',
    categoryLabel: '⚡ 1-Click Self-Healing',
    badgeColor: 'rgba(var(--rgb-amber-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-amber-500), 0.4)',
    badgeText: 'var(--color-amber-400)',
    question: 'How does ZELQORA detect the exact failure reason without relying on external AI?',
    tags: ['deterministic', 'exitcode', 'kubelet', 'accuracy', 'offline', 'speed', 'subsecond'],
    answer: `Kubernetes Kubelet automatically records exact failure signatures in pod metadata (such as \`exitCode: 137\` for memory OOM, or \`reason: 'ImagePullBackOff'\`). ZELQORA's built-in rules read this structured status, the pod's events and the deployment's rollout state, with no external AI needed. An optional AI model can add a deeper explanation from the logs, but the fix itself is always chosen by these rules.`
  },
  {
    id: 'gitops-argocd-drift',
    category: 'self-healing',
    categoryLabel: '⚡ 1-Click Self-Healing',
    badgeColor: 'rgba(var(--rgb-amber-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-amber-500), 0.4)',
    badgeText: 'var(--color-amber-400)',
    question: 'How does ZELQORA interact with GitOps tools like ArgoCD or Flux?',
    tags: ['gitops', 'argocd', 'flux', 'drift', 'sync', 'git'],
    answer: `ZELQORA includes a built-in **GitOps Drift Sentinel**. If an emergency in-cluster change occurs (e.g. increasing a memory limit during an active OOM storm), ZELQORA flags the configuration drift against your target Git repository branch and provides the exact diff needed to synchronize your Git state.`
  },

  // 4. MULTI-CLOUD & CONNECTIVITY
  {
    id: 'airgapped-proxies',
    category: 'connectivity',
    categoryLabel: '🌐 Multi-Cloud & VNets',
    badgeColor: 'rgba(var(--rgb-violet-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-violet-500), 0.4)',
    badgeText: 'var(--color-violet-400)',
    question: 'Can ZELQORA monitor air-gapped clusters, on-prem bare-metal, or strict corporate proxies?',
    tags: ['airgap', 'proxy', 'on-prem', 'bare-metal', 'vpc', 'nat'],
    answer: `**Yes.** Because the agent only requires standard outbound HTTPS (Port 443), it functions seamlessly behind corporate NATs, forward HTTP/HTTPS proxies (\`HTTP_PROXY\` / \`HTTPS_PROXY\`), and isolated private subnets with standard egress routing across AWS, Azure, GCP, and on-premise infrastructure.`
  },
  {
    id: 'agent-disconnect-sentinel',
    category: 'connectivity',
    categoryLabel: '🌐 Multi-Cloud & VNets',
    badgeColor: 'rgba(var(--rgb-violet-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-violet-500), 0.4)',
    badgeText: 'var(--color-violet-400)',
    question: 'What happens if a cluster loses network connection or the agent daemon is stopped?',
    tags: ['disconnect', 'offline', 'heartbeat', 'alert', 'timeout'],
    answer: `If an agent heartbeat is missed for more than **30 seconds**, ZELQORA triggers the **Incident Siren Sentinel** (audio alert profile + visual screen-edge strobe). The cluster turns amber in the 3D starfield, and the dashboard provides instant reconnect diagnostics.`
  },

  // 5. FINOPS & REPORTS ENGINE
  {
    id: 'finops-cost-calculation',
    category: 'finops',
    categoryLabel: '💰 FinOps Cost Engine',
    badgeColor: 'rgba(var(--rgb-emerald-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-emerald-500), 0.4)',
    badgeText: 'var(--color-emerald-400)',
    question: 'How does ZELQORA calculate FinOps Cloud Waste and Idle Resource Savings?',
    tags: ['finops', 'cost', 'savings', 'cpu', 'memory', 'pricing', 'idle'],
    answer: `The FinOps Engine analyzes real-time CPU & Memory **Requests vs Actual Usage** across every namespace. If workloads request 4 Cores and 8 GB RAM but consume only 0.2 Cores and 1 GB RAM over a 14-day window, ZELQORA computes the over-provisioned cost delta based on standard cloud node pricing (AWS EC2 / Azure AKS / GCP GKE baseline rates) and generates right-sizing recommendations.`
  },
  {
    id: 'executive-sla-reporting',
    category: 'finops',
    categoryLabel: '💰 FinOps Cost Engine',
    badgeColor: 'rgba(var(--rgb-emerald-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-emerald-500), 0.4)',
    badgeText: 'var(--color-emerald-400)',
    question: 'How is the incident-free time in reports computed?',
    tags: ['sla', 'uptime', 'incident-free', 'executive', 'report', 'mttr'],
    answer: `Incident-free time is the share of the last 30 days (or the time since a cluster was added, if shorter) during which the cluster had no open pod incident. Overlapping incidents are counted once, and incidents without a recorded resolve time are reported separately instead of guessed. It measures pod incidents only and is not an SLA. MTTR averages only incidents with both a start and a resolve time; with none, reports show N/A.`
  },

  // 6. AI SRE COPILOT
  {
    id: 'ai-copilot-model',
    category: 'ai-copilot',
    categoryLabel: '🤖 AI SRE Copilot',
    badgeColor: 'rgba(var(--rgb-pink-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-pink-500), 0.4)',
    badgeText: 'var(--color-pink-400)',
    question: 'Which LLM models power the Autonomous AI SRE Copilot?',
    tags: ['claude', 'anthropic', 'openai', 'azure', 'groq', 'ollama', 'llm', 'copilot', 'models', 'api key'],
    answer: `The model your organization chooses, with your own API key (Settings > Bring Your Own AI): **Claude** (Anthropic), **OpenAI**, **Azure OpenAI**, **Groq**, a self-hosted **Ollama**, or any OpenAI-compatible service such as Mistral, DeepSeek or OpenRouter. Usage is billed to your key by that provider. Without a key, or when the provider fails or rate limits, ZELQORA answers with its **Built-in SRE Reasoning Engine**, which needs no external service.`
  },
  {
    id: 'ai-privacy-and-logs',
    category: 'ai-copilot',
    categoryLabel: '🤖 AI SRE Copilot',
    badgeColor: 'rgba(var(--rgb-pink-500), 0.2)',
    badgeBorder: 'rgba(var(--rgb-pink-500), 0.4)',
    badgeText: 'var(--color-pink-400)',
    question: 'How does the AI Copilot protect sensitive log and secret data during root-cause diagnosis?',
    tags: ['ai', 'copilot', 'privacy', 'telemetry', 'rca', 'llm'],
    answer: `ZELQORA uses **Telemetry-Grounded Diagnostics with Automatic Secret Redaction**. Primary root-cause classification runs on structured failure signatures (\`Pod Name + Namespace + Exit Code + Last State Reason + Resource Limits vs Usage\`). When crash \`log_tail\` lines or optional organization-configured Prometheus/Loki queries are included, the agent automatically scrubs tokens, passwords, Bearer headers, and API keys before transmission.`
  }
];

const CATEGORIES = [
  { id: 'all', label: 'All FAQs', icon: Layers, count: FAQ_DATA.length },
  { id: 'self-healing', label: '⚡ Self-Healing', icon: Zap, count: FAQ_DATA.filter(f => f.category === 'self-healing').length },
  { id: 'security', label: '🔒 Security & RBAC', icon: ShieldCheck, count: FAQ_DATA.filter(f => f.category === 'security').length },
  { id: 'getting-started', label: '🚀 Getting Started', icon: Rocket, count: FAQ_DATA.filter(f => f.category === 'getting-started').length },
  { id: 'connectivity', label: '🌐 Multi-Cloud', icon: Globe, count: FAQ_DATA.filter(f => f.category === 'connectivity').length },
  { id: 'finops', label: '💰 FinOps Radar', icon: DollarSign, count: FAQ_DATA.filter(f => f.category === 'finops').length },
  { id: 'ai-copilot', label: '🤖 AI Copilot', icon: Bot, count: FAQ_DATA.filter(f => f.category === 'ai-copilot').length },
];

export default function FaqPage({ onOpenCopilot, onOpenDocs }) {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('all');
  const [expandedId, setExpandedId] = useState('self-healing-tailored-scenarios');
  const [copiedCodeId, setCopiedCodeId] = useState(null);
  const [isComboboxOpen, setIsComboboxOpen] = useState(false);
  const [focusedIndex, setFocusedIndex] = useState(-1);
  const suggestionsId = useId();

  const comboboxRef = useRef(null);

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

  // Filter questions for display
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

  // Suggestions for interactive combobox dropdown (Top 6 matches)
  const suggestions = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return [];
    return FAQ_DATA.filter(faq => 
      faq.question.toLowerCase().includes(q) ||
      faq.tags.some(tag => tag.toLowerCase().includes(q))
    ).slice(0, 6);
  }, [searchQuery]);

  // Handle selecting a question directly from the combobox
  const handleSelectSuggestion = (faq) => {
    soundFx.playClick();
    setSelectedCategory('all');
    setExpandedId(faq.id);
    setIsComboboxOpen(false);
    setSearchQuery('');
    setTimeout(() => {
      const elem = document.getElementById(`faq-card-${faq.id}`);
      if (elem) {
        elem.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }, 100);
  };

  // Keyboard navigation for combobox
  const handleKeyDown = (e) => {
    if (!isComboboxOpen || suggestions.length === 0) return;

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setFocusedIndex(prev => (prev < suggestions.length - 1 ? prev + 1 : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setFocusedIndex(prev => (prev > 0 ? prev - 1 : suggestions.length - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (focusedIndex >= 0 && focusedIndex < suggestions.length) {
        handleSelectSuggestion(suggestions[focusedIndex]);
      }
    } else if (e.key === 'Escape') {
      setIsComboboxOpen(false);
    }
  };

  // Close combobox on outside click
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (comboboxRef.current && !comboboxRef.current.contains(e.target)) {
        setIsComboboxOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      {/* Hero Header */}
      <div style={{
        background: 'linear-gradient(135deg, rgba(var(--rgb-slate-800), 0.8), rgba(var(--rgb-slate-900), 0.95))',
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
          background: 'radial-gradient(circle, rgba(var(--rgb-violet-500), 0.25) 0%, transparent 70%)',
          borderRadius: '50%',
          pointerEvents: 'none'
        }} />

        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' }}>
            <div style={{
              width: '36px',
              height: '36px',
              borderRadius: '10px',
              background: 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 15px rgba(var(--rgb-violet-500), 0.4)'
            }}>
              <HelpCircle size={20} color="var(--color-white)" />
            </div>
            <h2 style={{ fontSize: '1.4rem', fontWeight: 800, color: 'var(--color-white)', margin: 0 }}>
              ZELQORA Knowledge Base & FAQ
            </h2>
          </div>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', margin: 0, maxWidth: '680px', lineHeight: '1.45' }}>
            Plain answers on security, 1-click self-healing, outbound-only agent networking, and FinOps cost radar.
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

      {/* Interactive Searchable Combobox & Category Filter Strip */}
      <div 
        ref={comboboxRef}
        style={{
          background: 'var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: '16px',
          padding: '20px 24px',
          display: 'flex',
          flexDirection: 'column',
          gap: '16px',
          position: 'relative'
        }}
      >
        {/* Search Input with Combobox Dropdown */}
        <div style={{ position: 'relative', width: '100%' }}>
          <Search size={18} color="var(--text-muted)" style={{ position: 'absolute', left: '14px', top: '50%', transform: 'translateY(-50%)' }} />
          <input 
            type="text"
            placeholder="Search questions, exit codes (137), kubectl commands, or topics (e.g. 'OOM', 'RCE', 'drift')..."
            value={searchQuery}
            onFocus={() => setIsComboboxOpen(true)}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setIsComboboxOpen(true);
              setFocusedIndex(-1);
            }}
            onKeyDown={handleKeyDown}
            role="combobox"
            aria-label="Search the FAQ"
            aria-autocomplete="list"
            aria-expanded={isComboboxOpen && suggestions.length > 0}
            aria-controls={suggestionsId}
            aria-activedescendant={isComboboxOpen && focusedIndex >= 0 && focusedIndex < suggestions.length ? `${suggestionsId}-${focusedIndex}` : undefined}
            style={{
              width: '100%',
              padding: '12px 14px 12px 42px',
              background: 'var(--color-ink-900)',
              border: isComboboxOpen && suggestions.length > 0 ? '1px solid var(--accent-cyan)' : '1px solid var(--border-color)',
              borderRadius: isComboboxOpen && suggestions.length > 0 ? '10px 10px 0 0' : '10px',
              color: 'var(--color-white)',
              fontSize: '0.9rem',
              outline: 'none',
              transition: 'border 0.2s ease'
            }}
          />
          {searchQuery && (
            <button 
              onClick={() => { setSearchQuery(''); setIsComboboxOpen(false); }}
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

          {/* Floating Searchable Combobox Dropdown */}
          {isComboboxOpen && suggestions.length > 0 && (
            <div style={{
              position: 'absolute',
              top: '100%',
              left: 0,
              right: 0,
              background: 'rgba(var(--rgb-ink-800), 0.98)',
              backdropFilter: 'blur(16px)',
              border: '1px solid var(--accent-cyan)',
              borderTop: 'none',
              borderRadius: '0 0 12px 12px',
              boxShadow: '0 15px 35px rgba(var(--rgb-black), 0.7), 0 0 20px rgba(var(--rgb-sky-400), 0.2)',
              zIndex: 1000,
              maxHeight: '320px',
              overflowY: 'auto'
            }}>
              <div style={{ padding: '6px 12px', fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', borderBottom: '1px solid rgba(var(--rgb-white), 0.06)' }}>
                Matching Questions ({suggestions.length}) • Press Enter or Click to Jump
              </div>
              <div id={suggestionsId} role="listbox" aria-label="Matching questions">
              {suggestions.map((faq, idx) => (
                <div
                  key={faq.id}
                  id={`${suggestionsId}-${idx}`}
                  role="option"
                  aria-selected={focusedIndex === idx}
                  onClick={() => handleSelectSuggestion(faq)}
                  onMouseEnter={() => setFocusedIndex(idx)}
                  style={{
                    padding: '10px 14px',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    cursor: 'pointer',
                    background: focusedIndex === idx ? 'rgba(var(--rgb-sky-400), 0.12)' : 'transparent',
                    borderBottom: idx < suggestions.length - 1 ? '1px solid rgba(var(--rgb-white), 0.04)' : 'none',
                    transition: 'background 0.15s ease'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', overflow: 'hidden' }}>
                    <span style={{ fontSize: '0.85rem', color: focusedIndex === idx ? 'var(--color-sky-400)' : 'var(--color-slate-100)', fontWeight: 600, whiteSpace: 'nowrap', textOverflow: 'ellipsis', overflow: 'hidden' }}>
                      {faq.question}
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexShrink: 0 }}>
                    <span className="badge" style={{ background: faq.badgeColor, color: faq.badgeText, border: `1px solid ${faq.badgeBorder}`, fontSize: '0.68rem', padding: '2px 8px' }}>
                      {faq.categoryLabel.split(' ')[1]}
                    </span>
                    <ArrowRight size={14} color={focusedIndex === idx ? 'var(--color-sky-400)' : 'var(--text-muted)'} />
                  </div>
                </div>
              ))}
              </div>
            </div>
          )}
        </div>

        {/* Category Filter Pills with Live Counts */}
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          {CATEGORIES.map(cat => {
            const Icon = cat.icon;
            const isSelected = selectedCategory === cat.id;
            return (
              <button
                key={cat.id}
                onClick={() => { soundFx.playClick(); setSelectedCategory(cat.id); }}
                style={{
                  background: isSelected ? 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))' : 'var(--color-ink-900)',
                  color: isSelected ? 'var(--color-white)' : 'var(--text-muted)',
                  border: isSelected ? '1px solid var(--color-violet-500)' : '1px solid var(--border-color)',
                  borderRadius: '8px',
                  padding: '7px 14px',
                  fontSize: '0.8rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  transition: 'all 0.2s ease',
                  boxShadow: isSelected ? '0 0 15px rgba(var(--rgb-violet-500), 0.35)' : 'none'
                }}
              >
                <Icon size={14} color={isSelected ? 'var(--color-white)' : 'var(--text-muted)'} />
                <span>{cat.label}</span>
                <span style={{
                  fontSize: '0.72rem',
                  background: isSelected ? 'rgba(var(--rgb-white), 0.2)' : 'rgba(var(--rgb-white), 0.06)',
                  padding: '1px 6px',
                  borderRadius: '10px'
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
            border: '1px dashed var(--border-color)',
            borderRadius: '16px',
            padding: '48px 24px',
            textAlign: 'center'
          }}>
            <HelpCircle size={40} color="var(--text-muted)" style={{ margin: '0 auto 12px' }} />
            <h3 style={{ color: 'var(--color-white)', fontSize: '1.1rem', marginBottom: '6px' }}>No matching questions found</h3>
            <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '16px' }}>
              Try searching with different terms or ask the Autonomous AI Copilot directly.
            </p>
            <div style={{ display: 'flex', gap: '10px', justifyContent: 'center' }}>
              <button 
                className="btn btn-secondary"
                onClick={() => { setSearchQuery(''); setSelectedCategory('all'); }}
                style={{ fontSize: '0.82rem' }}
              >
                Reset Filters
              </button>
              {onOpenCopilot && (
                <button 
                  className="btn btn-primary"
                  onClick={onOpenCopilot}
                  style={{ fontSize: '0.82rem', display: 'flex', alignItems: 'center', gap: '6px' }}
                >
                  <Bot size={14} />
                  <span>Ask AI Copilot</span>
                </button>
              )}
            </div>
          </div>
        ) : (
          filteredFaqs.map((faq) => {
            const isExpanded = expandedId === faq.id;
            return (
              <div 
                id={`faq-card-${faq.id}`}
                key={faq.id}
                style={{
                  background: isExpanded ? 'rgba(var(--rgb-slate-900), 0.95)' : 'var(--bg-card)',
                  border: isExpanded ? `1px solid ${faq.badgeBorder}` : '1px solid var(--border-color)',
                  borderRadius: '14px',
                  overflow: 'hidden',
                  transition: 'all 0.25s cubic-bezier(0.4, 0, 0.2, 1)',
                  boxShadow: isExpanded ? `0 10px 30px rgba(var(--rgb-black), 0.5), 0 0 20px ${faq.badgeColor}` : 'none'
                }}
              >
                {/* Accordion Header */}
                <div 
                  {...activatableProps(() => toggleAccordion(faq.id))}
                  aria-expanded={isExpanded}
                  aria-controls={`faq-answer-${faq.id}`}
                  style={{
                    padding: '18px 24px',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    cursor: 'pointer',
                    userSelect: 'none',
                    background: isExpanded ? 'rgba(var(--rgb-white), 0.02)' : 'transparent'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flex: 1, paddingRight: '16px' }}>
                    <span 
                      className="badge" 
                      style={{ 
                        background: faq.badgeColor, 
                        color: faq.badgeText, 
                        border: `1px solid ${faq.badgeBorder}`,
                        fontSize: '0.72rem',
                        fontWeight: 700,
                        flexShrink: 0
                      }}
                    >
                      {faq.categoryLabel}
                    </span>
                    <h3 style={{ 
                      fontSize: '0.96rem', 
                      fontWeight: 700, 
                      color: isExpanded ? 'var(--color-white)' : 'var(--color-slate-200)', 
                      margin: 0,
                      lineHeight: '1.4'
                    }}>
                      {faq.question}
                    </h3>
                  </div>

                  <div style={{
                    width: '28px',
                    height: '28px',
                    borderRadius: '8px',
                    background: isExpanded ? 'rgba(var(--rgb-white), 0.1)' : 'rgba(var(--rgb-white), 0.04)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: isExpanded ? 'var(--color-white)' : 'var(--text-muted)',
                    flexShrink: 0
                  }}>
                    {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                  </div>
                </div>

                {/* Accordion Body */}
                {isExpanded && (
                  <div id={`faq-answer-${faq.id}`} style={{
                    padding: '0 24px 24px 24px',
                    borderTop: '1px solid rgba(var(--rgb-white), 0.05)',
                    paddingTop: '18px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '16px'
                  }}>
                    {/* Plain Text Answer */}
                    <div style={{ 
                      fontSize: '0.9rem', 
                      color: 'var(--color-slate-300)', 
                      lineHeight: '1.65',
                      letterSpacing: '0.01em'
                    }}>
                      {faq.answer.split('\n\n').map((paragraph, pIdx) => (
                        <p key={pIdx} style={{ margin: pIdx === 0 ? 0 : '10px 0 0 0' }}>
                          {paragraph}
                        </p>
                      ))}
                    </div>

                    {/* Bullet Points */}
                    {faq.bulletPoints && (
                      <div style={{
                        background: 'rgba(var(--rgb-black), 0.3)',
                        border: '1px solid rgba(var(--rgb-white), 0.05)',
                        borderRadius: '10px',
                        padding: '14px 18px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '10px'
                      }}>
                        {faq.bulletPoints.map((pt, ptIdx) => (
                          <div key={ptIdx} style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', fontSize: '0.86rem', color: 'var(--color-slate-200)', lineHeight: '1.5' }}>
                            <span style={{ color: faq.badgeText, fontSize: '1rem', lineHeight: '1.2' }}>•</span>
                            <span>
                              {pt.startsWith('**') ? (
                                <>
                                  <strong style={{ color: 'var(--color-white)' }}>{pt.split('**')[1]}</strong>
                                  {pt.split('**')[2]}
                                </>
                              ) : pt}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Interactive Code Snippets / Steps */}
                    {faq.steps && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                        {faq.steps.map((step, sIdx) => (
                          <div 
                            key={sIdx}
                            style={{
                              background: 'var(--color-ink-950)',
                              border: '1px solid var(--border-color)',
                              borderRadius: '10px',
                              overflow: 'hidden'
                            }}
                          >
                            <div style={{
                              padding: '8px 14px',
                              background: 'var(--color-ink-600)',
                              borderBottom: '1px solid rgba(var(--rgb-white), 0.06)',
                              fontSize: '0.78rem',
                              fontWeight: 600,
                              color: 'var(--color-slate-400)',
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center'
                            }}>
                              <span>{step.title}</span>
                              <button
                                onClick={() => copyCode(step.code, `${faq.id}-step-${sIdx}`)}
                                style={{
                                  background: 'transparent',
                                  border: 'none',
                                  color: copiedCodeId === `${faq.id}-step-${sIdx}` ? 'var(--color-emerald-500)' : 'var(--color-slate-500)',
                                  cursor: 'pointer',
                                  fontSize: '0.74rem',
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '4px'
                                }}
                              >
                                {copiedCodeId === `${faq.id}-step-${sIdx}` ? <Check size={12} /> : <Copy size={12} />}
                                <span>{copiedCodeId === `${faq.id}-step-${sIdx}` ? 'Copied' : 'Copy'}</span>
                              </button>
                            </div>
                            <pre style={{
                              margin: 0,
                              padding: '12px 14px',
                              color: 'var(--color-emerald-200)',
                              fontSize: '0.82rem',
                              fontFamily: 'monospace',
                              overflowX: 'auto',
                              lineHeight: '1.4'
                            }}>
                              <code>{step.code}</code>
                            </pre>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Pro Tip */}
                    {faq.tip && (
                      <div style={{
                        background: 'rgba(var(--rgb-blue-500), 0.08)',
                        border: '1px solid rgba(var(--rgb-blue-500), 0.25)',
                        borderRadius: '10px',
                        padding: '12px 16px',
                        fontSize: '0.84rem',
                        color: 'var(--color-blue-300)',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '10px'
                      }}>
                        <span aria-hidden="true" style={{ fontSize: '1rem' }}>💡</span>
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
    </div>
  );
}
