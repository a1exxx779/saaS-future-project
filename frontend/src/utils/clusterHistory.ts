import type { Incident, RemediationAction, TelemetryTrendPoint, WorkloadChange } from '../types/api';
import { describeEvent, formatDuration, splitMessage } from './incidents';
import { problemWords } from './problemWords';
import { describeAction, describeRemediationStatus } from './remediationStatus';

export const DAY_MS = 24 * 3_600_000;
/** A point is the average of 15 minutes. Two that are further apart than this have a time without reports between them. */
const LONGEST_STEP_MS = 20 * 60_000;
/** The most the server lists: older entries of the same day may be missing from a full list. */
export const LIST_LIMITS = { incidents: 200, changes: 50, fixes: 10 } as const;

export interface TimeWindow {
  start: number;
  end: number;
}

/** What the server keeps about one cluster's last 24 hours. A list that couldn't be loaded is null, never empty. */
export interface HistorySources {
  points: TelemetryTrendPoint[] | null;
  incidents: Incident[] | null;
  changes: WorkloadChange[] | null;
  fixes: RemediationAction[] | null;
}

export type MomentKind = 'incident' | 'change' | 'fix';
/** The state it stands for; "none" for what is neither good nor bad. */
export type MomentTone = 'ok' | 'warn' | 'bad' | 'none';

export interface Moment {
  key: string;
  kind: MomentKind;
  tone: MomentTone;
  from: number;
  /** When it ended; null while an incident is open. A change or a fix is one moment. */
  to: number | null;
  title: string;
  /** The Kubernetes term for an incident's title. */
  term?: string;
  where: string;
  details: string[];
  incidentId?: string;
}

const timeOf = (iso?: string | null): number => Date.parse(iso || '');
const placeOf = (namespace?: string | null, name?: string | null) => [namespace, name].filter(Boolean).join('/') || 'The cluster';
const shorten = (text: string, most = 220) => (text.length > most ? `${text.slice(0, most - 1).trimEnd()}…` : text);

function incidentMoment(incident: Incident): Moment {
  const from = timeOf(incident.created_at);
  const open = incident.status === 'ACTIVE';
  const ended = timeOf(incident.resolved_at);
  const to = open ? null : Number.isNaN(ended) ? from : ended;
  const { message, cause } = splitMessage(incident.message);
  const length = open ? 'Still open.' : Number.isNaN(ended) ? 'Resolved; when wasn’t recorded.' : `Resolved after ${formatDuration(ended - from)}.`;
  return {
    key: incident.id, kind: 'incident', tone: incident.severity === 'WARNING' ? 'warn' : 'bad', from, to,
    ...problemWords(incident.issue_type), where: placeOf(incident.namespace, incident.pod_name),
    details: [length, shorten(cause || message)].filter(Boolean), incidentId: incident.id,
  };
}

/** One rollout is recorded as several changes (its image, its revision): they are one moment. */
function changeMoments(changes: WorkloadChange[]): Moment[] {
  const byRollout = new Map<string, Moment>();
  for (const change of changes) {
    const from = timeOf(change.ts);
    const where = placeOf(change.namespace, change.pod_name);
    const key = `change ${from} ${where}`;
    const words = shorten(describeEvent({ event_type: 'CHANGE_TRACKED', details: change.diff }).details.replace(' -> ', ' to '));
    const known = byRollout.get(key);
    if (known) known.details.push(words);
    else byRollout.set(key, { key, kind: 'change', tone: 'none', from, to: from, title: 'Workload changed', where, details: [words] });
  }
  return [...byRollout.values()];
}

const FIX_TONES: Record<string, MomentTone> = { COMPLETED: 'ok', UNVERIFIED: 'warn', FAILED: 'bad', REGRESSED: 'bad' };

/** A fix stands where it reached the cluster; one that never did, where it was decided or proposed. */
function fixMoment(fix: RemediationAction, start: number): Moment {
  const times = [fix.dispatched_at, fix.completed_at, fix.queued_at].map(timeOf).filter((time) => !Number.isNaN(time));
  const from = times.find((time) => time >= start) ?? times[0] ?? NaN;
  const by = fix.approved_by && fix.status !== 'REJECTED' && fix.status !== 'EXPIRED' ? ` Approved by ${fix.approved_by}.` : '';
  return {
    key: fix.action_id, kind: 'fix', tone: FIX_TONES[fix.status] || 'none', from, to: from,
    title: describeAction(fix.action_type), where: placeOf(fix.namespace, fix.pod_name),
    details: [`${describeRemediationStatus(fix.status).label}.${by}`],
  };
}

/** The incidents, workload changes and fixes of the window, the newest first. */
export function listMoments({ incidents, changes, fixes }: HistorySources, { start }: TimeWindow): Moment[] {
  return [
    ...(incidents || []).map(incidentMoment),
    ...changeMoments(changes || []),
    ...(fixes || []).map((fix) => fixMoment(fix, start)),
  ].filter((m) => !Number.isNaN(m.from) && (m.to === null || m.to >= start)).sort((a, b) => b.from - a.from);
}

/** From when on a full list goes back, if that is less than the window; null when nothing is missing. */
function reachesBackTo(times: number[], limit: number, start: number): number | null {
  if (times.length < limit) return null;
  const oldest = Math.min(...times);
  return oldest > start ? oldest : null;
}

export function shortLists({ incidents, changes, fixes }: HistorySources, { start }: TimeWindow): { what: string; since: number }[] {
  const lists: [string, number | null][] = [
    [`${LIST_LIMITS.incidents} incidents`, reachesBackTo((incidents || []).map((i) => timeOf(i.created_at)), LIST_LIMITS.incidents, start)],
    [`${LIST_LIMITS.changes} recorded changes`, reachesBackTo((changes || []).map((c) => timeOf(c.ts)), LIST_LIMITS.changes, start)],
    [`${LIST_LIMITS.fixes} fixes`, reachesBackTo((fixes || []).map((f) => timeOf(f.queued_at)), LIST_LIMITS.fixes, start)],
  ];
  return lists.filter((list): list is [string, number] => list[1] !== null).map(([what, since]) => ({ what, since }));
}

export interface MeasuredPoint {
  time: number;
  cpu: number | null;
  memory: number | null;
  problems: number | null;
}

/** The points in order of time. One without a time can't be placed. */
export function measuredPoints(points: TelemetryTrendPoint[] | null): MeasuredPoint[] {
  return (points || [])
    .map((p) => ({ time: timeOf(p.ts), cpu: p.cpu_usage_pct, memory: p.memory_usage_pct, problems: p.issues_count ?? null }))
    .filter((p) => !Number.isNaN(p.time))
    .sort((a, b) => a.time - b.time);
}

/** The pieces of a line. It breaks where nothing was reported and where nothing was measured. */
export function lineSegments(points: MeasuredPoint[], of: 'cpu' | 'memory'): { time: number; value: number }[][] {
  const segments: { time: number; value: number }[][] = [];
  let last: number | null = null;
  for (const point of points) {
    const value = point[of];
    if (value !== null) {
      if (last === null || point.time - last > LONGEST_STEP_MS) segments.push([]);
      segments[segments.length - 1].push({ time: point.time, value });
    }
    last = value === null ? null : point.time;
  }
  return segments;
}

/** The times without a report. A null `from` or `to` is the window's edge. */
export function silences(points: MeasuredPoint[], { start, end }: TimeWindow): { from: number | null; to: number | null }[] {
  if (points.length === 0) return [];
  const found: { from: number | null; to: number | null }[] = [];
  if (points[0].time - start > LONGEST_STEP_MS) found.push({ from: null, to: points[0].time });
  points.slice(1).forEach((point, i) => {
    if (point.time - points[i].time > LONGEST_STEP_MS) found.push({ from: points[i].time, to: point.time });
  });
  const last = points[points.length - 1].time;
  if (end - last > LONGEST_STEP_MS) found.push({ from: last, to: null });
  return found;
}

/** The point that stands for `time`, or null when nothing was reported around it. */
export function pointAt(points: MeasuredPoint[], time: number): MeasuredPoint | null {
  // A point carries the time of the last report of its 15 minutes.
  const next = points.find((p) => p.time >= time);
  if (next && next.time - time <= 15 * 60_000) return next;
  const before = [...points].reverse().find((p) => p.time < time);
  return before && time - before.time <= 2 * 60_000 ? before : null;
}

/** "62%"; the server doesn't tell how far above 100% it was. */
export const share = (value: number | null): string => (value === null ? 'Not measured' : value >= 100 ? '100% or more' : `${Math.round(value)}%`);

export const clock = (time: number): string => new Date(time).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

function dayName(time: number, now: number): string {
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  const day = new Date(time).toDateString();
  if (day === new Date(now).toDateString()) return 'today';
  return day === yesterday.toDateString() ? 'yesterday' : `on ${new Date(time).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`;
}

/** "Today, 14:30" or "Yesterday, 23:10"; the date for what is older. */
export function dayAndTime(time: number, now: number): string {
  const day = dayName(time, now).replace(/^on /, '');
  return `${day[0].toUpperCase()}${day.slice(1)}, ${clock(time)}`;
}

/** The same inside a sentence: "14:30 today". */
export const timeInWords = (time: number, now: number): string => `${clock(time)} ${dayName(time, now)}`;

/** "between 05:39 and 07:54 today", "between 23:10 yesterday and 01:20 today" */
export const betweenInWords = (from: number, to: number, now: number): string =>
  `between ${dayName(from, now) === dayName(to, now) ? clock(from) : timeInWords(from, now)} and ${timeInWords(to, now)}`;

/** Which row each incident's bar gets, so that two at the same time don't cover each other. `apart`: the least time between two bars. */
export function packBars(moments: Moment[], { start, end }: TimeWindow, apart: number): Map<string, number> {
  const freeFrom: number[] = [];
  const rows = new Map<string, number>();
  for (const m of [...moments].sort((a, b) => a.from - b.from)) {
    const from = Math.max(m.from, start);
    const until = Math.max(m.to ?? end, from + apart) + apart;
    const free = freeFrom.findIndex((time) => time <= from);
    const row = free === -1 ? freeFrom.length : free;
    freeFrom[row] = until;
    rows.set(m.key, row);
  }
  return rows;
}

/** The round hours to mark: every six, in the reader's own time. */
export function hourMarks({ start, end }: TimeWindow, every = 6): number[] {
  const at = new Date(start);
  at.setMinutes(0, 0, 0);
  const marks: number[] = [];
  for (let i = 0; i < 26; i += 1) {
    at.setHours(at.getHours() + 1);
    if (at.getTime() >= end) break;
    if (at.getHours() % every === 0) marks.push(at.getTime());
  }
  return marks;
}
