import type { ReactNode } from 'react';
import type { ThingInfo } from '../fleet3d/layout';
import type { ClusterContents, MapCluster, MapPod } from '../utils/fleetMap';

const SHOWN = 4;

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return <dl>{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}

function Pods({ pods, withNode = false }: { pods: MapPod[]; withNode?: boolean }) {
  return (
    <>
      {pods.slice(0, SHOWN).map((p, i) => (
        <p key={`${p.name}/${i}`}><b>{p.name}</b>: {p.status}, {p.restarts} {p.restarts === 1 ? 'restart' : 'restarts'}{withNode && (p.node ? `, on ${p.node}` : ', node not known')}</p>
      ))}
      {pods.length > SHOWN && <p>And {pods.length - SHOWN} more. The list has all of them.</p>}
    </>
  );
}

export interface FleetMapCardProps {
  thing: ThingInfo;
  /** What the open cluster holds, to say what fails on a node. */
  contents: ClusterContents | null;
  lastReport: (id: string) => string;
  /** Under a cluster's facts. */
  children?: ReactNode;
}

/** What the pointer is on, or the open cluster. */
export default function FleetMapCard({ thing, contents, lastReport, children }: FleetMapCardProps) {
  if (thing.kind === 'node') {
    const { node } = thing;
    const failing = (contents?.failing || []).filter((p) => p.node === node.name);
    return (
      <>
        <h3>{node.name}</h3>
        <Facts rows={[['Node', node.role || 'Not reported'], ['State', node.ready ? 'Ready' : 'Not ready'], ['CPU', node.cpu || 'Not reported'], ['Memory', node.memory || 'Not reported'], ['Failing pods on it', failing.length]]} />
        <Pods pods={failing} />
      </>
    );
  }
  if (thing.kind === 'namespace') {
    const { namespace } = thing;
    return (
      <>
        <h3>{namespace.name}</h3>
        <Facts rows={[['Namespace', `${namespace.workloads.filter((w) => w.name).length} deployments`], ['Pods', namespace.pods], ['Failing pods', namespace.failing]]} />
      </>
    );
  }
  if (thing.kind === 'workload') {
    const { workload, namespace } = thing;
    return (
      <>
        <h3>{workload.name || 'Other pods'}</h3>
        <Facts
          rows={[
            ['Namespace', namespace],
            workload.ready !== null && workload.wanted !== null ? ['Copies ready', `${workload.ready} of ${workload.wanted}`] : ['Pods', workload.pods],
            ['Failing pods', workload.failing.length],
          ]}
        />
        <Pods pods={workload.failing} withNode />
        {!workload.name && <p>Pods that belong to none of the reported deployments.</p>}
      </>
    );
  }
  const { cluster } = thing as { cluster: MapCluster };
  const known = cluster.label !== 'No report yet';
  return (
    <>
      <h3>{cluster.name}</h3>
      <Facts
        rows={[
          ['State', <span key="state" className="zq-map-state"><span className={`pulse-dot ${cluster.health}`} aria-hidden="true" />{cluster.label}</span>],
          ['Nodes ready', known ? `${cluster.ready} of ${cluster.nodes}` : 'Not known'],
          ['Pods', known ? cluster.pods : 'Not known'],
          ['Failing', known && cluster.label !== 'Offline' ? cluster.failing : 'Not known'],
          ['Last report', lastReport(cluster.id)],
        ]}
      />
      {cluster.note !== cluster.label && !cluster.failing && <p>{cluster.note}.</p>}
      {cluster.label === 'Offline' && <p>It stopped reporting. What is shown is from its last report.</p>}
      {children}
    </>
  );
}
