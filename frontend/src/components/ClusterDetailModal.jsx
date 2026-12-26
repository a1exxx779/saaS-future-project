import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import {
  Bot,
  Box,
  Clock,
  Key,
  Layers,
  RefreshCw,
  Server,
  Trash2,
  Zap,
} from 'lucide-react';
import Modal from './Modal';
import StateBadge from './StateBadge';
import { useNow } from '../hooks/useNow';
import { classifyRemediationAction, confirmPlannedFix, firstFixableIssue } from '../utils/remediationClassifier';
import { isRemediationInFlight, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { clusterRow } from '../utils/clusterRows';
import { timeAgo } from '../utils/clusterState';
import { ClusterDetailBanners } from './cluster-detail/ClusterDetailBanners';
import { ClusterIssuesTab } from './cluster-detail/ClusterIssuesTab';
import {
  ClusterEventsTab,
  ClusterNamespacesTab,
  ClusterNodesTab,
  ClusterSecurityTab,
} from './cluster-detail/ClusterDetailTabs';
import '../styles/dialogs.css';

// 3 s apart: 5 minutes, longer than the agent needs to verify a fix and report back.
const TRACK_FIX_MAX_POLLS = 100;

const TABS = [
  { id: 'issues', label: 'Pods', Icon: Box },
  { id: 'events', label: 'History', Icon: Clock },
  { id: 'nodes', label: 'Nodes', Icon: Server },
  { id: 'namespaces', label: 'Namespaces', Icon: Layers },
  { id: 'security', label: 'Agent and token', Icon: Key },
];

/** When what is shown was reported. */
function reportAge(cluster, lastReport, now) {
  if (cluster.is_mock) return 'Demo data';
  return lastReport === null ? 'No report yet' : `Last report ${timeAgo(lastReport, now)}`;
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
  const [healingResult, setHealingResult] = useState(null);
  const [healingLoading, setHealingLoading] = useState(false);
  const [aiScanLoading, setAiScanLoading] = useState(false);
  const [aiScanResult, setAiScanResult] = useState(null);
  const [remediationHistory, setRemediationHistory] = useState([]);
  const [events, setEvents] = useState(null);
  const [eventsFailed, setEventsFailed] = useState(false);
  const [tokenInfo, setTokenInfo] = useState(null);
  const [rotatingToken, setRotatingToken] = useState(false);
  const [freshToken, setFreshToken] = useState(null);
  // Why the last rotation failed (only admins may rotate), shown instead of nothing happening.
  const [rotateError, setRotateError] = useState(null);
  const now = useNow();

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
    setWorkloadSearch('');
    setEvents(null);
    setEventsFailed(false);

    apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/events`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancelled) return;
        if (Array.isArray(data)) setEvents(data);
        else setEventsFailed(true);
      })
      .catch(() => {
        if (!cancelled) setEventsFailed(true);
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
    if (!window.confirm(`Replace the agent token of '${cluster.name}'? Its agent stops reporting until it has the new one.`)) {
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
        setRotateError('Only an admin can replace the agent token. Ask an admin of your organization to replace it.');
      } else {
        const data = await res.json().catch(() => ({}));
        setRotateError(`The token was not replaced: ${data.detail || `HTTP ${res.status}`}`);
      }
    } catch (e) {
      console.error('Failed to rotate token', e);
      setRotateError('The token was not replaced: ZELQORA could not be reached.');
    } finally {
      setRotatingToken(false);
    }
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

  const { health, label, lastReport } = clusterRow(cluster);
  const busy = aiScanLoading || healingLoading;
  const tabCount = { nodes: cluster.total_nodes, namespaces: detailLoaded ? (cluster.namespaces || []).length : null };

  return (
    <Modal
      onClose={onClose}
      maxWidth="960px"
      ariaLabelledBy="cluster-detail-modal-title"
      headerContent={(
        <div>
          <h2 id="cluster-detail-modal-title">{cluster.name}</h2>
          <div className="zq-dialog-facts">
            <StateBadge health={health}>{label}</StateBadge>
            <span>{reportAge(cluster, lastReport, now)}</span>
            <span>{cluster.provider}</span>
            <code>{clusterId}</code>
          </div>
        </div>
      )}
      headerActions={(
        <>
          <button
            type="button"
            className="btn btn-secondary zq-btn-ai"
            onClick={handleAiScanAndHeal}
            disabled={busy}
            title="Diagnoses the failing pods and sends or proposes their fixes, as this cluster's rules allow"
          >
            {aiScanLoading ? <RefreshCw size={14} className="spin" aria-hidden="true" /> : <Bot size={14} aria-hidden="true" />}
            <span>{aiScanLoading ? 'Diagnosing…' : 'Diagnose and fix'}</span>
          </button>

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              if (!topIssue || !confirmPlannedFix(topRemediation.plan)) return;
              handleSelfHeal(topIssue.pod_name, topIssue.namespace || 'default', topRemediation.action);
            }}
            disabled={healingLoading || !topRemediation.automatic}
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
            {healingLoading ? <RefreshCw size={14} className="spin" aria-hidden="true" /> : <Zap size={14} aria-hidden="true" />}
            <span>
              {healingLoading
                ? 'Sending the fix…'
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
              className="btn btn-secondary zq-btn-danger"
              onClick={() => {
                if (window.confirm(`Disconnect and remove cluster '${cluster.name}' from your ZELQORA fleet?`)) {
                  onDeleteCluster(clusterId);
                  onClose();
                }
              }}
            >
              <Trash2 size={14} aria-hidden="true" />
              <span>Disconnect</span>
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

      <div className="zq-dialog-tabs" role="group" aria-label="About this cluster">
        {TABS.map(({ id, label: name, Icon }) => (
          <button
            key={id}
            type="button"
            aria-pressed={activeTab === id}
            onClick={() => {
              setActiveTab(id);
              if (id === 'security') fetchTokenInfo();
            }}
          >
            <Icon size={16} aria-hidden="true" />
            <span>{name}{tabCount[id] != null && ` (${tabCount[id]})`}</span>
          </button>
        ))}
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
          handleSelfHeal={handleSelfHeal}
          healing={healingLoading}
        />
      )}
      {activeTab === 'events' && <ClusterEventsTab events={events} failed={eventsFailed} />}
      {detailLoaded && activeTab === 'nodes' && <ClusterNodesTab nodes={cluster.nodes || []} />}
      {detailLoaded && activeTab === 'namespaces' && <ClusterNamespacesTab namespaces={cluster.namespaces || []} />}
      {activeTab === 'security' && (
        <ClusterSecurityTab
          cluster={cluster}
          tokenInfo={tokenInfo}
          rotatingToken={rotatingToken}
          handleRotateToken={handleRotateToken}
          freshToken={freshToken}
          rotateError={rotateError}
        />
      )}
    </Modal>
  );
}
