import React from 'react';
import { useFleetList } from '../hooks/useFleetList';
import { FleetListNotice } from './FleetListParts';
import { isMeasured } from '../utils/usage';
import Bar from './Bar';
import { ListShape } from './Placeholder';

export interface HealthMatrixProps {
  clusterCount: number;
  /** No cluster has reported yet, so whether CPU use is measured isn't known. */
  waiting?: boolean;
}

/** The namespaces that use the most CPU. Without a measurement there is no panel, only how to get one. */
export default function HealthMatrix({ clusterCount, waiting = false }: HealthMatrixProps) {
  // Highest first. Only what metrics-server measured: a namespace it didn't measure has no figure to rank.
  const list = useFleetList('namespaces', { clusterCount, pageSize: 4, sort: 'cpu' });
  const measured = (list.items || []).filter((ns) => isMeasured(ns.cpu_usage_cores));

  if (list.items && !list.error && measured.length === 0) {
    if (waiting) return <p className="zq-section-note">CPU use appears here once a cluster has reported it.</p>;
    return <p className="zq-section-note">CPU use isn’t measured yet. It comes from metrics-server: install it in a cluster to see it here.</p>;
  }
  return (
    <section className="zq-page-card" aria-labelledby="cpu-title">
      <h2 id="cpu-title" className="zq-page-title">Namespaces using the most CPU</h2>
      <FleetListNotice list={list} name="CPU usage" shape={<ListShape rows={4} />} />
      <ul className="zq-usage-list">
        {measured.map((ns) => {
          const used = Number(ns.cpu_usage_cores);
          const requested = Number(ns.cpu_request_cores) || 0;
          return (
            <li key={`${ns.cluster_id}/${ns.namespace}`}>
              <div className="zq-name-value zq-usage-row">
                <span><strong>{ns.namespace}</strong> <span className="zq-text-muted">on {ns.cluster_name}</span></span>
                <span className="zq-text-secondary">{requested > 0 ? `${used} of ${requested} requested cores` : `${used} cores, none requested`}</span>
              </div>
              <Bar value={used} max={requested} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}
