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
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import Modal from './Modal';
import StateBadge from './StateBadge';
import { useNow } from '../hooks/useNow';
import { useView } from '../hooks/useView';
import { isRemediationInFlight, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { clusterRow } from '../utils/clusterRows';
import { messageOf } from '../utils/incidents';
import { reportedAgo, reportRhythm } from '../utils/clusterState';
import { canOperate, hasRole } from '../utils/roles';
import { ClusterDetailBanners } from './cluster-detail/ClusterDetailBanners';
import { ClusterIssuesTab } from './cluster-detail/ClusterIssuesTab';
import type { SendFix, WorkloadView } from './cluster-detail/ClusterIssuesTab';
import {
  ClusterNamespacesTab,
  ClusterNodesTab,
  NoReportYet,
  ClusterSecurityTab,
} from './cluster-detail/ClusterDetailTabs';
import ClusterHistoryTab from './cluster-detail/ClusterHistoryTab';
import Placeholder, { CardsShape, TableShape } from './Placeholder';
import type {
  AiScanResult, ClusterTokenInfo, HealingResult, OpenedCluster, RemediationAction, UserResponse,
} from '../types/api';
import '../styles/dialogs.css';

// 3 s apart: 5 minutes, longer than the agent needs to verify a fix and report back.
const TRACK_FIX_MAX_POLLS = 100;
/** For the shape of the nodes and namespaces while they load. */
const TAB_COLUMNS = ['a', 'b', 'c', 'd'].map((key) => ({ key }));

type ClusterTab = 'issues' | 'events' | 'nodes' | 'namespaces' | 'security';

const TABS: { id: ClusterTab; label: string; Icon: LucideIcon }[] = [
  { id: 'issues', label: 'Pods', Icon: Box },
  { id: 'events', label: 'History', Icon: Clock },
  { id: 'nodes', label: 'Nodes', Icon: Server },
  { id: 'namespaces', label: 'Namespaces', Icon: Layers },
  { id: 'security', label: 'Agent and token', Icon: Key },
];

/** The tab an address may name. */
const FIRST_TAB: { show: string } = { show: 'issues' };
const ALLOWED = { show: TABS.map((tab) => tab.id) };

/** When what is shown was reported. */
function reportAge(cluster: OpenedCluster, now: number): string {
  if (cluster.is_mock) return 'Demo data';
  const ago = reportedAgo(cluster, now);
  return ago ? `Last report ${ago}` : 'No report yet';
}

export interface ClusterDetailModalProps {
  cluster: OpenedCluster | null | undefined;
  user?: UserResponse | null;
  /** Whether `cluster` has its pods, nodes and namespaces yet. */
  detailLoaded?: boolean;
  /** Why they couldn't load. */
  detailError?: string;
  onReloadDetail?: () => void;
  onClose: () => void;
  onDeleteCluster?: (clusterId: string) => void;
  onNavigateApprovals?: () => void;
}

/** Operators send fixes and remove the cluster, admins also replace its token; viewers only look. */
export default function ClusterDetailModal({
  cluster, user = null, detailLoaded = true, detailError = '', onReloadDetail, onClose, onDeleteCluster, onNavigateApprovals,
}: ClusterDetailModalProps) {
  const [{ show }, change] = useView(FIRST_TAB, { allowed: ALLOWED, resets: null });
  const activeTab = show as ClusterTab;
  const [workloadView, setWorkloadView] = useState<WorkloadView>('failing');
  const [workloadSearch, setWorkloadSearch] = useState('');
  const [healingResult, setHealingResult] = useState<HealingResult | null>(null);
  const [healingLoading, setHealingLoading] = useState(false);
  const [aiScanLoading, setAiScanLoading] = useState(false);
  const [aiScanResult, setAiScanResult] = useState<AiScanResult | null>(null);
  const [remediationHistory, setRemediationHistory] = useState<RemediationAction[]>([]);
  const [tokenInfo, setTokenInfo] = useState<ClusterTokenInfo | null>(null);
  const [rotatingToken, setRotatingToken] = useState(false);
  const [freshToken, setFreshToken] = useState<string | null>(null);
  // Why the last rotation failed (only admins may rotate), shown instead of nothing happening.
  const [rotateError, setRotateError] = useState<string | null>(null);
  const now = useNow();
  const clusterId = cluster?.cluster_id || cluster?.id || '';
  const canManage = canOperate(user, clusterId);
  const isAdmin = hasRole(user, 'admin');

  const [trackedActionId, setTrackedActionId] = useState<string | null>(null);

  const fetchRemediationStatus = useCallback(async (isCancelled: () => boolean = () => false) => {
    if (!clusterId) return;
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/remediation-status`);
      if (res.ok) {
        const data = await res.json();
        if (!isCancelled() && data && Array.isArray(data.actions)) {
          setRemediationHistory(data.actions);
        }
      }
    } catch {
      // Ignore network errors
    }
  }, [clusterId]);

  const fetchTokenInfo = useCallback(async (isCancelled: () => boolean = () => false) => {
    if (!clusterId || !isAdmin) return; // the server tells only admins
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/token`);
      if (res.ok) {
        const data: ClusterTokenInfo = await res.json();
        if (!isCancelled()) {
          setTokenInfo(data);
          if (data.agent_token) {
            setFreshToken(data.agent_token);
          }
        }
      }
    } catch (e) {
      console.warn('Failed to fetch token info', e);
    }
  }, [clusterId, isAdmin]);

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
    const onUpdate = (event: Event) => {
      if ((event as CustomEvent<{ cluster_id?: string } | null>).detail?.cluster_id === clusterId) fetchRemediationStatus();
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
          message: data?.detail || data?.message || `The diagnosis didn’t run: the server answered ${res.status}.`,
        });
        return;
      }
      setAiScanResult(data);
      fetchRemediationStatus();
    } catch (e) {
      setAiScanResult({
        status: 'FAILED',
        message: messageOf(e) || 'The diagnosis didn’t run: the server can’t be reached.',
      });
    } finally {
      setAiScanLoading(false);
    }
  };

  const openTab = (id: ClusterTab) => {
    change({ show: id });
    if (id === 'security') fetchTokenInfo();
  };

  const handleRotateToken = async () => {
    if (!window.confirm(`Replace the agent token of '${cluster.name}'? Its agent stops reporting until it has the new one.`)) {
      return;
    }
    if (activeTab !== 'security') change({ show: 'security' }); // the new token shows there
    setRotatingToken(true);
    setRotateError(null);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/token/rotate`, { method: 'POST' });
      if (res.ok) {
        const data: ClusterTokenInfo = await res.json();
        setTokenInfo(data);
        setFreshToken(data.agent_token ?? null);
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

  const handleSelfHeal: SendFix = async (podName, namespace, action) => {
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
        raw_stderr: messageOf(e) || 'Network request failed',
        blast_radius: 'Nothing was sent to the cluster.',
        message: 'The connection dropped before the fix could be sent. Nothing changed in the cluster.',
      });
    } finally {
      setHealingLoading(false);
    }
  };

  const removeIt = () => {
    const agent = cluster.is_mock || cluster.connection_mode === 'direct' ? '' : ' Nothing changes inside the cluster: its agent keeps running until you uninstall it.';
    if (!window.confirm(`Remove '${cluster.name}' from ZELQORA?\n\nIts incidents, fixes, rules for fixes and history are deleted for good.${agent}`)) return;
    onDeleteCluster?.(clusterId);
    onClose();
  };

  const { health, label } = clusterRow(cluster);
  const rhythm = reportRhythm(cluster);
  const silent = label === 'No report yet';
  const stale = label === 'Offline';
  const reportTab = ['issues', 'nodes', 'namespaces'].includes(activeTab); // shows what the agent reported
  const busy = aiScanLoading || healingLoading;
  const tabCount: Partial<Record<ClusterTab, number | null>> = silent ? {} : { nodes: cluster.total_nodes, namespaces: detailLoaded ? (cluster.namespaces || []).length : null };

  return (
    <Modal
      onClose={onClose}
      maxWidth="960px"
      overlayClassName="modal-overlay zq-overlay-top"
      ariaLabelledBy="cluster-detail-modal-title"
      headerContent={(
        <div>
          <h2 id="cluster-detail-modal-title">{cluster.name}</h2>
          <div className="zq-dialog-facts">
            <StateBadge health={health}>{label}</StateBadge>
            <span>{reportAge(cluster, now)}</span>
            {rhythm && <span>Usually reports {rhythm}</span>}
            <span>{cluster.provider}</span>
            <code>{clusterId}</code>
          </div>
        </div>
      )}
      headerActions={canManage && (
        <>
          {/* Without a report there is nothing to diagnose. */}
          {!silent && <button
            type="button"
            className="btn btn-secondary zq-btn-ai"
            onClick={handleAiScanAndHeal}
            disabled={busy}
            aria-describedby="diagnose-does"
          >
            {aiScanLoading ? <RefreshCw size={14} className="spin" aria-hidden="true" /> : <Bot size={14} aria-hidden="true" />}
            <span>{aiScanLoading ? 'Diagnosing…' : 'Diagnose and fix'}</span>
          </button>}

          {onDeleteCluster && (
            <button
              type="button"
              className="btn btn-secondary zq-btn-danger"
              onClick={removeIt}
            >
              <Trash2 size={14} aria-hidden="true" />
              <span>Remove cluster</span>
            </button>
          )}
        </>
      )}
    >
      {canManage && !silent && (
        <p id="diagnose-does" className="zq-inc-text zq-dialog-explains">
          “Diagnose and fix” looks at every failing pod again and sends the safe fixes. If this cluster’s rules ask for an approval, a fix waits for one first.
        </p>
      )}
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
            onClick={() => openTab(id)}
          >
            <Icon size={16} aria-hidden="true" />
            <span>{name}{tabCount[id] != null && ` (${tabCount[id]})`}</span>
          </button>
        ))}
      </div>

      {silent && reportTab && (
        <NoReportYet
          cluster={cluster}
          onShowInstall={() => openTab('security')}
          onReplaceToken={isAdmin ? handleRotateToken : null}
          replacing={rotatingToken}
        />
      )}
      {!silent && !detailLoaded && !detailError && reportTab && (
        <Placeholder text={`Loading this cluster's ${activeTab === 'issues' ? 'pods' : activeTab}…`}>
          {activeTab === 'issues' ? <CardsShape cards={Math.min(3, Math.max(1, cluster.problematic_pods_count || 0))} />
            : <TableShape className="data-table zq-stack-table" columns={TAB_COLUMNS} rows={3} />}
        </Placeholder>
      )}
      {!silent && detailLoaded && activeTab === 'issues' && (
        <ClusterIssuesTab
          cluster={cluster}
          workloadView={workloadView}
          setWorkloadView={setWorkloadView}
          workloadSearch={workloadSearch}
          setWorkloadSearch={setWorkloadSearch}
          handleSelfHeal={canManage ? handleSelfHeal : null}
          healing={healingLoading}
          stale={stale}
        />
      )}
      {activeTab === 'events' && <ClusterHistoryTab cluster={cluster} />}
      {!silent && detailLoaded && activeTab === 'nodes' && <ClusterNodesTab nodes={cluster.nodes || []} stale={stale} />}
      {!silent && detailLoaded && activeTab === 'namespaces' && <ClusterNamespacesTab namespaces={cluster.namespaces || []} />}
      {activeTab === 'security' && (
        <ClusterSecurityTab
          cluster={cluster}
          tokenInfo={tokenInfo}
          rotatingToken={rotatingToken}
          handleRotateToken={isAdmin ? handleRotateToken : null}
          freshToken={freshToken}
          rotateError={rotateError}
        />
      )}
    </Modal>
  );
}
