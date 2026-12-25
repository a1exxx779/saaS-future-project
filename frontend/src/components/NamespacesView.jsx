import React, { useLayoutEffect, useRef, useState } from 'react';
import { Layers, ShieldCheck, Cpu, HardDrive } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { useViewport } from '../hooks/useViewport';
import { useFleetList } from '../hooks/useFleetList';
import { formatUsage, withoutRequestsNote } from '../utils/usage';
import { FleetListNotice, FleetListPager } from './FleetListParts';

/** What one namespace uses and requests. */
function NamespaceDetails({ namespace }) {
  return (
    <div className="zq-ns-details">
      <h4 style={{ fontSize: 'var(--text-lg)', color: 'var(--color-white)', marginBottom: '16px' }}>Namespace: {namespace.name}</h4>
      <div className="zq-tiles zq-tiles--wide">
        <div style={{ background: 'rgba(var(--rgb-white), 0.03)', padding: '16px', borderRadius: 'var(--radius-sm)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--accent-cyan)', marginBottom: '8px' }}>
            <Cpu size={18} />
            <span style={{ fontSize: 'var(--text-sm)', fontWeight: 600 }}>CPU Usage & Limit</span>
          </div>
          <div style={{ fontSize: 'var(--text-xl)', fontWeight: 700 }}>{namespace.cpuUsage}</div>
          <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>Requested: {namespace.cpuRequest}</div>
        </div>
        <div style={{ background: 'rgba(var(--rgb-white), 0.03)', padding: '16px', borderRadius: 'var(--radius-sm)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-amber-400)', marginBottom: '8px' }}>
            <HardDrive size={18} />
            <span style={{ fontSize: 'var(--text-sm)', fontWeight: 600 }}>RAM Usage & Limit</span>
          </div>
          <div style={{ fontSize: 'var(--text-xl)', fontWeight: 700 }}>{namespace.memUsage}</div>
          <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>Requested: {namespace.memRequest}</div>
        </div>
      </div>
    </div>
  );
}

/**
 * @param {{
 *   clusterCount: number,
 * }} props
 */
export default function NamespacesView({ clusterCount }) {
  const list = useFleetList('namespaces', { clusterCount, pageSize: 50 });
  const allNamespaces = (list.items || []).map(ns => ({
      // A name can be used in several clusters.
      key: `${ns.cluster_id}/${ns.namespace}`,
      name: ns.namespace,
      clusterName: ns.cluster_name,
      status: 'Active',
      podCount: ns.pod_count ?? 0,
      cpuRequest: `${ns.cpu_request_cores ?? 0} Cores${withoutRequestsNote(ns.pods_without_requests)}`,
      cpuUsage: formatUsage(ns.cpu_usage_cores, 'Cores'),
      memRequest: `${ns.memory_request_mb ?? 0} MiB${withoutRequestsNote(ns.pods_without_requests)}`,
      memUsage: formatUsage(ns.memory_usage_mb, 'MiB')
  }));

  const [chosen, setChosen] = useState(null);
  const current = allNamespaces.find(n => n.key === chosen) || allNamespaces[0];
  // A phone has no room beside the list, and below a long list a tap would seem to do nothing.
  const detailsInList = useViewport() === 'phone';
  const details = current && <NamespaceDetails namespace={current} />;

  // On a phone the details above the tapped namespace close, which would move it up the screen: Safari doesn't make up
  // for that by itself. Scrolls so that it stays under the finger.
  const tapped = useRef(null);
  useLayoutEffect(() => {
    if (!tapped.current) return;
    const { button, top } = tapped.current;
    tapped.current = null;
    const moved = button.getBoundingClientRect().top - top;
    if (moved) window.scrollBy(0, moved);
  }, [chosen]);

  return (
    <div className="zq-page-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '24px' }}>
        <div className="zq-row-md">
          <Layers size={26} color="var(--accent-purple)" />
          <div>
            <h3 style={{ fontSize: 'var(--text-xl)' }}>Multi-Tenant Namespace Isolation & Live Hierarchy</h3>
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Resource isolation, CPU/RAM quotas, and multi-tenant workload partitions</p>
          </div>
        </div>
      </div>

      <FleetListNotice list={list} name="namespaces" />
      {!list.items ? null : allNamespaces.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '50px 20px', color: 'var(--text-muted)' }}>
          <ShieldCheck size={36} color="var(--color-emerald-500)" style={{ margin: '0 auto 12px', display: 'block' }} />
          No active cluster namespaces detected. Connect a Kubernetes cluster or start the agent.
        </div>
      ) : (
        <div className="zq-ns-layout">
          {/* Namespace List */}
          <div className="zq-stack-sm">
            {allNamespaces.map((ns) => (
              <React.Fragment key={ns.key}>
                <button
                  type="button"
                  aria-pressed={current.key === ns.key}
                  onClick={(e) => {
                    soundFx.playClick();
                    tapped.current = { button: e.currentTarget, top: e.currentTarget.getBoundingClientRect().top };
                    setChosen(ns.key);
                  }}
                  style={{
                    padding: '14px 16px',
                    borderRadius: 'var(--radius-sm)',
                    background: current.key === ns.key ? 'rgba(var(--rgb-violet-500), 0.15)' : 'rgba(var(--rgb-black), 0.2)',
                    border: `1px solid ${current.key === ns.key ? 'var(--accent-purple)' : 'var(--border-color)'}`,
                    color: current.key === ns.key ? 'var(--color-white)' : 'var(--text-secondary)',
                    textAlign: 'left',
                    cursor: 'pointer',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center'
                  }}
                >
                  <div className="zq-ns-name">
                    <div style={{ fontWeight: 700, fontSize: 'var(--text-base)' }}>{ns.name}</div>
                    <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>{ns.clusterName}</div>
                  </div>
                  <span className="badge badge-healthy zq-ns-pods">{ns.podCount} Pods</span>
                </button>
                {detailsInList && current.key === ns.key && details}
              </React.Fragment>
            ))}
            <FleetListPager list={list} name="namespaces" />
          </div>

          {!detailsInList && details}
        </div>
      )}
    </div>
  );
}
