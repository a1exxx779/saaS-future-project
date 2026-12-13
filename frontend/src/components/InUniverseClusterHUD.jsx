import React, { useState } from 'react';
import { apiFetch } from '../api/client';
import { X, Server, AlertTriangle, ShieldCheck, Zap, ExternalLink, RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import RestartImpactNote from './RestartImpactNote';
import FixPlanNote from './FixPlanNote';
import { classifyRemediationAction, confirmPlannedFix, firstFixableIssue } from '../utils/remediationClassifier';

export default function InUniverseClusterHUD({
  cluster,
  onClose,
  onOpenFullDetail
}) {
  const [isRemediating, setIsRemediating] = useState(false);
  // A fix was sent. Whether it worked shows in the next telemetry report, not here.
  const [remediated, setRemediated] = useState(null);
  const [hudNotice, setHudNotice] = useState(null);

  if (!cluster) return null;

  const isOffline = cluster.overall_status === 'Offline';
  const isHealthy = !isOffline && cluster.overall_status === 'Healthy' && (cluster.problematic_pods_count || 0) === 0;
  const fixableIssue = firstFixableIssue(cluster.issues);
  const shownIssue = fixableIssue || (cluster.issues && cluster.issues[0]) || null;
  const remediation = classifyRemediationAction(shownIssue);
  const isCritical = !isOffline && (cluster.overall_status === 'Critical' || (cluster.problematic_pods_count || 0) > 2);

  const handleSelfHeal = async () => {
    soundFx.playClick();
    if (!fixableIssue || !confirmPlannedFix(remediation.plan)) return;
    setIsRemediating(true);
    setHudNotice(null);
    const podParam = `pod_name=${encodeURIComponent(fixableIssue.pod_name)}&`;
    const nsParam = `namespace=${encodeURIComponent(fixableIssue.namespace || 'default')}`;
    try {
      const resp = await apiFetch(
        `/api/v1/clusters/${encodeURIComponent(cluster.cluster_id || cluster.id)}/self-heal?${podParam}${nsParam}&action=${encodeURIComponent(remediation.action)}`,
        { method: 'POST' }
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || ['BLOCKED_BY_POLICY', 'THROTTLED', 'FAILED', 'ERROR', 'SKIPPED'].includes(data?.status)) {
        setHudNotice({
          kind: 'error',
          text: data?.detail || data?.policy_reason || data?.message || `Remediation blocked (HTTP ${resp.status}).`,
        });
      } else if (data?.status === 'MANUAL_REQUIRED') {
        setHudNotice({ kind: 'warning', text: `${data.message} Command: ${data.suggested_fix}` });
      } else if (data?.status === 'PENDING_APPROVAL') {
        setHudNotice({
          kind: 'warning',
          text: data?.message || 'Remediation queued for human approval in the Approvals inbox.',
        });
      } else {
        soundFx.playHealSweep();
        setRemediated({
          tag: remediation.tag,
          pod: fixableIssue.pod_name,
          simulated: data?.verification_state === 'SIMULATED',
        });
      }
    } catch (err) {
      setHudNotice({
        kind: 'error',
        text: err?.message || 'Unable to reach backend API to execute remediation.',
      });
    } finally {
      setIsRemediating(false);
    }
  };

  const handleFullInspector = () => {
    soundFx.playClick();
    if (onOpenFullDetail) {
      onOpenFullDetail(cluster);
    }
  };

  return (
    <div style={{
      position: 'absolute',
      top: 0,
      right: 0,
      bottom: 0,
      width: '440px',
      maxWidth: '90vw',
      height: '100%',
      background: 'rgba(var(--rgb-ink-850), 0.92)',
      backdropFilter: 'blur(20px)',
      borderLeft: '1px solid rgba(var(--rgb-violet-500), 0.4)',
      boxShadow: '-10px 0 40px rgba(var(--rgb-black), 0.8), 0 0 30px rgba(var(--rgb-violet-500), 0.2)',
      zIndex: 200,
      display: 'flex',
      flexDirection: 'column',
      color: 'var(--color-white)',
      animation: 'slideInRight 0.25s cubic-bezier(0.16, 1, 0.3, 1)',
      overflowY: 'auto'
    }}>
      {/* Header */}
      <div style={{
        padding: '18px 22px',
        borderBottom: '1px solid var(--border-color)',
        background: 'rgba(var(--rgb-slate-900), 0.7)',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div style={{
            width: '32px',
            height: '32px',
            borderRadius: '8px',
            background: 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}>
            <Server size={18} color="var(--color-white)" />
          </div>
          <div>
            <h3 style={{ fontSize: '1.1rem', fontWeight: 800, margin: 0, color: 'var(--color-white)' }}>
              {cluster.name}
            </h3>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              {cluster.provider} • Fullscreen HUD
            </span>
          </div>
        </div>

        <button
          onClick={() => { soundFx.playClick(); onClose(); }}
          style={{
            background: 'rgba(var(--rgb-white), 0.08)',
            border: 'none',
            borderRadius: '6px',
            padding: '6px',
            cursor: 'pointer',
            color: 'var(--color-white)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}
          title="Close HUD"
        >
          <X size={18} />
        </button>
      </div>

      {/* Body Content */}
      <div style={{ padding: '20px', display: 'flex', flexDirection: 'column', gap: '18px', flex: 1 }}>
        {/* Status Banner */}
        <div style={{
          background: isOffline ? 'rgba(var(--rgb-slate-500), 0.15)' : (isHealthy ? 'rgba(var(--rgb-emerald-500), 0.12)' : 'rgba(var(--rgb-red-500), 0.15)'),
          border: `1px solid ${isOffline ? 'rgba(var(--rgb-slate-500), 0.4)' : (isHealthy ? 'rgba(var(--rgb-emerald-500), 0.4)' : 'rgba(var(--rgb-red-500), 0.4)')}`,
          borderRadius: '12px',
          padding: '14px 16px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            {isOffline ? (
              <Server size={22} color="var(--color-slate-400)" />
            ) : isHealthy ? (
              <ShieldCheck size={22} color="var(--color-emerald-500)" />
            ) : (
              <AlertTriangle size={22} color="var(--color-red-500)" />
            )}
            <div>
              <div style={{ fontWeight: 700, fontSize: '0.9rem', color: isOffline ? 'var(--color-slate-400)' : (isHealthy ? 'var(--color-emerald-200)' : 'var(--color-red-200)') }}>
                {isOffline ? 'Cluster Offline / Dormant' : (isHealthy ? 'Operational & Healthy' : 'Degraded Cluster Health')}
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                {isOffline ? 'No agent heartbeat received (>90s). Sandbox or agent disconnected.' : (remediated ? 'Fix sent to the agent. The next report shows whether it worked.' : (isHealthy ? 'All pods passing readiness probes' : `${cluster.problematic_pods_count || 1} pod crash incident detected`))}
              </div>
            </div>
          </div>

          <span className={`badge ${isOffline ? 'badge-offline' : (isHealthy ? 'badge-healthy' : 'badge-critical')}`} style={{ fontSize: '0.72rem' }}>
            {cluster.overall_status}
          </span>
        </div>

        {/* 4 Telemetry Metric Gauges */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
          <div style={{ background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginBottom: '4px' }}>Nodes Ready</div>
            <div style={{ fontSize: '1.25rem', fontWeight: 800, color: isOffline ? 'var(--text-muted)' : 'var(--color-sky-400)' }}>
              {cluster.ready_nodes} / {cluster.total_nodes}
            </div>
            <div style={{ fontSize: '0.68rem', color: isOffline ? 'var(--text-muted)' : 'var(--color-emerald-500)' }}>{isOffline ? 'Offline' : '100% Control Plane Up'}</div>
          </div>

          <div style={{ background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginBottom: '4px' }}>Total Fleet Pods</div>
            <div style={{ fontSize: '1.25rem', fontWeight: 800, color: isOffline ? 'var(--text-muted)' : 'var(--color-emerald-200)' }}>
              {cluster.total_pods || 0}
            </div>
            <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)' }}>Active Microservices</div>
          </div>

          <div style={{ background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginBottom: '4px' }}>Pod Issues</div>
            <div style={{ fontSize: '1.25rem', fontWeight: 800, color: isOffline ? 'var(--text-muted)' : ((cluster.problematic_pods_count || 0) > 0 ? 'var(--color-red-500)' : 'var(--color-emerald-500)') }}>
              {isOffline ? '—' : (cluster.problematic_pods_count || 0)}
            </div>
            <div style={{ fontSize: '0.68rem', color: isOffline ? 'var(--text-muted)' : 'var(--color-red-300)' }}>
              {isOffline ? 'Cluster Dormant' : `${cluster.problematic_pods_count || 0} Requiring Action`}
            </div>
          </div>

          <div style={{ background: 'var(--color-ink-950)', border: '1px solid var(--border-color)', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginBottom: '4px' }}>Ready Nodes</div>
            <div style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--color-purple-400)' }}>
              {isOffline ? '—' : `${cluster.ready_nodes ?? 0} / ${cluster.total_nodes ?? 0}`}
            </div>
            <div style={{ fontSize: '0.68rem', color: 'var(--color-emerald-500)' }}>{isOffline ? 'Cluster Dormant' : 'From the last agent report'}</div>
          </div>
        </div>

        {/* Failing Pod Workload Diagnostics */}
        {(!remediated && cluster.problematic_pods_count > 0) && (
          <div style={{ background: 'rgba(var(--rgb-slate-900), 0.7)', border: '1px solid rgba(var(--rgb-red-500), 0.3)', borderRadius: '12px', padding: '14px' }}>
            <div style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--color-red-300)', marginBottom: '8px', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <AlertTriangle size={14} color="var(--color-red-500)" />
              <span>Root Cause Diagnosis:</span>
            </div>
            <div style={{ fontFamily: 'monospace', fontSize: '0.78rem', color: 'var(--color-slate-200)', background: 'var(--color-ink-950)', padding: '10px', borderRadius: '6px', lineHeight: '1.5' }}>
              {shownIssue ? (
                <>
                  <span style={{ color: 'var(--color-red-500)', fontWeight: 700 }}>{shownIssue.status}:</span> {shownIssue.pod_name}<br />
                  <span className="zq-text-muted">Namespace:</span> {shownIssue.namespace}<br />
                  {!shownIssue.fix_plan && (shownIssue.root_cause || shownIssue.last_reason || shownIssue.message) && (
                    <span style={{ color: 'var(--color-amber-400)' }}>{shownIssue.root_cause || shownIssue.last_reason || shownIssue.message}</span>
                  )}
                </>
              ) : (
                <span className="zq-text-muted">No pod-level detail in the last agent report.</span>
              )}
            </div>
          </div>
        )}

        {(!remediated && cluster.problematic_pods_count > 0) && (
          <>
            <FixPlanNote plan={shownIssue?.fix_plan} proposal={shownIssue?.runbook_proposal} />
            <RestartImpactNote impact={fixableIssue?.restart_impact} />
          </>
        )}

        {/* 1-Click Autonomous Self-Healing Action Button */}
        {(!remediated && (isCritical || cluster.problematic_pods_count > 0)) && (
          <button
            onClick={handleSelfHeal}
            disabled={isRemediating || !fixableIssue}
            title={fixableIssue ? `${fixableIssue.pod_name}: ${remediation.description}` : 'No failing pod has a safe automatic fix.'}
            style={{
              padding: '12px 16px',
              background: 'linear-gradient(135deg, var(--color-red-500), var(--color-violet-500))',
              border: 'none',
              borderRadius: '10px',
              color: 'var(--color-white)',
              fontWeight: 800,
              fontSize: '0.9rem',
              cursor: isRemediating || !fixableIssue ? 'not-allowed' : 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              boxShadow: '0 0 25px rgba(var(--rgb-red-500), 0.5)',
              transition: 'all 0.2s ease'
            }}
          >
            {isRemediating ? (
              <>
                <RefreshCw size={16} className="spin" />
                <span>Sending fix...</span>
              </>
            ) : (
              <>
                <Zap size={16} color="var(--color-white)" />
                <span>{remediation.label}</span>
              </>
            )}
          </button>
        )}

        {hudNotice && (
          <div
            style={{
              background: hudNotice.kind === 'warning' ? 'rgba(var(--rgb-amber-500), 0.15)' : 'rgba(var(--rgb-red-500), 0.15)',
              border: `1px solid ${hudNotice.kind === 'warning' ? 'var(--color-amber-500)' : 'var(--color-red-500)'}`,
              borderRadius: '10px',
              padding: '12px',
              color: hudNotice.kind === 'warning' ? 'var(--color-amber-200)' : 'var(--color-red-300)',
              fontSize: '0.82rem',
              fontWeight: 600,
            }}
          >
            {hudNotice.text}
          </div>
        )}

        {remediated && (
          <div style={{ background: 'rgba(var(--rgb-emerald-500), 0.15)', border: '1px solid var(--color-emerald-500)', borderRadius: '10px', padding: '12px', textAlign: 'center', color: 'var(--color-emerald-200)', fontSize: '0.85rem', fontWeight: 700 }}>
            {remediated.simulated
              ? `Demo cluster: ${remediated.tag} simulated for ${remediated.pod}.`
              : `${remediated.tag} sent for ${remediated.pod}. Open the full inspector to see whether it worked.`}
          </div>
        )}
      </div>

      {/* Footer: Full Inspector Drilldown */}
      <div style={{
        padding: '14px 20px',
        borderTop: '1px solid var(--border-color)',
        background: 'rgba(var(--rgb-slate-900), 0.9)',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center'
      }}>
        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          Press <kbd style={{ background: 'rgba(var(--rgb-white), 0.1)', padding: '2px 6px', borderRadius: '4px' }}>Esc</kbd> to close
        </span>
        <button
          onClick={handleFullInspector}
          style={{
            background: 'transparent',
            border: '1px solid var(--border-color)',
            borderRadius: '6px',
            color: 'var(--color-sky-400)',
            padding: '6px 12px',
            fontSize: '0.78rem',
            fontWeight: 700,
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            gap: '6px'
          }}
        >
          <span>Open Full System Inspector</span>
          <ExternalLink size={13} />
        </button>
      </div>
    </div>
  );
}
