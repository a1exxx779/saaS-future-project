import React, { useState, useEffect } from 'react';
import { apiFetch } from '../api/client';
import { Settings, Key, Trash2, Shield, Bot, Sparkles, Check, AlertCircle, Eye, EyeOff, Zap, Plug, GitBranch, RefreshCw, Download } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { AI_PROVIDERS, getAiProvider } from '../utils/aiProviders';
import AiInvestigationToggle from '../components/AiInvestigationToggle';
import MfaSettingsCard from '../components/MfaSettingsCard';
import PasswordCard from '../components/PasswordCard';
import useSystemStatus from '../hooks/useSystemStatus';

/**
 * @param {{
 *   user?: object | null,
 *   retentionDays: number,
 *   setRetentionDays: (...args: any[]) => any,
 *   handlePurgeMetrics: (...args: any[]) => any,
 *   onBackupRestored?: ((...args: any[]) => any) | null,
 *   onSessionRenewed?: (token: string) => void,
 *   triggerToast?: (...args: any[]) => any,
 * }} props
 */
export default function SettingsPage({
  user = null,
  retentionDays,
  setRetentionDays,
  handlePurgeMetrics,
  onBackupRestored = null,
  onSessionRenewed,
  triggerToast
}) {
  const systemStatus = useSystemStatus();
  const [aiEnabled, setAiEnabled] = useState(false);
  const [aiAutoHeal, setAiAutoHeal] = useState(true);
  const autoHealActive = aiAutoHeal && aiEnabled; // the server skips it while the organization's AI is off
  const [aiInvestigate, setAiInvestigate] = useState(false);
  const [aiProvider, setAiProvider] = useState('groq');
  const [aiBaseUrl, setAiBaseUrl] = useState('https://api.groq.com/openai/v1');
  const [aiApiKey, setAiApiKey] = useState('');
  const [aiModel, setAiModel] = useState('openai/gpt-oss-120b');
  const [showKey, setShowKey] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [verifyStatus, setVerifyStatus] = useState(null);
  const [availableModels, setAvailableModels] = useState([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const providerPreset = getAiProvider(aiProvider);
  // The saved key comes back masked ("sk-proj...abcd"): it can be kept on save, but not used to test a connection.
  const savedKeyShown = aiApiKey.includes('...');
  const needsKey = !providerPreset.keyless && (!aiApiKey || savedKeyShown);

  const [gitopsRepoUrl, setGitopsRepoUrl] = useState('');
  const [gitopsTargetBranch, setGitopsTargetBranch] = useState('main');
  const [gitopsManifestPath, setGitopsManifestPath] = useState('k8s/overlays/production');
  const [gitopsAvailableBranches, setGitopsAvailableBranches] = useState([]);
  const [gitopsAuthToken, setGitopsAuthToken] = useState('');
  const [savingGitops, setSavingGitops] = useState(false);

  const [promEnabled, setPromEnabled] = useState(false);
  const [promUrl, setPromUrl] = useState('');
  const [promToken, setPromToken] = useState('');
  const [lokiEnabled, setLokiEnabled] = useState(false);
  const [lokiUrl, setLokiUrl] = useState('');
  const [lokiToken, setLokiToken] = useState('');
  const [obsWindowMin, setObsWindowMin] = useState(15);
  const [obsMaxLogLines, setObsMaxLogLines] = useState(40);
  const [savingObs, setSavingObs] = useState(false);
  const [verifyingObs, setVerifyingObs] = useState(false);

  useEffect(() => {
    apiFetch('/api/v1/settings/ai-config')
      .then((res) => (res.ok ? res.json() : null))
      .then(data => {
        if (data) {
          setAiEnabled(data.enabled ?? false);
          setAiAutoHeal(data.auto_heal ?? true);
          setAiInvestigate(data.investigate ?? false);
          setAiProvider(data.provider || 'groq');
          setAiBaseUrl(data.base_url || 'https://api.groq.com/openai/v1');
          setAiModel(data.model_name || 'openai/gpt-oss-120b');
          if (data.masked_api_key) {
            setAiApiKey(data.masked_api_key);
          }
        }
      })
      .catch(() => {});

    apiFetch('/api/v1/gitops/config')
      .then((res) => (res.ok ? res.json() : null))
      .then(data => {
        if (!data) return;
        if (data.repo_url) setGitopsRepoUrl(data.repo_url);
        if (data.target_branch) setGitopsTargetBranch(data.target_branch);
        if (data.manifest_path) setGitopsManifestPath(data.manifest_path);
        if (data.available_branches) setGitopsAvailableBranches(data.available_branches);
      })
      .catch(() => {});

    apiFetch('/api/v1/settings/observability-context')
      .then((res) => (res.ok ? res.json() : null))
      .then(data => {
        if (data) {
          setPromEnabled(Boolean(data.prometheus_enabled));
          setPromUrl(data.prometheus_url || '');
          if (data.masked_prometheus_token) setPromToken(data.masked_prometheus_token);
          setLokiEnabled(Boolean(data.loki_enabled));
          setLokiUrl(data.loki_url || '');
          if (data.masked_loki_token) setLokiToken(data.masked_loki_token);
          if (data.query_window_minutes) setObsWindowMin(Number(data.query_window_minutes));
          if (data.max_log_lines) setObsMaxLogLines(Number(data.max_log_lines));
        }
      })
      .catch(() => {});
  }, []);

  const handleProviderChange = (id) => {
    const preset = getAiProvider(id);
    setAiProvider(preset.id);
    setAiBaseUrl(preset.baseUrl);
    setAiModel(preset.defaultModel);
    setAvailableModels([]);
    setVerifyStatus(null);
    // The server drops a saved key when the provider's address changes, so a masked one would only mislead.
    if (savedKeyShown) setAiApiKey('');
  };

  const handleFetchModels = async () => {
    if (needsKey) {
      if (triggerToast) triggerToast(savedKeyShown ? "Enter the API key again to discover models: the saved key isn't shown." : "Please enter an API Key first to discover models.", "warning");
      return;
    }
    soundFx.playClick();
    setLoadingModels(true);
    try {
      const res = await apiFetch('/api/v1/settings/ai-config/models', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          api_key: aiApiKey || '',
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
        if (triggerToast) triggerToast(`Found ${data.models.length} active models for ${providerPreset.name}!`, "success");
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
    if (needsKey) {
      if (triggerToast) triggerToast(savedKeyShown ? "Enter the API key again to test it: the saved key isn't shown." : "Please enter an AI API Key to test.", "warning");
      return;
    }
    soundFx.playClick();
    setVerifying(true);
    setVerifyStatus(null);
    try {
      const res = await apiFetch('/api/v1/settings/ai-config/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          api_key: aiApiKey || '',
          base_url: aiBaseUrl,
          model_name: aiModel,
          provider: aiProvider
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
      const res = await apiFetch('/api/v1/settings/ai-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: aiEnabled,
          auto_heal: aiAutoHeal,
          investigate: aiInvestigate,
          provider: aiProvider,
          base_url: aiBaseUrl,
          api_key: aiApiKey.includes('...') ? null : aiApiKey,
          model_name: aiModel
        })
      });
      if (res.ok) {
        const saved = await res.json().catch(() => null);
        if (saved) {
          setAiBaseUrl(saved.base_url || aiBaseUrl);
          setAiModel(saved.model_name || aiModel);
          if (saved.masked_api_key) setAiApiKey(saved.masked_api_key);
          else if (!saved.api_key_configured) setAiApiKey('');
        }
        if (triggerToast) triggerToast("Enterprise AI settings saved!", "success");
      } else {
        const err = await res.json().catch(() => null);
        if (triggerToast) triggerToast(`AI settings not saved: ${err?.detail || `HTTP ${res.status}`}`, "error");
      }
    } catch {
      if (triggerToast) triggerToast("Failed to save AI configuration.", "error");
    }
  };

  const handleSaveObservabilityContext = async () => {
    soundFx.playClick();
    setSavingObs(true);
    try {
      const res = await apiFetch('/api/v1/settings/observability-context', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prometheus_enabled: promEnabled,
          prometheus_url: promUrl,
          prometheus_auth_token: promToken.includes('...') || promToken.includes('****') ? null : promToken,
          loki_enabled: lokiEnabled,
          loki_url: lokiUrl,
          loki_auth_token: lokiToken.includes('...') || lokiToken.includes('****') ? null : lokiToken,
          query_window_minutes: Number(obsWindowMin) || 15,
          max_log_lines: Number(obsMaxLogLines) || 40,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        if (data.masked_prometheus_token) setPromToken(data.masked_prometheus_token);
        if (data.masked_loki_token) setLokiToken(data.masked_loki_token);
        if (triggerToast) triggerToast('Prometheus & Loki observability context saved!', 'success');
      } else {
        if (triggerToast) triggerToast(data.detail || 'Failed to save observability context.', 'error');
      }
    } catch (e) {
      if (triggerToast) triggerToast(`Error saving observability context: ${e.message}`, 'error');
    } finally {
      setSavingObs(false);
    }
  };

  const handleVerifyObservabilityContext = async () => {
    soundFx.playClick();
    setVerifyingObs(true);
    try {
      const res = await apiFetch('/api/v1/settings/observability-context/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prometheus_url: promUrl,
          prometheus_auth_token: promToken,
          loki_url: lokiUrl,
          loki_auth_token: lokiToken,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success) {
        if (triggerToast) triggerToast('Prometheus / Loki endpoints verified!', 'success');
      } else {
        const msg = data.detail || data.prometheus?.message || data.loki?.message || 'Verification failed.';
        if (triggerToast) triggerToast(msg, 'warning');
      }
    } catch (e) {
      if (triggerToast) triggerToast(`Verification error: ${e.message}`, 'error');
    } finally {
      setVerifyingObs(false);
    }
  };

  const handleSaveGitOps = async () => {
    soundFx.playClick();
    setSavingGitops(true);
    try {
      const res = await apiFetch('/api/v1/gitops/repository/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_url: gitopsRepoUrl,
          auth_token: gitopsAuthToken || undefined
        })
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) {
        const discovered = data.branches || gitopsAvailableBranches;
        setGitopsAvailableBranches(discovered);
        const chosenBranch = discovered.includes(gitopsTargetBranch)
          ? gitopsTargetBranch
          : (data.default_branch || discovered[0] || 'main');
        setGitopsTargetBranch(chosenBranch);
        await apiFetch('/api/v1/gitops/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            repo_url: gitopsRepoUrl,
            target_branch: chosenBranch,
            manifest_path: gitopsManifestPath.trim() || 'k8s/overlays/production',
          }),
        }).catch(() => {});
        if (triggerToast) {
          triggerToast(
            `🔌 Connected to ${gitopsRepoUrl} (branch '${chosenBranch}', path '${gitopsManifestPath.trim() || 'k8s/overlays/production'}')`,
            "success"
          );
        }
      } else {
        if (triggerToast) triggerToast(data.detail || "Failed to connect to Git repository.", "error");
      }
    } catch {
      if (triggerToast) triggerToast("Network error connecting to Git repository.", "error");
    } finally {
      setSavingGitops(false);
    }
  };

  const handleExportBackup = async () => {
    soundFx.playClick();
    try {
      const res = await apiFetch('/api/v1/system/export');
      if (!res.ok) {
        if (triggerToast) triggerToast("Failed to export tenant backup.", "error");
        return;
      }
      const bundle = await res.json();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `zelqora-backup-${bundle.org_id || 'tenant'}.json`;
      a.click();
      URL.revokeObjectURL(url);
      if (triggerToast) triggerToast("Tenant JSON backup downloaded!", "success");
    } catch {
      if (triggerToast) triggerToast("Failed to export tenant backup.", "error");
    }
  };

  const handleImportBackup = async (event) => {
    const file = event.target?.files?.[0];
    if (!file) return;
    soundFx.playClick();
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const res = await apiFetch('/api/v1/system/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(parsed),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        const cCount = data.restored_counts?.clusters ?? 0;
        const iCount = data.restored_counts?.incidents ?? 0;
        if (typeof onBackupRestored === 'function') {
          onBackupRestored();
        }
        if (triggerToast) {
          triggerToast(`Restored backup (${cCount} clusters, ${iCount} incidents)!`, 'success');
        }
      } else {
        if (triggerToast) triggerToast(data.detail || 'Failed to restore tenant backup.', 'error');
      }
    } catch (e) {
      if (triggerToast) triggerToast(`Invalid backup JSON file: ${e.message}`, 'error');
    } finally {
      event.target.value = '';
    }
  };

  return (
    <div className="zq-stack-lg">
      {/* Header */}
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '24px 28px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            flexShrink: 0,
            width: '42px',
            height: '42px',
            borderRadius: '10px',
            background: 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}>
            <Settings size={22} color="var(--color-white)" />
          </div>
          <div>
            <h3 style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--color-white)', margin: 0 }}>
              Organization & Telemetry Settings
            </h3>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: '4px 0 0 0' }}>
              Connect Custom Enterprise AI Keys, Agent Authentication, and Database Retention Policies
            </p>
          </div>
        </div>
      </div>

      {user && <PasswordCard onSessionRenewed={onSessionRenewed} triggerToast={triggerToast} />}
      {user && <MfaSettingsCard triggerToast={triggerToast} />}

      {/* Main Grid */}
      <div className="zq-settings-grid">
        {/* CARD 1: Custom Enterprise AI Key & Model */}
        <div style={{
          background: 'var(--bg-card)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.35)',
          boxShadow: '0 0 30px rgba(var(--rgb-violet-500), 0.1)',
          borderRadius: '16px',
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between'
        }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Bot size={20} color="var(--color-purple-400)" />
                <h4 style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>
                  Bring Your Own AI (Enterprise Key)
                </h4>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '0.8rem', color: 'var(--color-violet-400)' }}>
                <input 
                  type="checkbox" 
                  checked={aiEnabled} 
                  onChange={(e) => setAiEnabled(e.target.checked)} 
                  style={{ accentColor: 'var(--color-violet-500)' }}
                />
                <span>Enable Custom AI</span>
              </label>
            </div>

            <p style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', marginBottom: '12px', lineHeight: 1.5 }}>
              Use your organization's own key with Claude, OpenAI, Azure OpenAI, Groq, a local Ollama or any OpenAI-compatible service for diagnoses and the copilot. Without one, the built-in diagnosis answers.
            </p>

            {/* Autonomous Closed-Loop Self-Heal Toggle */}
            <div style={{
              background: autoHealActive ? 'rgba(var(--rgb-emerald-500), 0.1)' : 'rgba(var(--rgb-white), 0.04)',
              border: `1px solid ${autoHealActive ? 'rgba(var(--rgb-emerald-500), 0.35)' : 'rgba(var(--rgb-white), 0.1)'}`,
              borderRadius: '10px',
              padding: '10px 14px',
              marginBottom: '14px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '12px'
            }}>
              <div>
                <div style={{ fontSize: '0.82rem', fontWeight: 700, color: autoHealActive ? 'var(--color-emerald-400)' : 'var(--color-slate-200)', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <Zap size={14} color={autoHealActive ? 'var(--color-emerald-500)' : 'var(--color-slate-400)'} />
                  <span>Autonomous Closed-Loop Auto-Heal</span>
                </div>
                <div style={{ fontSize: '0.73rem', color: 'var(--text-muted)', marginTop: '2px' }}>
                  When a pod fails, ZELQORA prepares the fix by itself. It waits for your approval on the Approvals page, unless the cluster's fix policy is set to automatic.
                </div>
                {!aiEnabled && (
                  <div className="zq-autoheal-off">Does nothing yet: it starts once your own AI is connected and “Enable Custom AI” is on.</div>
                )}
              </div>
              <input
                type="checkbox"
                aria-label="Autonomous closed-loop auto-heal"
                checked={aiAutoHeal}
                onChange={(e) => setAiAutoHeal(e.target.checked)}
                style={{ accentColor: 'var(--color-emerald-500)', width: '16px', height: '16px', cursor: 'pointer' }}
              />
            </div>

            <AiInvestigationToggle checked={aiInvestigate} onChange={setAiInvestigate} />

            {/* Provider & Endpoint */}
            <div className="zq-cols zq-cols--field">
              <div>
                <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                  Provider
                </label>
                <select
                  value={aiProvider}
                  aria-label="AI provider"
                  onChange={(e) => handleProviderChange(e.target.value)}
                  style={{ width: '100%', padding: '9px 12px', background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', color: 'var(--color-white)', borderRadius: '8px', fontSize: '0.82rem' }}
                >
                  {AI_PROVIDERS.map((p) => (
                    <option key={p.id} value={p.id}>{p.option}</option>
                  ))}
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
                    disabled={loadingModels || needsKey}
                    style={{
                      background: 'transparent',
                      border: 'none',
                      color: 'var(--color-purple-400)',
                      fontSize: '0.72rem',
                      cursor: (loadingModels || needsKey) ? 'not-allowed' : 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px',
                      opacity: (loadingModels || needsKey) ? 0.5 : 1,
                      padding: 0
                    }}
                    title="Auto-discover live active models for this AI endpoint"
                  >
                    <RefreshCw size={11} className={loadingModels ? 'spin' : ''} />
                    <span>{loadingModels ? 'Scanning...' : 'Auto-Detect'}</span>
                  </button>
                </div>

                {availableModels && availableModels.length > 0 ? (
                  <select
                    aria-label="Model"
                    value={availableModels.includes(aiModel) ? aiModel : '__custom__'}
                    onChange={(e) => {
                      if (e.target.value !== '__custom__') {
                        setAiModel(e.target.value);
                      }
                    }}
                    style={{ width: '100%', padding: '9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-emerald-200)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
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
                    aria-label="Model"
                    value={aiModel}
                    onChange={(e) => setAiModel(e.target.value)}
                    placeholder={aiProvider === 'azure_openai' ? 'Your deployment name' : (providerPreset.defaultModel || 'Model id')}
                    style={{ width: '100%', padding: '9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-emerald-200)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                  />
                )}
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', marginTop: '6px' }}>
                  {providerPreset.models.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setAiModel(preset)}
                      style={{
                        background: aiModel === preset ? 'rgba(var(--rgb-violet-500), 0.3)' : 'rgba(var(--rgb-white), 0.05)',
                        border: `1px solid ${aiModel === preset ? 'var(--color-violet-400)' : 'rgba(var(--rgb-white), 0.1)'}`,
                        color: aiModel === preset ? 'var(--color-violet-100)' : 'var(--color-slate-400)',
                        fontSize: '0.7rem',
                        padding: '2px 7px',
                        borderRadius: '4px',
                        cursor: 'pointer',
                        fontFamily: 'monospace'
                      }}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* API Endpoint Base URL */}
            <div style={{ marginBottom: '12px' }}>
              <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                API Base URL
              </label>
              <input
                type="text"
                aria-label="API Base URL"
                value={aiBaseUrl}
                onChange={(e) => setAiBaseUrl(e.target.value)}
                readOnly={providerPreset.fixedBaseUrl}
                placeholder={providerPreset.baseUrlPlaceholder}
                style={{ width: '100%', padding: '9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-white)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
              />
              {providerPreset.fixedBaseUrl && (
                <p className="zq-field-hint">Claude is only called at Anthropic&apos;s own endpoint.</p>
              )}
              {aiProvider === 'azure_openai' && (
                <p className="zq-field-hint">Your resource&apos;s v1 endpoint, ending in /openai/v1. The model is your deployment name.</p>
              )}
            </div>

            {/* API Key Input */}
            <div style={{ marginBottom: '16px' }}>
              <label style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                API Key
              </label>
              <div style={{ position: 'relative' }}>
                <input
                  type={showKey ? "text" : "password"}
                  aria-label="API Key"
                  value={aiApiKey}
                  onChange={(e) => setAiApiKey(e.target.value)}
                  placeholder={providerPreset.keyPlaceholder}
                  style={{ width: '100%', padding: '9px 40px 9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                />
                <button
                  type="button"
                  onClick={() => setShowKey(!showKey)}
                  aria-label={showKey ? 'Hide API key' : 'Show API key'}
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
                background: verifyStatus.success ? 'rgba(var(--rgb-emerald-500), 0.12)' : 'rgba(var(--rgb-red-500), 0.12)',
                border: `1px solid ${verifyStatus.success ? 'rgba(var(--rgb-emerald-500), 0.3)' : 'rgba(var(--rgb-red-500), 0.3)'}`,
                color: verifyStatus.success ? 'var(--color-emerald-400)' : 'var(--color-red-300)'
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
              style={{ flex: 1, justifyContent: 'center', borderColor: 'rgba(var(--rgb-violet-500), 0.4)', color: 'var(--color-purple-400)', fontSize: '0.82rem' }}
            >
              <Zap size={14} />
              <span>{verifying ? "Testing..." : "Verify AI Key"}</span>
            </button>

            <button
              className="btn btn-primary"
              onClick={handleSaveAI}
              style={{ background: 'linear-gradient(135deg, var(--color-violet-500), var(--color-cyan-500))', fontSize: '0.82rem' }}
            >
              <Sparkles size={14} />
              <span>Save AI Settings</span>
            </button>
          </div>
        </div>

        {/* CARD GITOPS: Plug & Play GitOps Sentinel Settings */}
        <div style={{
          background: 'var(--bg-card)',
          border: '1px solid rgba(var(--rgb-cyan-500), 0.35)',
          boxShadow: '0 0 30px rgba(var(--rgb-cyan-500), 0.1)',
          borderRadius: '16px',
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between'
        }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '14px' }}>
              <div style={{
                flexShrink: 0,
                width: '36px',
                height: '36px',
                borderRadius: '8px',
                background: 'linear-gradient(135deg, rgba(var(--rgb-cyan-500), 0.25), rgba(var(--rgb-violet-500), 0.25))',
                border: '1px solid rgba(var(--rgb-cyan-500), 0.4)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}>
                <GitBranch size={20} color="var(--accent-cyan)" />
              </div>
              <div>
                <h4 style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--color-white)', margin: 0 }}>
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
                style={{ width: '100%', padding: '9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-emerald-200)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
              />
            </div>

            {/* Target Branch, Manifest Path & Personal Access Token */}
            <div style={{ marginBottom: '12px' }}>
              <label htmlFor="settings-manifest-kustomize-helm-subdirectory-pat" style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                Manifest / Kustomize / Helm Subdirectory Path
              </label>
              <input id="settings-manifest-kustomize-helm-subdirectory-pat"
                type="text"
                placeholder="k8s/overlays/production"
                value={gitopsManifestPath}
                onChange={(e) => setGitopsManifestPath(e.target.value)}
                style={{ width: '100%', padding: '9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
              />
            </div>

            <div className="zq-cols zq-cols--field">
              <div>
                <label htmlFor="settings-target-branch" style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                  Target Branch
                </label>
                <select id="settings-target-branch"
                  value={gitopsTargetBranch}
                  onChange={(e) => setGitopsTargetBranch(e.target.value)}
                  style={{ width: '100%', padding: '9px 12px', background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', color: 'var(--color-white)', borderRadius: '8px', fontSize: '0.82rem' }}
                >
                  {(gitopsAvailableBranches.length ? gitopsAvailableBranches : [gitopsTargetBranch]).map(b => (
                    <option key={b} value={b}>{b}</option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="settings-personal-access-token-pat" style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'block', marginBottom: '4px', fontWeight: 600 }}>
                  Personal Access Token (PAT)
                </label>
                <input id="settings-personal-access-token-pat" 
                  type="password"
                  placeholder="ghp_******************** (Optional)"
                  value={gitopsAuthToken}
                  onChange={(e) => setGitopsAuthToken(e.target.value)}
                  style={{ width: '100%', padding: '9px 12px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', borderRadius: '8px', fontSize: '0.82rem', fontFamily: 'monospace' }}
                />
              </div>
            </div>
          </div>

          <button
            className="btn btn-primary"
            onClick={handleSaveGitOps}
            disabled={savingGitops || !gitopsRepoUrl.trim()}
            style={{ width: '100%', justifyContent: 'center', background: 'linear-gradient(135deg, var(--color-cyan-500), var(--color-blue-500))', fontSize: '0.82rem', padding: '10px' }}
          >
            {savingGitops ? <RefreshCw size={14} className="spin" /> : <Plug size={14} />}
            <span>{savingGitops ? "Connecting to Git Remote..." : <><span aria-hidden="true">🔌</span> Connect & Discover Remote Branches</>}</span>
          </button>
        </div>

        {/* CARD 2: Security & Retention Settings */}
        <div className="zq-stack-lg">
          {/* Prometheus & Loki Observability Context Enrichment */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--color-white)', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Zap size={16} color="var(--accent-cyan)" />
              Prometheus & Loki AI Diagnosis Context
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px', lineHeight: 1.5 }}>
              Enrich AI root-cause diagnosis with live PromQL metrics (CPU rate, working-set RAM, restarts) and LogQL historical container logs.
            </p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginBottom: '12px' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.8rem', color: 'var(--color-slate-200)' }}>
                <input type="checkbox" checked={promEnabled} onChange={(e) => setPromEnabled(e.target.checked)} />
                <span>Enable Prometheus Context (`PromQL`)</span>
              </label>
              <div className="zq-cols zq-cols--wide-first">
                <input
                  type="text"
                  placeholder="https://prometheus.example.com"
                  value={promUrl}
                  onChange={(e) => setPromUrl(e.target.value)}
                  style={{ padding: '8px 10px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-emerald-200)', borderRadius: '8px', fontSize: '0.8rem', fontFamily: 'monospace' }}
                />
                <input
                  type="password"
                  placeholder="Bearer Token (Optional)"
                  value={promToken}
                  onChange={(e) => setPromToken(e.target.value)}
                  style={{ padding: '8px 10px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', borderRadius: '8px', fontSize: '0.8rem', fontFamily: 'monospace' }}
                />
              </div>

              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.8rem', color: 'var(--color-slate-200)', marginTop: '4px' }}>
                <input type="checkbox" checked={lokiEnabled} onChange={(e) => setLokiEnabled(e.target.checked)} />
                <span>Enable Grafana Loki Context (`LogQL`)</span>
              </label>
              <div className="zq-cols zq-cols--wide-first">
                <input
                  type="text"
                  placeholder="https://loki.example.com"
                  value={lokiUrl}
                  onChange={(e) => setLokiUrl(e.target.value)}
                  style={{ padding: '8px 10px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-emerald-200)', borderRadius: '8px', fontSize: '0.8rem', fontFamily: 'monospace' }}
                />
                <input
                  type="password"
                  placeholder="Bearer Token (Optional)"
                  value={lokiToken}
                  onChange={(e) => setLokiToken(e.target.value)}
                  style={{ padding: '8px 10px', background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', color: 'var(--color-slate-50)', borderRadius: '8px', fontSize: '0.8rem', fontFamily: 'monospace' }}
                />
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '4px', flexWrap: 'wrap' }}>
                <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>Window (min):</span>
                <input
                  type="number"
                  aria-label="Window (minutes)"
                  min={1}
                  max={1440}
                  value={obsWindowMin}
                  onChange={(e) => setObsWindowMin(Number(e.target.value))}
                  style={{ width: '74px', padding: '6px 10px', background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', color: 'var(--color-white)', borderRadius: '8px', fontSize: '0.8rem' }}
                />
                <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>Max Logs:</span>
                <input
                  type="number"
                  aria-label="Max log lines"
                  min={5}
                  max={200}
                  value={obsMaxLogLines}
                  onChange={(e) => setObsMaxLogLines(Number(e.target.value))}
                  style={{ width: '70px', padding: '6px 10px', background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', color: 'var(--color-white)', borderRadius: '8px', fontSize: '0.8rem' }}
                />
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={handleVerifyObservabilityContext}
                  disabled={verifyingObs}
                  style={{ fontSize: '0.78rem', padding: '7px 12px' }}
                >
                  {verifyingObs ? 'Verifying...' : 'Verify Endpoints'}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleSaveObservabilityContext}
                  disabled={savingObs}
                  style={{ fontSize: '0.78rem', padding: '7px 12px' }}
                >
                  {savingObs ? 'Saving...' : 'Save Context Config'}
                </button>
              </div>
            </div>
          </div>

          {/* Agent Secret Token Policy */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--color-white)', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Key size={16} color="var(--accent-purple)" />
              Per-Cluster Dynamic Agent Tokens (`X-Zelqora-Agent-Token`)
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '10px', lineHeight: 1.5 }}>
              Global master tokens are disabled for zero-trust security. Every cluster receives a unique SHA-256 hashed dynamic agent token upon registration.
            </p>
            <div style={{ padding: '10px 12px', background: 'rgba(var(--rgb-violet-500), 0.08)', border: '1px solid rgba(var(--rgb-violet-500), 0.25)', borderRadius: '8px', fontSize: '0.76rem', color: 'var(--color-violet-200)' }}>
              To view or rotate a cluster&apos;s agent token, open <strong>Clusters → Inspect → Agent Token</strong>.
            </div>
          </div>

          {/* Data Retention & Purge Policy */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--color-white)', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Trash2 size={16} color="var(--color-red-500)" />
              Metrics Retention & Database Cleanup
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
              Prune raw metric timeseries entries older than retention limit.
            </p>
            <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
              <select 
                aria-label="Retention period"
                value={retentionDays} 
                onChange={(e) => setRetentionDays(Number(e.target.value))}
                style={{ padding: '8px 12px', background: 'var(--color-slate-900)', border: '1px solid var(--border-color)', color: 'var(--color-white)', borderRadius: '8px', fontSize: '0.85rem' }}
              >
                <option value={7}>Retain 7 Days</option>
                <option value={14}>Retain 14 Days</option>
                <option value={30}>Retain 30 Days</option>
              </select>
              <button className="btn btn-secondary" onClick={handlePurgeMetrics} style={{ borderColor: 'rgba(var(--rgb-red-500), 0.4)', color: 'var(--color-red-300)' }}>
                Purge Stale Metrics
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={handleExportBackup}
                style={{ borderColor: 'rgba(var(--rgb-blue-500), 0.4)', color: 'var(--color-blue-300)', display: 'inline-flex', alignItems: 'center', gap: '6px' }}
              >
                <Download size={14} />
                <span>Export Backup (.json)</span>
              </button>
              <label
                className="btn btn-secondary"
                style={{ borderColor: 'rgba(var(--rgb-emerald-500), 0.4)', color: 'var(--color-emerald-300)', display: 'inline-flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}
              >
                <span>Import Backup (.json)</span>
                <input type="file" accept=".json,application/json" onChange={handleImportBackup} style={{ display: 'none' }} />
              </label>
            </div>
          </div>

          {/* Organization Info Box */}
          <div style={{ background: 'rgba(var(--rgb-black), 0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--color-white)', marginBottom: '14px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Shield size={16} color="var(--accent-cyan)" />
              Organization Security & Owner
            </div>
            <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <div><strong>Organization ID:</strong> {user?.org_id || 'org-default'}</div>
              <div><strong>Account Owner:</strong> {user?.full_name || user?.email || 'Authenticated Operator'} {user?.role ? `(${user.role})` : ''}</div>
              <div><strong>Backend Version:</strong> {systemStatus.version ? `v${systemStatus.version}` : 'Unknown'}</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}


