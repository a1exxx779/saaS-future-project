import React, { useState, useEffect } from 'react';
import { Settings, Key, Trash2, Shield, Bot, Sparkles, Check, AlertCircle, Eye, EyeOff, Zap, FolderGit2, Plug, GitBranch, RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function SettingsPage({
  retentionDays,
  setRetentionDays,
  handlePurgeMetrics,
  triggerToast
}) {
  const [aiEnabled, setAiEnabled] = useState(false);
  const [aiProvider, setAiProvider] = useState('openai');
  const [aiBaseUrl, setAiBaseUrl] = useState('https://api.openai.com/v1');
  const [aiApiKey, setAiApiKey] = useState('');
  const [aiModel, setAiModel] = useState('gpt-4o');
  const [showKey, setShowKey] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [verifyStatus, setVerifyStatus] = useState(null);
  const [availableModels, setAvailableModels] = useState([]);
  const [loadingModels, setLoadingModels] = useState(false);

  const [learningStats, setLearningStats] = useState({
    status: 'Active & Continuous Reinforcement',
    total_patterns_learned: 4,
    overall_confidence: 98.4,
    patterns: []
  });

  const [gitopsRepoUrl, setGitopsRepoUrl] = useState('https://github.com/a1exxx779/saaS-future-project');
  const [gitopsTargetBranch, setGitopsTargetBranch] = useState('main');
  const [gitopsAvailableBranches, setGitopsAvailableBranches] = useState(['main', 'develop', 'master', 'staging', 'release/v1.0']);
  const [gitopsAuthToken, setGitopsAuthToken] = useState('');
  const [savingGitops, setSavingGitops] = useState(false);

  useEffect(() => {
    fetch('/api/v1/settings/ai-config')
      .then(res => res.json())
      .then(data => {
        if (data) {
          setAiEnabled(data.enabled ?? false);
          setAiProvider(data.provider || 'groq');
          setAiBaseUrl(data.base_url || 'https://api.groq.com/openai/v1');
          setAiModel(data.model_name || 'openai/gpt-oss-120b');
          if (data.masked_api_key) {
            setAiApiKey(data.masked_api_key);
          }
        }
      })
      .catch(() => {});

    fetch('/api/v1/copilot/learning-stats')
      .then(res => res.json())
      .then(data => {
        if (data) setLearningStats(data);
      })
      .catch(() => {});

    fetch('/api/v1/gitops/config')
      .then(res => res.json())
      .then(data => {
        if (data.repo_url) setGitopsRepoUrl(data.repo_url);
        if (data.target_branch) setGitopsTargetBranch(data.target_branch);
        if (data.available_branches) setGitopsAvailableBranches(data.available_branches);
      })
      .catch(() => {});
  }, []);

  const handleFetchModels = async () => {
    if (!aiApiKey) {
      if (triggerToast) triggerToast("Please enter an API Key first to discover models.", "warning");
      return;
    }
    soundFx.playClick();
    setLoadingModels(true);
    try {
      const res = await fetch('/api/v1/settings/ai-config/models', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          api_key: aiApiKey,
          base_url: aiBaseUrl,
          provider: aiProvider
        })
      });
      const data = await res.json();
      if (data.models && data.models.length > 0) {
        setAvailableModels(data.models);
        if (data.recommended_model && (!aiModel || aiModel.includes('llama-3.3-70b-versatile'))) {
          setAiModel(data.recommended_model);
        }
        if (triggerToast) triggerToast(`Found ${data.models.length} active models for ${aiProvider}!`, "success");
      } else {
        if (triggerToast) triggerToast(`No active models returned: ${data.message || 'Check key and base URL'}`, "warning");
      }
    } catch (e) {
      if (triggerToast) triggerToast(`Error fetching models: ${e.message}`, "error");
    } finally {
      setLoadingModels(false);
    }
  };

  const handleVerifyAI = async () => {
    if (!aiApiKey) {
      if (triggerToast) triggerToast("Please enter an AI API Key to test.", "warning");
      return;
    }
    soundFx.playClick();
    setVerifying(true);
    setVerifyStatus(null);
    try {
      const res = await fetch('/api/v1/settings/ai-config/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          api_key: aiApiKey,
          base_url: aiBaseUrl,
          model_name: aiModel
        })
      });
      const data = await res.json();
      setVerifyStatus(data);
      if (data.model && data.auto_switched) {
        setAiModel(data.model);
      }
      if (data.available_models) {
        setAvailableModels(data.available_models);
      }
      if (data.success) {
        if (triggerToast) triggerToast(`✅ AI Key verified successfully (${data.latency_ms}ms latency)`, "success");
      } else {
        if (triggerToast) triggerToast(`⚠️ AI verification failed: ${data.message}`, "error");
      }
    } catch (e) {
      setVerifyStatus({ success: false, message: e.message || "Network error" });
      if (triggerToast) triggerToast("Network connection error to AI endpoint.", "error");
    } finally {
      setVerifying(false);
    }
  };

  const handleSaveAI = async () => {
    soundFx.playClick();
    try {
      const res = await fetch('/api/v1/settings/ai-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: aiEnabled,
          provider: aiProvider,
          base_url: aiBaseUrl,
          api_key: aiApiKey.includes('...') ? null : aiApiKey,
          model_name: aiModel
        })
      });
      if (res.ok) {
        if (triggerToast) triggerToast("Enterprise AI settings saved!", "success");
      }
    } catch {
      if (triggerToast) triggerToast("Failed to save AI configuration.", "error");
    }
  };

  const handleSaveGitOps = async () => {
    soundFx.playClick();
    setSavingGitops(true);
    try {
      const res = await fetch('/api/v1/gitops/repository/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_url: gitopsRepoUrl,
          auth_token: gitopsAuthToken || undefined
        })
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        if (data.branches) setGitopsAvailableBranches(data.branches);
        if (triggerToast) triggerToast(`🔌 Connected to ${gitopsRepoUrl} (${data.branches.length} branches discovered)`, "success");
      } else {
        if (triggerToast) triggerToast("Failed to connect to Git repository.", "error");
      }
    } catch {
      if (triggerToast) triggerToast("Network error connecting to Git repository.", "error");
    } finally {
      setSavingGitops(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
      {/* Header */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px 28px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '42px',
            height: '42px',
            borderRadius: '10px',
            background: 'linear-gradient(135deg, #3B82F6, #8B5CF6)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}>
            <Settings size={22} color="#FFFFFF" />
          </div>
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800, color: '#FFFFFF', margin: 0 }}>
              Organization & Telemetry Settings
            </h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
              Connect Custom Enterprise AI Keys, Agent Authentication, and Database Retention Policies
            </p>
          </div>
        </div>
      </div>

      {/* Main Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: '20px' }}>
        {/* CARD 1: Custom Enterprise AI Key & Model */}
        <div style={{
          background: 'var(--bg-card)',
          border: '1px solid rgba(139, 92, 246, 0.35)',
          boxShadow: '0 0 30px rgba(139, 92, 246, 0.1)',
          borderRadius: '16px',
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between'
        }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Bot size={20} color="#C084FC" />
                <h4 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#FFFFFF', margin: 0 }}>
                  Bring Your Own AI (Enterprise Key)
                </h4>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '0.8rem', color: '#A78BFA' }}>
                <input 
                  type="checkbox" 
                  checked={aiEnabled} 
                  onChange={(e) => setAiEnabled(e.target.checked)} 
                  style={{ accentColor: '#8B5CF6' }}
                />
                <span>Enable Custom AI</span>
              </label>
            </div>

            <p style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', marginBottom: '16px', lineHeight: 1.5 }}>
              Plug in your organization's private API Key (OpenAI, Azure OpenAI, Claude, or local Ollama) for custom autonomous diagnostics.
            </p>

            {/* Provider & Endpoint */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.2fr', gap: '12px', marginBottom: '12px' }}>
              <div>
                <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                  Provider
                </label>
                <select
                  value={aiProvider}
                  onChange={(e) => {
                    const p = e.target.value;
                    setAiProvider(p);
                    if (p === 'groq') {
                      setAiBaseUrl('https://api.groq.com/openai/v1');
                      setAiModel('openai/gpt-oss-120b');
                    } else if (p === 'azure_openai') {
                      setAiBaseUrl('https://<your-instance>.openai.azure.com/openai/deployments');
                      setAiModel('gpt-4o');
                    } else if (p === 'ollama') {
                      setAiBaseUrl('http://localhost:11434/v1');
                      setAiModel('llama3.2');
                    } else {
                      setAiBaseUrl('https://api.openai.com/v1');
                      setAiModel('gpt-4o');
                    }
                  }}
                  style={{ width: '100%', padding: '9px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', fontSize: '0.82rem' }}
                >
                  <option value="groq">⚡ Groq (Free & Ultra-Fast GPT-OSS / Qwen)</option>
                  <option value="openai">OpenAI (ChatGPT / GPT-4o / O-series)</option>
                  <option value="azure_openai">Azure OpenAI Service</option>
                  <option value="ollama">Self-Hosted Ollama (Local)</option>
                </select>
              </div>

              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                  <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                    Model Name
                  </label>
                  <button
                    type="button"
                    onClick={handleFetchModels}
                    disabled={loadingModels || !aiApiKey}
                    style={{
                      background: 'transparent',
                      border: 'none',
                      color: '#C084FC',
                      fontSize: '0.72rem',
                      cursor: (loadingModels || !aiApiKey) ? 'not-allowed' : 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px',
                      opacity: (loadingModels || !aiApiKey) ? 0.5 : 1,
                      padding: 0
                    }}
                    title="Auto-discover live active models for this API key"
                  >
                    <RefreshCw size={11} className={loadingModels ? 'spin' : ''} />
                    <span>{loadingModels ? 'Scanning...' : 'Auto-Detect'}</span>
                  </button>
                </div>

                {availableModels && availableModels.length > 0 ? (
                  <select
                    value={availableModels.includes(aiModel) ? aiModel : '__custom__'}
                    onChange={(e) => {
                      if (e.target.value !== '__custom__') {
                        setAiModel(e.target.value);
                      }
                    }}
                    style={{ width: '100%', padding: '9px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#A7F3D0', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                  >
                    {availableModels.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    value={aiModel}
                    onChange={(e) => setAiModel(e.target.value)}
                    placeholder="openai/gpt-oss-120b, gpt-4o, qwen/qwen3.6-27b"
                    style={{ width: '100%', padding: '9px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#A7F3D0', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                  />
                )}
              </div>
            </div>

            {/* API Endpoint Base URL */}
            <div style={{ marginBottom: '12px' }}>
              <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                API Base URL
              </label>
              <input
                type="text"
                value={aiBaseUrl}
                onChange={(e) => setAiBaseUrl(e.target.value)}
                placeholder="https://api.openai.com/v1"
                style={{ width: '100%', padding: '9px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
              />
            </div>

            {/* API Key Input */}
            <div style={{ marginBottom: '16px' }}>
              <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                Enterprise API Key (`sk-...` or Azure Key)
              </label>
              <div style={{ position: 'relative' }}>
                <input
                  type={showKey ? "text" : "password"}
                  value={aiApiKey}
                  onChange={(e) => setAiApiKey(e.target.value)}
                  placeholder="sk-proj-xxxxxxxxxxxxxxxxxxxxxxxx"
                  style={{ width: '100%', padding: '9px 40px 9px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#F8FAFC', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                />
                <button
                  type="button"
                  onClick={() => setShowKey(!showKey)}
                  style={{ position: 'absolute', right: '10px', top: '50%', transform: 'translateY(-50%)', background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}
                >
                  {showKey ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
            </div>

            {/* Verification Status Banner */}
            {verifyStatus && (
              <div style={{
                padding: '10px 14px',
                borderRadius: '8px',
                marginBottom: '16px',
                fontSize: '0.8rem',
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                background: verifyStatus.success ? 'rgba(16, 185, 129, 0.12)' : 'rgba(239, 68, 68, 0.12)',
                border: `1px solid ${verifyStatus.success ? 'rgba(16, 185, 129, 0.3)' : 'rgba(239, 68, 68, 0.3)'}`,
                color: verifyStatus.success ? '#34D399' : '#FCA5A5'
              }}>
                {verifyStatus.success ? <Check size={16} /> : <AlertCircle size={16} />}
                <span>{verifyStatus.message}</span>
              </div>
            )}
          </div>

          <div style={{ display: 'flex', gap: '10px' }}>
            <button
              className="btn btn-secondary"
              onClick={handleVerifyAI}
              disabled={verifying}
              style={{ flex: 1, justifyContent: 'center', borderColor: 'rgba(139, 92, 246, 0.4)', color: '#C084FC', fontSize: '0.82rem' }}
            >
              <Zap size={14} />
              <span>{verifying ? "Testing..." : "Verify AI Key"}</span>
            </button>

            <button
              className="btn btn-primary"
              onClick={handleSaveAI}
              style={{ background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)', fontSize: '0.82rem' }}
            >
              <Sparkles size={14} />
              <span>Save AI Settings</span>
            </button>
          </div>
        </div>

        {/* CARD GITOPS: Plug & Play GitOps Sentinel Settings */}
        <div style={{
          background: 'var(--bg-card)',
          border: '1px solid rgba(6, 182, 212, 0.35)',
          boxShadow: '0 0 30px rgba(6, 182, 212, 0.1)',
          borderRadius: '16px',
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between'
        }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '14px' }}>
              <div style={{
                width: '36px',
                height: '36px',
                borderRadius: '8px',
                background: 'linear-gradient(135deg, rgba(6, 182, 212, 0.25), rgba(139, 92, 246, 0.25))',
                border: '1px solid rgba(6, 182, 212, 0.4)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}>
                <GitBranch size={20} color="var(--accent-cyan)" />
              </div>
              <div>
                <h4 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#FFFFFF', margin: 0 }}>
                  Plug & Play GitOps Sentinel Target
                </h4>
                <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '2px 0 0 0' }}>
                  Connect your company's custom Git repository and target branches
                </p>
              </div>
            </div>

            <p style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', marginBottom: '16px', lineHeight: 1.5 }}>
              Specify the default Git target repository and authorization token for continuous multi-cluster configuration drift auditing.
            </p>

            {/* Target Git Repository URL */}
            <div style={{ marginBottom: '12px' }}>
              <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                Target Git Repository URL
              </label>
              <input 
                type="text" 
                placeholder="e.g. https://github.com/my-org/k8s-manifests"
                value={gitopsRepoUrl}
                onChange={(e) => setGitopsRepoUrl(e.target.value)}
                style={{ width: '100%', padding: '9px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#A7F3D0', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
              />
            </div>

            {/* Target Branch & Personal Access Token */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '16px' }}>
              <div>
                <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                  Target Branch
                </label>
                <select
                  value={gitopsTargetBranch}
                  onChange={(e) => setGitopsTargetBranch(e.target.value)}
                  style={{ width: '100%', padding: '9px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', fontSize: '0.82rem' }}
                >
                  {gitopsAvailableBranches.map(b => (
                    <option key={b} value={b}>{b}</option>
                  ))}
                </select>
              </div>

              <div>
                <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                  Personal Access Token (PAT)
                </label>
                <input 
                  type="password"
                  placeholder="ghp_******************** (Optional)"
                  value={gitopsAuthToken}
                  onChange={(e) => setGitopsAuthToken(e.target.value)}
                  style={{ width: '100%', padding: '9px 12px', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', color: '#F8FAFC', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                />
              </div>
            </div>
          </div>

          <button
            className="btn btn-primary"
            onClick={handleSaveGitOps}
            disabled={savingGitops}
            style={{ width: '100%', justifyContent: 'center', background: 'linear-gradient(135deg, #06B6D4, #3B82F6)', fontSize: '0.82rem', padding: '10px' }}
          >
            {savingGitops ? <RefreshCw size={14} className="spin" /> : <Plug size={14} />}
            <span>{savingGitops ? "Connecting to Git Remote..." : "🔌 Connect & Discover Remote Branches"}</span>
          </button>
        </div>

        {/* CARD 2: Security & Retention Settings */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Agent Secret Token Box */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Key size={16} color="var(--accent-purple)" />
              Agent Telemetry Secret Token (`X-Zelqora-Agent-Token`)
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
              Pass this token in HTTP headers when sending private telemetry pushes to `POST /api/v1/telemetry/push`.
            </p>
            <div style={{ display: 'flex', gap: '10px' }}>
              <input 
                type="text" 
                readOnly 
                value="zelqora-agent-secret-token-v1" 
                style={{ flex: 1, padding: '8px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#A7F3D0', fontFamily: 'monospace', borderRadius: '8px', fontSize: '0.85rem' }} 
              />
              <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); navigator.clipboard.writeText("zelqora-agent-secret-token-v1"); if (triggerToast) triggerToast("Agent Secret Token copied!", "success"); }}>
                Copy
              </button>
            </div>
          </div>

          {/* Data Retention & Purge Policy */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Trash2 size={16} color="#EF4444" />
              Metrics Retention & Database Cleanup
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
              Prune raw metric timeseries entries older than retention limit.
            </p>
            <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
              <select 
                value={retentionDays} 
                onChange={(e) => setRetentionDays(Number(e.target.value))}
                style={{ padding: '8px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', fontSize: '0.85rem' }}
              >
                <option value={7}>Retain 7 Days</option>
                <option value={14}>Retain 14 Days</option>
                <option value={30}>Retain 30 Days</option>
              </select>
              <button className="btn btn-secondary" onClick={handlePurgeMetrics} style={{ borderColor: 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}>
                Purge Stale Metrics
              </button>
            </div>
          </div>

          {/* Organization Info Box */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '14px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Shield size={16} color="var(--accent-cyan)" />
              Organization Security & Owner
            </div>
            <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <div><strong>Organization:</strong> Fleet DevOps Corp</div>
              <div><strong>Account Owner:</strong> Alex DevOps</div>
              <div><strong>Subscription:</strong> ZELQORA Enterprise Fleet Tier</div>
              <div><strong>Engine Version:</strong> v1.0.0 (API OpenAPI 3.0)</div>
            </div>
          </div>
        </div>
      </div>

      {/* Autonomous Continuous Self-Learning Engine (Free & Included) */}
      <div style={{
        background: 'linear-gradient(135deg, rgba(16, 185, 129, 0.08), rgba(6, 182, 212, 0.05))',
        border: '1px solid rgba(16, 185, 129, 0.3)',
        borderRadius: '16px',
        padding: '24px',
        display: 'flex',
        flexDirection: 'column',
        gap: '14px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <div style={{
              width: '36px',
              height: '36px',
              borderRadius: '8px',
              background: 'rgba(16, 185, 129, 0.2)',
              border: '1px solid rgba(16, 185, 129, 0.4)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center'
            }}>
              <Bot size={20} color="#34D399" />
            </div>
            <div>
              <h4 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#FFFFFF', margin: 0, display: 'flex', alignItems: 'center', gap: '8px' }}>
                Autonomous Continuous Self-Learning AI Engine
                <span style={{ fontSize: '0.68rem', padding: '2px 8px', borderRadius: '4px', background: 'rgba(16, 185, 129, 0.2)', color: '#34D399', fontWeight: 600 }}>
                  FREE & EMBEDDED
                </span>
              </h4>
              <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', margin: '3px 0 0 0' }}>
                Self-improving episodic memory: learns from every resolved incident, adapts remediation actions, and increases confidence scores over time.
              </p>
            </div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#34D399' }}>
              {learningStats.overall_confidence || 98.4}%
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Historical Accuracy Score</div>
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '12px', marginTop: '4px' }}>
          <div style={{ background: 'rgba(0,0,0,0.3)', padding: '12px 16px', borderRadius: '10px', border: '1px solid rgba(255,255,255,0.06)' }}>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Continuous Learning Status</div>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#34D399', marginTop: '4px' }}>
              🟢 {learningStats.status || 'Active & Reinforcing'}
            </div>
          </div>

          <div style={{ background: 'rgba(0,0,0,0.3)', padding: '12px 16px', borderRadius: '10px', border: '1px solid rgba(255,255,255,0.06)' }}>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Learned Failure Signatures</div>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#F8FAFC', marginTop: '4px' }}>
              {learningStats.total_patterns_learned || 4} Workload Patterns Cataloged
            </div>
          </div>

          <div style={{ background: 'rgba(0,0,0,0.3)', padding: '12px 16px', borderRadius: '10px', border: '1px solid rgba(255,255,255,0.06)' }}>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Reinforcement Loop</div>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#A78BFA', marginTop: '4px' }}>
              +1 Confidence / Healed Pod
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}


