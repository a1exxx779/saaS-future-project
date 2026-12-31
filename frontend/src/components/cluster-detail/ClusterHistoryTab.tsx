import { useMemo, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useClusterHistory } from '../../hooks/useClusterHistory';
import type { OpenedCluster } from '../../types/api';
import { betweenInWords, dayAndTime, listMoments, measuredPoints, share, shortLists, silences, timeInWords } from '../../utils/clusterHistory';
import type { MeasuredPoint, Moment } from '../../utils/clusterHistory';
import { neverReported } from '../../utils/clusterState';
import { count } from '../../utils/words';
import { ClusterEventsTab } from './ClusterDetailTabs';
import Placeholder, { BoxShape } from '../Placeholder';
import HistoryChart, { MomentSign, dayBefore } from './HistoryChart';
import '../../styles/history.css';

const KINDS: Record<Moment['kind'], string> = { incident: 'Incident', change: 'Change', fix: 'Fix' };
/** How many rows show before somebody asks for the rest. */
const FIRST_ROWS = 6;

/** "the incidents, the fixes and the workload changes" */
const listed = (names: string[]) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`);

/** Why this cluster has no CPU and memory history at all. */
function whyNoPoints(cluster: OpenedCluster): string {
  if (cluster.is_mock) return 'Demo cluster: nothing is measured';
  if (neverReported(cluster)) return 'Nothing reported yet';
  if (cluster.connection_mode === 'direct') return 'Kept only for clusters with an agent';
  return 'No report in these 24 hours';
}

function MomentsTable({ moments, now }: { moments: Moment[]; now: number }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <table className="data-table zq-stack-table zq-dialog-table zq-hist-table" aria-label="What happened in the last 24 hours">
        <thead><tr><th>When</th><th>What</th><th>Where</th><th>Details</th></tr></thead>
        <tbody>
          {(all ? moments : moments.slice(0, FIRST_ROWS)).map((m) => (
            <tr key={m.key}>
              <td data-label="When"><time dateTime={new Date(m.from).toISOString()}>{dayAndTime(m.from, now)}</time></td>
              <td data-label="What">
                <span className="zq-hist-what">
                  <MomentSign moment={m} />
                  <span>
                    <span className="zq-hist-kind">{KINDS[m.kind]}{m.kind === 'incident' && (m.tone === 'warn' ? ', warning' : ', critical')}</span>
                    {m.incidentId ? <Link to={`/incidents?incident=${encodeURIComponent(m.incidentId)}`}>{m.title}</Link> : <strong>{m.title}</strong>}
                    {m.term && <>{' '}<span className="zq-attn-term">{m.term}</span></>}
                  </span>
                </span>
              </td>
              <td data-label="Where">{m.where}</td>
              <td data-label="Details"><div>{m.details.map((line, i) => <div key={i}>{line}</div>)}</div></td>
            </tr>
          ))}
        </tbody>
      </table>
      {moments.length > FIRST_ROWS && (
        <button type="button" className="btn btn-secondary zq-hist-more" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? `Show the latest ${FIRST_ROWS}` : `Show all ${moments.length}`}
        </button>
      )}
    </>
  );
}

function FiguresTable({ points, now }: { points: MeasuredPoint[]; now: number }) {
  return (
    <details className="zq-method">
      <summary>CPU and memory as a table</summary>
      <table className="data-table zq-hist-figures">
        <thead><tr><th scope="col">15 min until</th><th scope="col">CPU</th><th scope="col">Memory</th><th scope="col">Problems</th></tr></thead>
        <tbody>
          {[...points].reverse().map((p) => (
            <tr key={p.time}>
              <td>{dayAndTime(p.time, now)}</td><td>{share(p.cpu)}</td><td>{share(p.memory)}</td><td>{p.problems ?? 'Not known'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

/** What this cluster went through: its last 24 hours on one time line, and every step recorded before. */
export default function ClusterHistoryTab({ cluster }: { cluster: OpenedCluster }) {
  const { data, at, failed, loading, reload } = useClusterHistory(cluster.cluster_id || cluster.id || '');
  const view = useMemo(() => {
    if (at === null) return null;
    const points = measuredPoints(data.points);
    // A report the server took a moment ago isn't in the future, whatever this device's clock says.
    const span = dayBefore(Math.max(at, points[points.length - 1]?.time ?? 0));
    return { points: points.filter((p) => p.time >= span.start), span, moments: listMoments(data, span), short: shortLists(data, span) };
  }, [data, at]);

  if (at !== null && Object.values(data).every((list) => list === null)) {
    return (
      <>
        <ClusterEventsTab failed />
        <button type="button" className="btn btn-secondary" onClick={reload} disabled={loading}>{loading ? 'Loading…' : 'Try again'}</button>
      </>
    );
  }
  if (!view) return <Placeholder text="Loading this cluster's history…"><BoxShape tall /></Placeholder>;

  const { points, span, moments, short } = view;
  // An empty chart with "0 incidents" would look like a quiet day.
  if (neverReported(cluster) && failed.length === 0 && points.length === 0 && moments.length === 0) {
    return <p className="zq-empty-cell">Nothing is known about this cluster until its first report. Its CPU, memory, incidents, changes and fixes appear here then.</p>;
  }
  const silentDay = data.points !== null && points.length === 0 && !cluster.is_mock && cluster.connection_mode !== 'direct';
  const when = (time: number) => timeInWords(time, span.end);
  const known = { incident: data.incidents !== null, change: data.changes !== null, fix: data.fixes !== null };
  const lists: [Moment['kind'], string, string][] = [['incident', 'incident', 'incidents'], ['change', 'workload change', 'workload changes'], ['fix', 'fix', 'fixes']];
  const counts = lists.filter(([kind]) => known[kind]).map(([kind, one, many]) => count(moments.filter((m) => m.kind === kind).length, one, many));
  const noPoints = data.points === null ? 'Couldn’t be loaded' : points.length === 0 ? whyNoPoints(cluster) : null;
  const measured = (of: 'cpu' | 'memory') => points.some((p) => p[of] !== null);
  const quiet = silences(points, span);
  const none = (kind: Moment['kind']) => (known[kind] ? 'None recorded' : 'Couldn’t be loaded');

  return (
    <div className="zq-stack-lg">
      <section aria-labelledby="cluster-last-day">
        <div className="zq-between zq-dialog-head">
          <h3 id="cluster-last-day">The last 24 hours</h3>
          <button type="button" className="btn btn-secondary" onClick={reload} disabled={loading}>
            <RefreshCw size={14} aria-hidden="true" />Refresh
          </button>
        </div>
        {failed.length > 0 && (
          <p className="zq-form-error" role="alert">Part of this cluster’s history couldn’t be loaded: {listed(failed)}. What is shown may be incomplete or out of date.</p>
        )}
        <HistoryChart
          span={span} points={points} moments={moments}
          noLine={{ cpu: noPoints || (measured('cpu') ? null : 'Not measured'), memory: noPoints || (measured('memory') ? null : 'Not measured') }}
          emptyRow={{ incident: none('incident'), change: none('change'), fix: none('fix') }}
          summary={`${counts.length ? `${listed(counts)}. ` : ''}Point at the chart, or touch it, to read a moment.`}
        />
        <ul className="zq-hist-notes">
          {silentDay && <li>This cluster’s agent sent no report in these 24 hours. What happened in the cluster isn’t known.</li>}
          {quiet.map(({ from, to }) => (
            <li key={`${from} ${to}`}>
              {from === null ? `The reports of these 24 hours start at ${when(to as number)}.` : to === null ? `No report since ${when(from)}.` : `No report ${betweenInWords(from, to, span.end)}.`}
              {' '}What happened {from === null ? 'before' : to === null ? 'since' : 'then'} isn’t known.
            </li>
          ))}
          {short.map(({ what, since }) => <li key={what}>Only the latest {what} are listed. They go back to {when(since)}; older ones are missing here.</li>)}
          {points.length > 0 && (
            <li>
              {measured('cpu') || measured('memory')
                ? 'CPU and memory: how much is used of what the pods ask for, averaged over 15 minutes. Above 100% it isn’t known how far.'
                : 'CPU and memory use isn’t measured. It comes from metrics-server: install it in the cluster to see it here.'}
            </li>
          )}
        </ul>

        {moments.length > 0
          ? <MomentsTable moments={moments} now={span.end} />
          : known.incident && known.change && known.fix && <p className="zq-empty-cell">No incident, workload change or fix was recorded in the last 24 hours.</p>}
        {points.length > 0 && <FiguresTable points={points} now={span.end} />}
      </section>

      <section aria-labelledby="cluster-steps">
        <div className="zq-dialog-head">
          <h3 id="cluster-steps">Every recorded step</h3>
          <p className="zq-section-note">Also from before the last 24 hours. The latest 50.</p>
        </div>
        {data.events ? <ClusterEventsTab events={data.events} /> : <p className="zq-empty-cell">Couldn’t be loaded.</p>}
      </section>
    </div>
  );
}
