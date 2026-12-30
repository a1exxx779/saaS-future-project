import { apiFetch } from '../api/client';
import { formatApiError } from '../components/MfaEnrollment';
import type { Incident, IncidentEvent } from '../types/api';
import { otherKind } from './problemKind';
import { describeAction, fixDetails } from './remediationStatus';

/** The server's refusal; its message can be shown. */
export class IncidentsApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** Calls an incidents endpoint. Resolves with the answer's body, or throws an Error whose message can be shown. */
export async function callIncidentsApi<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await apiFetch(`/api/v1/incidents${path}`, init);
  } catch {
    throw new Error("the server can't be reached.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || data === null) throw new IncidentsApiError(formatApiError(data?.detail) || `the server answered ${res.status}.`, res.status);
  return data as T;
}

export const messageOf = (err: unknown): string => (err instanceof Error ? err.message : String(err));

export const isOwned = (owner?: string | null): owner is string => Boolean(owner && owner !== 'unassigned');

/** "45 min", "2 h 5 min", "3 d 4 h"; "under a minute" below one. */
export function formatDuration(ms: number): string {
  const minutes = Math.floor(ms / 60_000);
  if (!(minutes >= 1)) return 'under a minute';
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  if (days > 0) return hours % 24 ? `${days} d ${hours % 24} h` : `${days} d`;
  if (hours > 0) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  return `${minutes} min`;
}

/** How long the incident lasted, or has lasted so far. Null when that isn't known (resolved, with no time for it). */
export function incidentDuration(inc: Pick<Incident, 'status' | 'created_at' | 'resolved_at'>, now = Date.now()): string | null {
  const start = Date.parse(inc.created_at || '');
  const end = inc.status === 'ACTIVE' ? now : Date.parse(inc.resolved_at || '');
  return Number.isNaN(start) || Number.isNaN(end) ? null : formatDuration(end - start);
}

export function formatTime(iso?: string | null): string {
  const time = Date.parse(iso || '');
  return Number.isNaN(time) ? 'Unknown' : new Date(time).toLocaleString();
}

const DIAGNOSIS = /\s*\[AI Root Cause: ([\s\S]*)\]\s*$/;

/** The server stores the likely cause at the end of the message: `Back-off restarting [AI Root Cause: …]`. */
export function splitMessage(message?: string | null): { message: string; cause: string } {
  const text = message || '';
  const match = DIAGNOSIS.exec(text);
  const cause = match?.[1].trim() || '';
  return { message: (match ? text.slice(0, match.index) : text).trim(), cause: cause === 'None' ? '' : cause };
}

type Tone = 'ok' | 'warn' | 'bad' | 'info';

const EVENTS: Record<string, { label: string; tone: Tone }> = {
  DETECTED: { label: 'Detected', tone: 'bad' },
  DIAGNOSED: { label: 'Diagnosed', tone: 'info' },
  CHANGE_TRACKED: { label: 'Workload changed', tone: 'info' },
  QUEUED: { label: 'Fix queued', tone: 'info' },
  PENDING_APPROVAL: { label: 'Fix waiting for approval', tone: 'warn' },
  APPROVED: { label: 'Fix approved', tone: 'info' },
  REJECTED: { label: 'Fix rejected', tone: 'warn' },
  EXPIRED: { label: 'Fix expired, not run', tone: 'warn' },
  DISPATCHED: { label: 'Fix sent to the agent', tone: 'info' },
  PULL_REQUEST: { label: 'Fix sent to Git', tone: 'info' },
  VERIFIED: { label: 'Fixed and verified', tone: 'ok' },
  UNVERIFIED: { label: 'Fix ran, but not confirmed', tone: 'warn' },
  FAILED: { label: 'Fix failed', tone: 'bad' },
  ROLLED_BACK: { label: 'Fix undone', tone: 'bad' },
  REGRESSED: { label: 'The error came back', tone: 'bad' },
  ACKNOWLEDGED: { label: 'Acknowledged', tone: 'info' },
  RESOLVED: { label: 'Resolved', tone: 'ok' },
};

const CHANGES: Record<string, string> = {
  image_update: 'New image: ',
  deployment_revision: 'New revision: ',
  configmap_update: 'New contents of ',
  spec_template_update: 'New pod settings',
};

/** The server's `key=value` details of an event, in words. Anything it doesn't recognise stays as it is. */
function wordDetails(type: string, details: string): string {
  let m: RegExpExecArray | null;
  if (type === 'DETECTED' && (m = /^status=(.*), restarts=(\d+)$/.exec(details))) {
    return otherKind(m[1]) ? m[1] : `${m[1]}, ${m[2]} ${m[2] === '1' ? 'restart' : 'restarts'}`;
  }
  if (type === 'DIAGNOSED' && (m = /^provider=(.*?), action=(.*?), root_cause=([\s\S]*)$/.exec(details))) return `${m[3]} (${m[1]})`;
  if ((type === 'QUEUED' || type === 'PENDING_APPROVAL') && (m = /^action=(.*?), mode=.*?, cmd=([\s\S]*)$/.exec(details))) {
    return m[2] && m[2] !== 'None' ? `${describeAction(m[1])}: ${m[2]}` : describeAction(m[1]);
  }
  if (type === 'DISPATCHED' && (m = /^action_id=\S+, action_type=(.*)$/.exec(details))) return describeAction(m[1]);
  if (type === 'CHANGE_TRACKED' && (m = /^(\w+): ([\s\S]*)$/.exec(details)) && CHANGES[m[1]]) {
    // A hash means nothing to a reader; that the contents changed does.
    return `${CHANGES[m[1]]}${m[2].replace(/ sha256:\S+ -> sha256:\S+|^sha256:\S+ -> sha256:\S+/, '').replace(/ \(rev [^)]*\)$/, '')}`.trim();
  }
  if ((type === 'FAILED' || type === 'REGRESSED') && (m = /^action(?:_id)?=\S+?, ([\s\S]*)$/.exec(details))) return fixDetails(m[1]);
  // What older servers wrote.
  if ((type === 'APPROVED' || type === 'REJECTED') && (m = /^(.* \()([a-z_]+)\)$/.exec(details))) return `${m[1]}${describeAction(m[2])})`;
  if (type === 'RESOLVED' && details === 'Resolved by healthy telemetry push') return 'The last report no longer shows this error.';
  return fixDetails(details);
}

const ASSIGNMENT = /^assigned_to=(.*?) \(by (.*)\)$/;

/** What a timeline event says: a label, its details, and a tone for its marker. */
export function describeEvent(event: Pick<IncidentEvent, 'event_type' | 'details'>): { label: string; tone: Tone; details: string } {
  const details = event.details || '';
  if (event.event_type === 'ASSIGNED') {
    const [, owner, by] = ASSIGNMENT.exec(details) || [];
    if (!owner) return { label: 'Owner changed', tone: 'info', details };
    if (owner === 'unassigned') return { label: `Released by ${by}`, tone: 'info', details: '' };
    return { label: owner === by ? `Claimed by ${by}` : `Assigned to ${owner} by ${by}`, tone: 'info', details: '' };
  }
  const known = EVENTS[event.event_type];
  return { label: known?.label || event.event_type, tone: known?.tone || 'info', details: wordDetails(event.event_type, details) };
}

/** The timeline with its start and end. An incident opened without an agent push has no event for them. */
export function completeTimeline(inc: Incident, events: IncidentEvent[]): IncidentEvent[] {
  const has = (type: string) => events.some((e) => e.event_type === type);
  const added = (event_type: string, ts: string): IncidentEvent => ({ id: event_type, event_type, details: null, ts });
  const all = [...events];
  if (!has('DETECTED') && inc.created_at) all.push(added('DETECTED', inc.created_at));
  if (!has('RESOLVED') && inc.status === 'RESOLVED' && inc.resolved_at) all.push(added('RESOLVED', inc.resolved_at));
  return all.sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
}
