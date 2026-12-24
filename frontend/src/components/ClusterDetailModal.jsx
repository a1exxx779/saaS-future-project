import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import {
  AlertOctagon,
  Bot,
  Clock,
  Key,
  Layers,
  RefreshCw,
  Server,
  Trash2,
  Zap,
} from 'lucide-react';
import Modal from './Modal';
import { classifyRemediationAction, confirmPlannedFix, firstFixableIssue } from '../utils/remediationClassifier';
import { isRemediationInFlight, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { clusterHealth } from '../utils/clusterHealth';
import { ClusterDetailBanners } from './cluster-detail/ClusterDetailBanners';
import { ClusterIssuesTab } from './cluster-detail/ClusterIssuesTab';
import {
  ClusterEventsTab,
  ClusterNamespacesTab,
  ClusterNodesTab,
  ClusterSecurityTab,
} from './cluster-detail/ClusterDetailTabs';

// 3 s apart: 5 minutes, longer than the agent needs to verify a fix and report back.
const TRACK_FIX_MAX_POLLS = 100;

function safeCopyToClipboard(text) {
  if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    navigator.clipboard.writeText(text).catch(() => {});
    return;
  }
  if (typeof document !== 'undefined') {
    try {
      const textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.setAttribute('readonly', '');
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      textarea.remove();
    } catch {
      // Ignore fallback copy failures in restricted environments
    }
  }
}

/**
 * `detailLoaded` says whether `cluster` has its pods, nodes and namespaces yet; `detailError` why they couldn't load.
 *
 * @param {{
 *   cluster: (import('../types/api').ClusterSummary & Partial<import('../types/api').ClusterOverview>) | null | undefined;
 *   detailLoaded?: boolean;
 *   detailError?: string;
 *   onReloadDetail?: (() => void) | null;
 *   onClose: () => void;
 *   onDeleteCluster?: ((clusterId: string) => void) | null;
 *   onNavigateApprovals?: (() => void) | null;
 * }} props
 */
export default function ClusterDetailModal({
  cluster, detailLoaded = true, detailError = '', onReloadDetail = null, onClose, onDeleteCluster = null, onNavigateApprovals = null,
}) {
  const [activeTab, setActiveTab] = useState('issues');
  const [workloadView, setWorkloadView] = useState('failing');
  const [workloadSearch, setWorkloadSearch] = useState('');
  const [copiedCmd, setCopiedCmd] = useState(null);
  const [healingResult, setHealingResult] = useState(null);
  const [healingLoading, setHealingLoading] = useState(false);
  const [aiScanLoading, setAiScanLoading] = useState(false);
  const [aiScanResult, setAiScanResult] = useState(null);
  const [remediationHistory, setRemediationHistory] = useState([]);
  const [showRawStderr, setShowRawStderr] = useState(false);
  const [copiedFix, setCopiedFix] = useState(false);
  const [events, setEvents] = useState([]);
  const [tokenInfo, setTokenInfo] = useState(null);
  const [rotatingToken, setRotatingToken] = useState(false);
  const [freshToken, setFreshToken] = useState(null);
  // Why the last rotation failed (only admins may rotate), shown instead of nothing happening.
  const [rotateError, setRotateError] = useState(null);
  const [copiedToken, setCopiedToken] = useState(false);

  const [trackedActionId, setTrackedActionId] = useState(null);

  const clusterId = cluster?.cluster_id || cluster?.id;
  // The header button fixes the first issue that has an automatic fix; the others have their own buttons below.
  const hasIssues = Boolean(cluster?.issues?.length);
  const topIssue = firstFixableIssue(cluster?.issues);
  const topRemediation = classifyRemediationAction(topIssue || (cluster?.issues && cluster.issues[0]));

  const fetchRemediationStatus = useCallback(async (isCancelled = () => false) => {
    if (!clusterId) return;
    const checkCancelled = () => (typeof isCancelled === 'function' ? isCancelled() : false);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/remediation-status`);
      if (res.ok) {
        const data = await res.json();
        if (!checkCancelled() && data && Array.isArray(data.actions)) {
          setRemediationHistory(data.actions);
        }
      }
    } catch {
      // Ignore network errors
    }
  }, [clusterId]);

  const fetchTokenInfo = useCallback(async (isCancelled = () => false) => {
    if (!clusterId) return;
    const checkCancelled = () => (typeof isCancelled === 'function' ? isCancelled() : false);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/token`);
      if (res.ok) {
        const data = await res.json();
        if (!checkCancelled()) {
          setTokenInfo(data);
          if (data.agent_token) {
            setFreshToken(data.agent_token);
          }
        }
      }
    } catch (e) {
      console.warn('Failed to fetch token info', e);
    }
  }, [clusterId]);

  useEffect(() => {
    if (!clusterId) return undefined;
    let cancelled = false;
    const isCancelled = () => cancelled;

    setTokenInfo(null);
    setFreshToken(null);
    setRemediationHistory([]);
    setAiScanResult(null);
    setHealingResult(null);
    setShowRawStderr(false);
    setWorkloadSearch('');

    apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/events`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled) {
          setEvents(Array.isArray(data) ? data : []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setEvents([]);
        }
      });
    fetchTokenInfo(isCancelled);
    fetchRemediationStatus(isCancelled);
    setTrackedActionId(null);

    return () => {
      cancelled = true;
    };
  }, [clusterId, fetchTokenInfo, fetchRemediationStatus]);

  // A fix's status changed after the agent's report (it regressed, or another tab's fix finished): show it now.
  useEffect(() => {
    if (!clusterId) return undefined;
    const onUpdate = (event) => {
      if (event.detail?.cluster_id === clusterId) fetchRemediationStatus();
    };
    window.addEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    return () => window.removeEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
  }, [clusterId, fetchRemediationStatus]);

  // Follow a fix the agent is running until it reports back, so the result shows without a manual refresh.
  // The agent can take about 2.5 minutes (pickup, rollout wait, settle, rollback if needed): poll for 5.
  const trackedStatus = trackedActionId
    ? remediationHistory.find((a) => a.action_id === trackedActionId)?.status
    : null;
  const keepPolling = Boolean(trackedActionId) && (trackedStatus == null || isRemediationInFlight(trackedStatus));
  useEffect(() => {
    if (!keepPolling) return undefined;
    let polls = 0;
    const timer = setInterval(() => {
      polls += 1;
      fetchRemediationStatus();
      if (polls >= TRACK_FIX_MAX_POLLS) {
        clearInterval(timer);
        setTrackedActionId(null);
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [keepPolling, fetchRemediationStatus]);

  if (!cluster) return null;

  const handleAiScanAndHeal = async () => {
    setAiScanLoading(true);
    setAiScanResult(null);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/ai-scan?auto_heal=true`, {
        method: 'POST',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setAiScanResult({
          status: 'FAILED',
          message: data?.detail || data?.message || `AI scan failed (HTTP ${res.status}).`,
        });
        return;
      }
      setAiScanResult(data);
      fetchRemediationStatus();
    } catch (e) {
      setAiScanResult({
        status: 'FAILED',
        message: e.message || 'Failed to execute autonomous AI scan.',
      });
    } finally {
      setAiScanLoading(false);
    }
  };

  const handleRotateToken = async () => {
    if (!window.confirm(`Rotate agent authentication token for '${cluster.name}'? Active push agents will need the new token.`)) {
      return;
    }
    setRotatingToken(true);
    setRotateError(null);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/token/rotate`, { method: 'POST' });
      if (res.ok) {
        const data = await res.json();
        setTokenInfo(data);
        setFreshToken(data.agent_token);
      } else if (res.status === 403) {
        setRotateError('Only an admin can rotate the agent token. Ask an admin of your organization to rotate it.');
      } else {
        const data = await res.json().catch(() => ({}));
        setRotateError(`The token was not rotated: ${data.detail || `HTTP ${res.status}`}`);
      }
    } catch (e) {
      console.error('Failed to rotate token', e);
      setRotateError('The token was not rotated: ZELQORA could not be reached.');
    } finally {
      setRotatingToken(false);
    }
  };

  const handleCopyCmd = (cmd, idx) => {
    safeCopyToClipboard(cmd);
    setCopiedCmd(idx);
    setTimeout(() => setCopiedCmd(null), 3000);
  };

  const handleCopyFix = (cmd) => {
    safeCopyToClipboard(cmd);
    setCopiedFix(true);
    setTimeout(() => setCopiedFix(false), 3000);
  };

  const handleSelfHeal = async (podName, namespace, action) => {
    setHealingLoading(true);
    setHealingResult(null);
    try {
      const res = await apiFetch(
        `/api/v1/clusters/${encodeURIComponent(clusterId)}/self-heal?pod_name=${encodeURIComponent(podName)}&namespace=${encodeURIComponent(namespace)}&action=${encodeURIComponent(action)}`,
        { method: 'POST' }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setHealingResult({
          ...data,
          status: 'FAILED',
          error_category: data?.error_category || `HTTP ${res.status}`,
          error_message: data?.error_message || data?.detail || data?.message || 'Remediation request failed.',
        });
        return;
      }
      setHealingResult(data);
      if (data?.action_id) setTrackedActionId(data.action_id);
      fetchRemediationStatus();
    } catch (e) {
      setHealingResult({
        status: 'FAILED',
        error_code: 'K8S_ERR_CLUSTER_UNREACHABLE',
        error_category: 'API Connection Dropped',
        error_message: 'Unable to reach the ZELQORA server.',
        raw_stderr: e.message || 'Network request failed',
        blast_radius: 'Nothing was sent to the cluster.',
        message: 'The connection dropped before the fix could be sent. Nothing changed in the cluster.',
      });
    } finally {
      setHealingLoading(false);
    }
  };

  const statusColor = {
    healthy: 'var(--status-healthy)',
    warning: 'var(--status-warning)',
    critical: 'var(--status-critical)',
    offline: 'var(--text-secondary)',
  }[clusterHealth(cluster)];

  return (
    <Modal
      onClose={onClose}
      maxWidth="960px"
      ariaLabelledBy="cluster-detail-modal-title"
      headerContent={(
        <div>
          <h2 id="cluster-detail-modal-title" style={{ fontSize: '1.4rem' }}>
            {cluster.name} — Fleet Telemetry Inspector
          </h2>
          <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)' }}>
            Provider: {cluster.provider} • ID: {clusterId} • Status:{' '}
            <span style={{ color: statusColor, fontWeight: 600 }}>{cluster.overall_status}</span>
          </p>
        </div>
      )}
      headerActions={(
        <>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={handleAiScanAndHeal}
            disabled={aiScanLoading || healingLoading}
            style={{
              padding: '6px 14px',
              fontSize: '0.8rem',
              background: 'linear-gradient(135deg, rgba(var(--rgb-violet-500), 0.25), rgba(var(--rgb-cyan-500), 0.25))',
              border: '1px solid rgba(var(--rgb-violet-500), 0.5)',
              color: 'var(--color-purple-200)',
              cursor: aiScanLoading || healingLoading ? 'not-allowed' : 'pointer',
            }}
            title="Run connected AI Agent to scan cluster telemetry, diagnose failing pods, and queue verified self-healing"
          >
            {aiScanLoading ? <RefreshCw size={14} className="spin" /> : <Bot size={14} color="var(--color-purple-400)" />}
            <span>{aiScanLoading ? 'AI Scanning...' : <><span aria-hidden="true">🤖</span> AI Scan & Heal</>}</span>
          </button>

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              if (!topIssue || !confirmPlannedFix(topRemediation.plan)) return;
              handleSelfHeal(topIssue.pod_name, topIssue.namespace || 'default', topRemediation.action);
            }}
            disabled={healingLoading || !topRemediation.automatic}
            style={{
              padding: '6px 14px',
              fontSize: '0.8rem',
              background:
                cluster.overall_status === 'Offline'
                  ? 'linear-gradient(135deg, var(--color-slate-500), var(--color-slate-600))'
                  : hasIssues
                    ? topRemediation.badgeColor
                    : 'linear-gradient(135deg, var(--color-emerald-500), var(--color-emerald-600))',
              boxShadow: hasIssues && cluster.overall_status !== 'Offline' ? topRemediation.boxShadow : 'none',
              cursor: healingLoading || !topRemediation.automatic ? 'not-allowed' : 'pointer',
            }}
            title={
              !detailLoaded
                ? 'The failing pods are not loaded yet.'
                : !hasIssues
                  ? 'No failing pods to fix.'
                  : topIssue
                    ? `${topIssue.pod_name}: ${topRemediation.description}`
                    : 'None of the failing pods has a safe automatic fix. Each issue below says what to do.'
            }
          >
            {healingLoading ? <RefreshCw size={14} className="spin" /> : <Zap size={14} />}
            <span>
              {healingLoading
                ? 'Sending fix...'
                : !detailLoaded
                  ? 'Failing pods not loaded'
                  : !hasIssues
                  ? 'No failing pods'
                  : topRemediation.label}
            </span>
          </button>

          {onDeleteCluster && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                if (window.confirm(`Disconnect and remove cluster '${cluster.name}' from your ZELQORA fleet?`)) {
                  onDeleteCluster(clusterId);
                  onClose();
                }
              }}
              style={{ padding: '6px 12px', fontSize: '0.8rem', color: 'var(--color-red-400)' }}
            >
              <Trash2 size={14} />
              <span>Disconnect Cluster</span>
            </button>
          )}
        </>
      )}
    >
      <ClusterDetailBanners
        cluster={cluster}
        healingLoading={healingLoading}
        aiScanResult={aiScanResult}
        setAiScanResult={setAiScanResult}
        remediationHistory={remediationHistory}
        fetchRemediationStatus={fetchRemediationStatus}
        healingResult={healingResult}
        setHealingResult={setHealingResult}
        copiedFix={copiedFix}
        handleCopyFix={handleCopyFix}
        showRawStderr={showRawStderr}
        setShowRawStderr={setShowRawStderr}
        onNavigateApprovals={onNavigateApprovals}
      />

      {detailError && (
        <div className="zq-approvals-error" role="alert">
          <span>
            Couldn&apos;t load this cluster&apos;s pods, nodes and namespaces: {detailError}
            {detailLoaded && ' Those shown may be out of date.'}
          </span>
          <button type="button" className="btn btn-secondary" onClick={onReloadDetail}>Try again</button>
        </div>
      )}

      <div className="zq-tab-bar">
        <button
          type="button"
          className={`btn zq-tab-btn ${activeTab === 'issues' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('issues')}
        >
          <AlertOctagon size={16} />
          <span>Pod Issues & AI Fixes ({cluster.problematic_pods_count})</span>
        </button>
        <button
          type="button"
          className={`btn zq-tab-btn ${activeTab === 'events' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('events')}
        >
          <Clock size={16} />
          <span>K8s Warning Events Timeline</span>
        </button>
        <button
          type="button"
          className={`btn zq-tab-btn ${activeTab === 'nodes' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('nodes')}
        >
          <Server size={16} />
          <span>Nodes ({cluster.total_nodes})</span>
        </button>
        <button
          type="button"
          className={`btn zq-tab-btn ${activeTab === 'namespaces' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('namespaces')}
        >
          <Layers size={16} />
          <span>Namespaces{detailLoaded && ` (${cluster.namespaces ? cluster.namespaces.length : 0})`}</span>
        </button>
        <button
          type="button"
          className={`btn zq-tab-btn ${activeTab === 'security' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => {
            setActiveTab('security');
            fetchTokenInfo();
          }}
        >
          <Key size={16} />
          <span>Security & Agent Token</span>
        </button>
      </div>

      {!detailLoaded && !detailError && ['issues', 'nodes', 'namespaces'].includes(activeTab) && (
        <p className="zq-empty-cell" role="status">Loading this cluster&apos;s {activeTab === 'issues' ? 'pods' : activeTab}…</p>
      )}
      {detailLoaded && activeTab === 'issues' && (
        <ClusterIssuesTab
          cluster={cluster}
          workloadView={workloadView}
          setWorkloadView={setWorkloadView}
          workloadSearch={workloadSearch}
          setWorkloadSearch={setWorkloadSearch}
          copiedCmd={copiedCmd}
          handleCopyCmd={handleCopyCmd}
          handleSelfHeal={handleSelfHeal}
        />
      )}
      {activeTab === 'events' && <ClusterEventsTab events={events} />}
      {detailLoaded && activeTab === 'nodes' && <ClusterNodesTab nodes={cluster.nodes || []} />}
      {detailLoaded && activeTab === 'namespaces' && <ClusterNamespacesTab namespaces={cluster.namespaces || []} />}
      {activeTab === 'security' && (
        <ClusterSecurityTab
          cluster={cluster}
          tokenInfo={tokenInfo}
          rotatingToken={rotatingToken}
          handleRotateToken={handleRotateToken}
          freshToken={freshToken}
          copiedToken={copiedToken}
          setCopiedToken={setCopiedToken}
          copiedCmd={copiedCmd}
          handleCopyCmd={handleCopyCmd}
          rotateError={rotateError}
        />
      )}
    </Modal>
  );
}
