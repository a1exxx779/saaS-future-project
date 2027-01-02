import type { ReactNode } from 'react';
import type { ClusterContents, MapCluster } from '../utils/fleetMap';

export interface ClusterListProps {
  clusters: MapCluster[];
  /** "5 min ago", "Never", "Demo data" */
  lastReport: (id: string) => string;
  onOpen: (id: string) => void;
}

/** Text for the cell when a value wasn't reported. */
const orNot = (value: string | null | undefined) => value || 'Not reported';

/** The map as a table: every cluster with its state. */
export function ClusterList({ clusters, lastReport, onOpen }: ClusterListProps) {
  return (
    <table className="data-table zq-stack-table">
      <thead>
        <tr><th>Cluster</th><th>State</th><th>Nodes ready</th><th>Pods</th><th>Failing</th><th>Last report</th><th><span className="zq-visually-hidden">Open</span></th></tr>
      </thead>
      <tbody>
        {clusters.map((c) => (
          <tr key={c.id}>
            <td className="zq-cell-name zq-cell-long">{c.name}</td>
            <td data-label="State"><span className={`badge badge-${c.health}`}><span className={`pulse-dot ${c.health}`} aria-hidden="true" />{c.label}</span></td>
            <td data-label="Nodes ready">{c.label === 'No report yet' ? 'Not known' : `${c.ready} of ${c.nodes}`}</td>
            <td data-label="Pods">{c.label === 'No report yet' ? 'Not known' : c.pods}</td>
            <td data-label="Failing">{c.label === 'No report yet' || c.label === 'Offline' ? 'Not known' : c.failing}</td>
            <td data-label="Last report">{lastReport(c.id)}</td>
            <td><button type="button" className="btn btn-secondary" data-row aria-label={`Open ${c.name}`} onClick={() => onOpen(c.id)}>Open</button></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Part({ title, columns, none, children }: { title: string; columns: string[]; none: string; children: ReactNode[] }) {
  return (
    <section className="zq-map-part">
      <h3>{title} ({children.length})</h3>
      {children.length === 0 ? <p className="zq-section-note">{none}</p> : (
        <table className="data-table zq-stack-table">
          <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{children}</tbody>
        </table>
      )}
    </section>
  );
}

/** An opened cluster as tables: the same nodes, namespaces, workloads and failing pods as in 3D. */
export function ContentsList({ contents }: { contents: ClusterContents }) {
  const workloads = contents.namespaces.flatMap((n) => n.workloads.filter((w) => w.name).map((w) => ({ ...w, namespace: n.name })));
  return (
    <>
      <Part title="Failing pods" columns={['Pod', 'State', 'Namespace', 'Node', 'Restarts']} none="No pod was failing in the last report.">
        {contents.failing.map((p, i) => (
          <tr key={`${p.namespace}/${p.name}/${i}`}>
            <td className="zq-cell-name zq-cell-long">{p.name}</td>
            <td data-label="State"><span className="badge badge-critical"><span className="pulse-dot critical" aria-hidden="true" />{p.status}</span></td>
            <td data-label="Namespace">{p.namespace}</td>
            <td data-label="Node">{p.node || 'Not known'}</td>
            <td data-label="Restarts">{p.restarts}</td>
          </tr>
        ))}
      </Part>
      {contents.others.length > 0 && (
        <Part title="Jobs, volumes, Services, routes and certificates with a problem" columns={['Name', 'Kind', 'State', 'Namespace']} none="">
          {contents.others.map((o) => (
            <tr key={`${o.namespace}/${o.kind}/${o.name}`}>
              <td className="zq-cell-name zq-cell-long">{o.name}</td>
              <td data-label="Kind">{o.kind}</td>
              <td data-label="State"><span className="badge badge-warning"><span className="pulse-dot warning" aria-hidden="true" />{o.status}</span></td>
              <td data-label="Namespace">{o.namespace}</td>
            </tr>
          ))}
        </Part>
      )}
      <Part title="Nodes" columns={['Node', 'State', 'Role', 'CPU', 'Memory']} none="No nodes were reported.">
        {contents.nodes.map((n) => (
          <tr key={n.name}>
            <td className="zq-cell-name zq-cell-long">{n.name}</td>
            <td data-label="State"><span className={`badge badge-${n.ready ? 'healthy' : 'critical'}`}><span className={`pulse-dot ${n.ready ? 'healthy' : 'critical'}`} aria-hidden="true" />{n.ready ? 'Ready' : 'Not ready'}</span></td>
            <td data-label="Role">{orNot(n.role)}</td>
            <td data-label="CPU">{orNot(n.cpu)}</td>
            <td data-label="Memory">{orNot(n.memory)}</td>
          </tr>
        ))}
      </Part>
      <Part title="Namespaces" columns={['Namespace', 'Pods', 'Failing pods']} none="No namespaces were reported.">
        {contents.namespaces.map((n) => (
          <tr key={n.name}>
            <td className="zq-cell-name zq-cell-long">{n.name}</td>
            <td data-label="Pods">{n.pods}</td>
            <td data-label="Failing pods">{n.failing}</td>
          </tr>
        ))}
      </Part>
      <Part title="Deployments" columns={['Deployment', 'Namespace', 'Copies ready', 'Failing pods']} none="No deployments were reported.">
        {workloads.map((w) => (
          <tr key={`${w.namespace}/${w.name}`}>
            <td className="zq-cell-name zq-cell-long">{w.name}</td>
            <td data-label="Namespace">{w.namespace}</td>
            <td data-label="Copies ready">{w.ready === null || w.wanted === null ? 'Not reported' : `${w.ready} of ${w.wanted}`}</td>
            <td data-label="Failing pods">{w.failing.length}</td>
          </tr>
        ))}
      </Part>
    </>
  );
}
