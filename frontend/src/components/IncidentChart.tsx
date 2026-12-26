import { useState } from 'react';
import { count } from '../utils/words';

export interface IncidentDay {
  /** "2026-12-25", in UTC. */
  date: string;
  /** Null before the first cluster was added: nothing was watched then. */
  detected: number | null;
  resolved: number | null;
}

const dayName = (date: string) =>
  new Date(`${date}T00:00:00Z`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });

/** The top of the scale: a round number that is easy to halve. */
export function scaleTop(most: number): number {
  if (most <= 2) return 2;
  const power = 10 ** Math.floor(Math.log10(most));
  return [1, 2, 4, 6, 8, 10].map((n) => n * power).find((n) => n >= most) as number;
}

/** How many incidents were detected each day. Pointing at a day says its figures; the table below has them all. */
export default function IncidentChart({ days }: { days: IncidentDay[] }) {
  const [at, setAt] = useState<number | null>(null);
  const watched = days.filter((d) => d.detected !== null);
  if (watched.length === 0) return null;
  const total = watched.reduce((sum, d) => sum + (d.detected || 0), 0);
  const busiest = watched.reduce((most, d) => ((d.detected || 0) > (most.detected || 0) ? d : most));
  const since = watched.length < days.length ? `Your first cluster was added on ${dayName(watched[0].date)}.` : '';
  const top = scaleTop(busiest.detected || 0);
  const shown = at === null ? null : days[at];

  return (
    <div className="zq-chart">
      <h3 className="zq-chart-title">Incidents detected per day</h3>
      {total === 0 ? (
        <p className="zq-section-note">No incident was detected in this time. {since}</p>
      ) : (
        <>
          <p className="zq-section-note">
            {shown === null
              ? `${total} in total, the most on ${dayName(busiest.date)}: ${busiest.detected}. ${since}`
              : shown.detected === null
                ? `${dayName(shown.date)}: no cluster was connected yet`
                : `${dayName(shown.date)}: ${shown.detected} detected, ${shown.resolved} ended`}
          </p>
          <div className="zq-chart-plot" aria-hidden="true">
            <div className="zq-chart-scale"><span>{top}</span><span>{top / 2}</span><span>0</span></div>
            <svg viewBox={`0 0 ${days.length} 100`} preserveAspectRatio="none" onPointerLeave={() => setAt(null)}>
              {[0, 50, 100].map((y) => <line key={y} x1="0" x2={days.length} y1={y} y2={y} />)}
              {days.map((d, i) => (
                <g key={d.date} className={i === at ? 'zq-chart-at' : undefined}>
                  <rect className="zq-chart-column" x={i + 0.18} width="0.64" y={100 - ((d.detected || 0) / top) * 100} height={((d.detected || 0) / top) * 100} />
                  <rect className="zq-chart-hit" x={i} width="1" y="0" height="100" onPointerEnter={() => setAt(i)} onPointerDown={() => setAt(i)} />
                </g>
              ))}
            </svg>
            <div className="zq-chart-days">
              {[0, Math.floor((days.length - 1) / 2), days.length - 1].map((i) => <span key={i}>{dayName(days[i].date)}</span>)}
            </div>
          </div>
          <details className="zq-method">
            <summary>The same as a table</summary>
            <table className="data-table zq-chart-table">
              <thead><tr><th scope="col">Day (UTC)</th><th scope="col">Detected</th><th scope="col">Ended</th></tr></thead>
              <tbody>
                {[...watched].reverse().map((d) => <tr key={d.date}><td>{dayName(d.date)}</td><td>{d.detected}</td><td>{d.resolved}</td></tr>)}
              </tbody>
            </table>
            <p>{count(watched.length, 'day', 'days')} with a connected cluster.</p>
          </details>
        </>
      )}
    </div>
  );
}
