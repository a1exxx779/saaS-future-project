import { useState } from 'react';
import type { PointerEvent } from 'react';
import { DAY_MS, dayAndTime, hourMarks, lineSegments, packBars, pointAt, share } from '../../utils/clusterHistory';
import type { MeasuredPoint, Moment, MomentKind, MomentTone, TimeWindow } from '../../utils/clusterHistory';
import { count } from '../../utils/words';

// The heights, in pixels. Widths are shares of the chart, so it fits any screen without stretching its text.
const LABEL = 18;
const LINE = 56;
const BAR = 10;
const BAR_STEP = 14;
const MARK = 18;
const GAP = 14;
const AXIS = 20;
const MOST_BARS = 5;
/** The narrowest an incident's bar gets, in percent: a short one has to stay visible. */
const LEAST_WIDTH = 1.2;

const SHAPES: Record<MomentTone, string> = {
  ok: 'M-5 0 A5 5 0 1 0 5 0 A5 5 0 1 0 -5 0 Z',
  warn: 'M0 -5.5 L6 5 L-6 5 Z',
  bad: 'M-5 -5 L5 5 M5 -5 L-5 5',
  none: 'M-4.5 0 A4.5 4.5 0 1 0 4.5 0 A4.5 4.5 0 1 0 -4.5 0 Z',
};
const CHANGE = 'M0 -5.5 L5.5 0 L0 5.5 L-5.5 0 Z';

const shapeClass = ({ kind, tone }: Pick<Moment, 'kind' | 'tone'>) => `zq-hist-mark is-${kind} is-${tone}`;

/** The sign of a moment, as the chart draws it. The table beside it uses the same one, so it needs no legend. */
export function MomentSign({ moment }: { moment: Pick<Moment, 'kind' | 'tone'> }) {
  return (
    <svg className="zq-hist-sign" viewBox="-8 -8 16 16" width="16" height="16" aria-hidden="true">
      {moment.kind === 'incident'
        ? <rect className={`zq-hist-bar is-${moment.tone}`} x="-7" y="-4" width="14" height="8" />
        : <path className={shapeClass(moment)} d={moment.kind === 'change' ? CHANGE : SHAPES[moment.tone]} />}
    </svg>
  );
}

export interface HistoryChartProps {
  span: TimeWindow;
  points: MeasuredPoint[];
  moments: Moment[];
  /** Why there is no line, per figure; null when there is one. */
  noLine: { cpu: string | null; memory: string | null };
  /** What an empty row says: "None", or that it couldn't be loaded. */
  emptyRow: Record<MomentKind, string>;
  /** Shown while nothing is pointed at. */
  summary: string;
}

/** CPU, memory, incidents, workload changes and fixes above each other on one time axis. The tables below it say the same. */
export default function HistoryChart({ span, points, moments, noLine, emptyRow, summary }: HistoryChartProps) {
  const [at, setAt] = useState<number | null>(null);
  const length = span.end - span.start;
  const x = (time: number) => Math.min(100, Math.max(0, ((time - span.start) / length) * 100));
  const of = (kind: MomentKind) => moments.filter((m) => m.kind === kind);
  const incidents = of('incident');
  const bars = packBars(incidents, span, (length * LEAST_WIDTH) / 100);
  const rows = Math.min(MOST_BARS, Math.max(1, ...[...bars.values()].map((row) => row + 1)));
  const hidden = incidents.filter((m) => (bars.get(m.key) || 0) >= MOST_BARS).length;

  const top = { cpu: 0, memory: LABEL + LINE + GAP, incident: 2 * (LABEL + LINE + GAP), change: 0, fix: 0, axis: 0 };
  top.change = top.incident + LABEL + rows * BAR_STEP + GAP;
  top.fix = top.change + LABEL + MARK + GAP;
  top.axis = top.fix + LABEL + MARK + 6;
  const height = top.axis + AXIS;

  const follow = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width > 0) setAt(span.start + Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)) * length);
  };

  const describe = (time: number): string => {
    const point = pointAt(points, time);
    const near = length / 100;
    const there = moments.filter((m) => (m.kind === 'incident' ? m.from - near <= time && (m.to ?? span.end) + near >= time : Math.abs(m.from - time) <= near));
    const figures = !point ? 'no report'
      : `CPU ${share(point.cpu).toLowerCase()}, memory ${share(point.memory).toLowerCase()}${point.problems === null ? '' : `, ${count(point.problems, 'problem', 'problems')}`}`;
    // Only what they are: where is in the table. A longer text would push the chart away from a finger.
    const names = (['incident', 'change', 'fix'] as const).flatMap((kind) => there.filter((m) => m.kind === kind)).slice(0, 3).map((m) => m.title).join('; ');
    return `${dayAndTime(time, span.end)}: ${figures}.${names ? ` ${names}${there.length > 3 ? ` and ${there.length - 3} more` : ''}.` : ''}`;
  };

  const lineRow = (key: 'cpu' | 'memory', name: string) => {
    const y = top[key] + LABEL;
    const segments = lineSegments(points, key);
    return (
      <g>
        <text className="zq-hist-name" x="0" y={top[key] + 11}>{name}</text>
        {!noLine[key] && <text x="100%" y={top[key] + 11} textAnchor="end">100% or more</text>}
        <line x1="0" x2="100%" y1={y} y2={y} />
        <line x1="0" x2="100%" y1={y + LINE} y2={y + LINE} />
        {noLine[key] && <text x="0" y={y + LINE / 2 + 4}>{noLine[key]}</text>}
        <svg x="0" y={y} width="100%" height={LINE} viewBox="0 0 1000 100" preserveAspectRatio="none" overflow="visible">
          {segments.filter((s) => s.length > 1).map((s) => (
            <path key={s[0].time} className="zq-hist-line" d={`M${s.map((p) => `${(x(p.time) * 10).toFixed(1)} ${(100 - p.value).toFixed(1)}`).join('L')}`} />
          ))}
        </svg>
        {segments.filter((s) => s.length === 1).map(([p]) => <circle key={p.time} className="zq-hist-point" cx={`${x(p.time)}%`} cy={y + (LINE * (100 - p.value)) / 100} r="2.5" />)}
      </g>
    );
  };

  const markRow = (kind: 'change' | 'fix', name: string) => (
    <g>
      <text className="zq-hist-name" x="0" y={top[kind] + 11}>{name}</text>
      {of(kind).length === 0 && <text x="100%" y={top[kind] + 11} textAnchor="end">{emptyRow[kind]}</text>}
      <line x1="0" x2="100%" y1={top[kind] + LABEL + MARK / 2} y2={top[kind] + LABEL + MARK / 2} />
      {of(kind).map((m) => (
        <svg key={m.key} x={`${x(m.from)}%`} y={top[kind] + LABEL + MARK / 2} overflow="visible">
          <path className={shapeClass(m)} d={kind === 'change' ? CHANGE : SHAPES[m.tone]} />
        </svg>
      ))}
    </g>
  );

  return (
    <>
      <p className="zq-section-note zq-hist-says">{at === null ? summary : describe(at)}</p>
      <div className="zq-hist-chart" aria-hidden="true">
        <svg
          width="100%" height={height}
          onPointerMove={follow} onPointerDown={follow}
          onPointerLeave={(event) => { if (event.pointerType !== 'touch') setAt(null); }}
        >
          <rect className="zq-hist-hit" width="100%" height={height} />
          {hourMarks(span).map((time) => (
            <g key={time}>
              <line className="zq-hist-hour" x1={`${x(time)}%`} x2={`${x(time)}%`} y1="0" y2={top.axis} />
              {x(time) > 7 && x(time) < 88 && (
                <text x={`${x(time)}%`} y={top.axis + 14} textAnchor="middle">{new Date(time).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}</text>
              )}
            </g>
          ))}
          <text x="100%" y={top.axis + 14} textAnchor="end">Now</text>

          {lineRow('cpu', 'CPU')}
          {lineRow('memory', 'Memory')}

          <text className="zq-hist-name" x="0" y={top.incident + 11}>Incidents</text>
          {(incidents.length === 0 || hidden > 0) && (
            <text x="100%" y={top.incident + 11} textAnchor="end">{hidden > 0 ? `${hidden} more in the table` : emptyRow.incident}</text>
          )}
          {incidents.filter((m) => (bars.get(m.key) || 0) < MOST_BARS).map((m) => {
            const width = Math.max(LEAST_WIDTH, x(m.to ?? span.end) - x(m.from));
            return (
              <rect
                key={m.key} className={`zq-hist-bar is-${m.tone}`}
                x={`${Math.min(x(m.from), 100 - width)}%`} y={top.incident + LABEL + (bars.get(m.key) || 0) * BAR_STEP} width={`${width}%`} height={BAR}
              />
            );
          })}

          {markRow('change', 'Workload changes')}
          {markRow('fix', 'Fixes')}
          {at !== null && <line className="zq-hist-at" x1={`${x(at)}%`} x2={`${x(at)}%`} y1="0" y2={top.axis} />}
        </svg>
      </div>
    </>
  );
}

/** The window the chart shows: the 24 hours before `end`. */
export const dayBefore = (end: number): TimeWindow => ({ start: end - DAY_MS, end });
