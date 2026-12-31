// UX item 3: what changed, on one time line. Nothing is drawn, counted or called quiet that wasn't reported.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import ClusterHistoryTab from '../components/cluster-detail/ClusterHistoryTab';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { betweenInWords, clock, dayAndTime, hourMarks, lineSegments, listMoments, measuredPoints, packBars, pointAt, share, shortLists, silences, timeInWords } from '../utils/clusterHistory';

const MIN = 60_000;
const NOW = new Date(2026, 11, 30, 15, 0, 0).getTime();
const SPAN = { start: NOW - 24 * 60 * MIN, end: NOW };
const ago = (minutes) => new Date(NOW - minutes * MIN).toISOString();
const point = (minutes, cpu = 50, memory = 40, over = {}) => ({ timestamp: '', ts: ago(minutes), cpu_usage_pct: cpu, memory_usage_pct: memory, active_pods: 20, issues_count: 0, nodes: 3, ...over });
/** A point every 15 minutes, from `from` to `to` minutes ago. */
const steady = (from, to, ...values) => Array.from({ length: (from - to) / 15 + 1 }, (_, i) => point(from - i * 15, ...values));
const incident = (id, minutes, over = {}) => ({
  id, cluster_id: 'c1', cluster_name: 'prod', issue_type: 'CrashLoopBackOff', namespace: 'shop', pod_name: 'web-1', severity: 'CRITICAL',
  message: 'Back-off restarting [AI Root Cause: PAYMENT_API_URL is not set]', status: 'ACTIVE', assigned_to: 'unassigned', created_at: ago(minutes), resolved_at: null, ...over,
});
const change = (id, minutes, diff = 'image_update: web:1 -> web:2', over = {}) => ({ id, pod_name: 'web', namespace: 'shop', diff, ts: ago(minutes), change_type: '', previous_value: '', new_value: '', ...over });
const fix = (id, minutes, over = {}) => ({ action_id: id, action_type: 'rollback', pod_name: 'web-1', namespace: 'shop', status: 'COMPLETED', queued_at: ago(minutes + 5), dispatched_at: ago(minutes), completed_at: ago(minutes - 2), approved_by: null, ...over });
const sources = (over = {}) => ({ points: [], incidents: [], changes: [], fixes: [], ...over });

describe('the lines', () => {
  const pieces = (points, of = 'cpu') => lineSegments(measuredPoints(points), of).map((s) => s.map((p) => p.value));

  it('break where nothing was reported, and don’t join the two sides', () => {
    expect(pieces([point(75, 10), point(60, 11), point(30, 12), point(15, 13)])).toEqual([[10, 11], [12, 13]]);
  });

  it('break where one figure wasn’t measured, for that figure only', () => {
    const points = [point(45, 10), point(30, null), point(15, 13)];
    expect(pieces(points)).toEqual([[10], [13]]);
    expect(pieces(points, 'memory')).toEqual([[40, 40, 40]]);
  });

  it('take a measured zero for a measurement', () => {
    expect(pieces([point(30, 0), point(15, 0)])).toEqual([[0, 0]]);
  });

  it('leave out a point without a time', () => {
    expect(measuredPoints([point(15), { ...point(15), ts: undefined }])).toHaveLength(1);
    expect(measuredPoints(null)).toEqual([]);
  });

  it.each([[null, 'Not measured'], [0, '0%'], [62.4, '62%'], [99.9, '100%'], [100, '100% or more']])('say %s as %s', (value, words) => {
    expect(share(value)).toBe(words);
  });
});

describe('the times without a report', () => {
  const quiet = (points) => silences(measuredPoints(points), SPAN).map(({ from, to }) => [from && (NOW - from) / MIN, to && (NOW - to) / MIN]);

  it('are the start, the middle and the end', () => {
    expect(quiet([...steady(600, 300), ...steady(120, 60)])).toEqual([[null, 600], [300, 120], [60, null]]);
  });

  it('are none while the reports keep coming', () => {
    expect(quiet(steady(1425, 0))).toEqual([]);
  });

  it('aren’t guessed without any point', () => {
    expect(quiet([])).toEqual([]);
  });

  it('have no figures when pointed at', () => {
    const points = measuredPoints([point(300, 10), point(60, 20)]);
    const at = (minutes) => pointAt(points, NOW - minutes * MIN)?.cpu;
    expect([at(310), at(300), at(299), at(200), at(70), at(30)]).toEqual([10, 10, 10, undefined, 20, undefined]);
  });
});

describe('what happened', () => {
  const list = (over) => listMoments(sources(over), SPAN);

  it('is sorted, the newest first, and has all three kinds', () => {
    expect(list({ incidents: [incident('i', 90)], changes: [change('c', 95)], fixes: [fix('f', 80)] }).map((m) => m.kind)).toEqual(['fix', 'incident', 'change']);
  });

  it('includes an incident from before that was open in these hours, not one that had ended', () => {
    const old = { status: 'RESOLVED' };
    expect(list({ incidents: [
      incident('open', 5000), incident('ended', 5000, { ...old, resolved_at: ago(100) }), incident('gone', 5000, { ...old, resolved_at: ago(2000) }),
    ] }).map((m) => m.key)).toEqual(['open', 'ended']);
  });

  it('says how long an incident lasted, and its cause', () => {
    const [ended, open] = list({ incidents: [incident('a', 60, { status: 'RESOLVED', resolved_at: ago(35) }), incident('b', 70, { severity: 'WARNING' })] });
    expect(ended).toMatchObject({ tone: 'bad', details: ['Resolved after 25 min.', 'PAYMENT_API_URL is not set'] });
    expect(open).toMatchObject({ tone: 'warn', to: null, details: ['Still open.', 'PAYMENT_API_URL is not set'] });
  });

  it('doesn’t invent when an incident ended', () => {
    expect(list({ incidents: [incident('a', 60, { status: 'RESOLVED' })] })[0]).toMatchObject({ to: NOW - 60 * MIN, details: ['Resolved; when wasn’t recorded.', expect.any(String)] });
  });

  it('counts one rollout once, and keeps each part of it', () => {
    const moments = list({ changes: [change('1', 60), change('2', 60, 'deployment_revision: rev 7 -> rev 8 (rev 8)'), change('3', 60, undefined, { pod_name: 'api' }), change('4', 2000)] });
    expect(moments.map((m) => [m.where, m.details])).toEqual([['shop/web', ['New image: web:1 to web:2', 'New revision: rev 7 to rev 8']], ['shop/api', ['New image: web:1 to web:2']]]);
  });

  it('puts a fix where it reached the cluster, or where it was decided when it never did', () => {
    const at = (f) => list({ fixes: [f] }).map((m) => [(NOW - m.from) / MIN, m.tone, m.details[0]]);
    expect(at(fix('ran', 60, { approved_by: 'ana@example.com' }))).toEqual([[60, 'ok', 'Fixed and verified. Approved by ana@example.com.']]);
    expect(at(fix('waits', 60, { status: 'PENDING_APPROVAL', dispatched_at: null, completed_at: null }))).toEqual([[65, 'none', 'Waiting for approval.']]);
    expect(at(fix('no', 60, { status: 'REJECTED', dispatched_at: null, approved_by: 'ana@example.com' }))).toEqual([[58, 'none', 'Rejected.']]);
    expect(at(fix('back', 60, { status: 'REGRESSED' }))).toEqual([[60, 'bad', 'Fixed, but the error came back.']]);
    expect(at(fix('unsure', 60, { status: 'UNVERIFIED' }))).toEqual([[60, 'warn', 'Ran, but not confirmed.']]);
    expect(at(fix('old', 3000))).toEqual([]);
  });

  it('says when a full list doesn’t reach back 24 hours, and only then', () => {
    const many = (n, step) => Array.from({ length: n }, (_, i) => fix(`f${i}`, i * step));
    expect(shortLists(sources({ fixes: many(10, 30) }), SPAN)).toEqual([{ what: '10 fixes', since: NOW - 275 * MIN }]);
    expect(shortLists(sources({ fixes: many(9, 30) }), SPAN)).toEqual([]);
    expect(shortLists(sources({ fixes: many(10, 200) }), SPAN)).toEqual([]);
    expect(shortLists(sources({ incidents: null, changes: null, fixes: null }), SPAN)).toEqual([]);
  });

  it('gives incidents at the same time rows of their own', () => {
    const ended = (minutes) => ({ status: 'RESOLVED', resolved_at: ago(minutes) });
    const moments = list({ incidents: [incident('a', 300, ended(200)), incident('b', 250, ended(240)), incident('c', 100), incident('d', 90)] });
    expect(Object.fromEntries(packBars(moments, SPAN, 5 * MIN))).toEqual({ a: 0, b: 1, c: 0, d: 1 });
  });
});

describe('the time axis', () => {
  it('has the round hours of the reader’s own day', () => {
    expect(hourMarks(SPAN).map((t) => new Date(t).getHours())).toEqual([18, 0, 6, 12]);
  });

  it('says a time in a sentence, with its day once', () => {
    const at = (minutes) => NOW - minutes * MIN;
    expect(betweenInWords(at(300), at(200), NOW)).toBe(`between ${clock(at(300))} and ${clock(at(200))} today`);
    expect(betweenInWords(at(1200), at(200), NOW)).toBe(`between ${clock(at(1200))} yesterday and ${clock(at(200))} today`);
    expect(timeInWords(at(72 * 60), NOW)).toMatch(/ on .*27/);
  });

  it('names today, yesterday and older days', () => {
    expect(dayAndTime(NOW - 60 * MIN, NOW)).toMatch(/^Today, /);
    expect(dayAndTime(NOW - 20 * 60 * MIN, NOW)).toMatch(/^Yesterday, /);
    expect(dayAndTime(NOW - 72 * 60 * MIN, NOW)).toMatch(/27/);
  });
});

describe('the History tab', () => {
  const CLUSTER = { cluster_id: 'c1', name: 'prod', overall_status: 'Healthy', last_checked_at: ago(0), connection_mode: 'agent-push', total_nodes: 3, ready_nodes: 3 };
  const answer = (body, status = 200) => new Response(JSON.stringify(body), { status });
  let server;
  const part = (url) => (/\/incidents\?/.test(url) ? 'incidents' : { trends: 'points', changes: 'changes', 'remediation-status': 'fixes', events: 'events' }[url.split('/').pop()]);
  const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
  const open = async (over = {}, cluster = CLUSTER) => {
    server = { points: steady(1425, 0), incidents: [], changes: [], fixes: [], events: [], ...over };
    const view = render(<MemoryRouter><ClusterHistoryTab cluster={cluster} /></MemoryRouter>);
    await settle();
    return view;
  };
  const says = (text) => expect(document.body.textContent).toMatch(text);
  const chart = () => document.querySelector('.zq-hist-chart');

  beforeEach(() => {
    vi.useFakeTimers({ now: NOW });
    vi.mocked(apiFetch).mockReset().mockImplementation(async (input) => {
      const body = server[part(String(input))];
      if (body === undefined) return answer({ detail: 'Busy' }, 503);
      return answer(Array.isArray(body) && ['points', 'changes'].includes(part(String(input))) ? { [part(String(input))]: body } : part(String(input)) === 'fixes' ? { actions: body } : body);
    });
  });
  afterEach(() => vi.useRealTimers());

  it('says that it loads, and nothing else', () => {
    vi.mocked(apiFetch).mockImplementation(() => new Promise(() => {}));
    render(<MemoryRouter><ClusterHistoryTab cluster={CLUSTER} /></MemoryRouter>);
    expect(screen.getByRole('status')).toHaveTextContent('Loading this cluster');
    expect(chart()).toBeNull();
  });

  it('shows the lines, the bars and the marks, and the same in tables', async () => {
    await open({ incidents: [incident('inc/1', 90)], changes: [change('c', 95)], fixes: [fix('f', 80)] });
    expect(chart().querySelectorAll('path.zq-hist-line')).toHaveLength(2);
    expect(chart().querySelectorAll('rect.zq-hist-bar.is-bad')).toHaveLength(1);
    expect(chart().querySelectorAll('.zq-hist-mark')).toHaveLength(2);
    expect(chart()).toHaveAttribute('aria-hidden', 'true');
    const rows = within(screen.getByRole('table', { name: 'What happened in the last 24 hours' })).getAllByRole('row').slice(1);
    expect(rows.map((r) => r.textContent)).toEqual([expect.stringMatching(/Fix.*Roll back.*shop\/web-1.*Fixed and verified/), expect.stringMatching(/Incident, critical.*Still open/), expect.stringMatching(/Change.*web:1 to web:2/)]);
    expect(screen.getByRole('link', { name: 'Keeps crashing' })).toHaveAttribute('href', '/incidents?incident=inc%2F1');
    expect(screen.getByRole('link', { name: 'Keeps crashing' }).closest('td')).toHaveTextContent(/Keeps crashing CrashLoopBackOff$/);
    expect(document.querySelectorAll('.zq-hist-figures tbody tr')).toHaveLength(96);
    says('1 incident, 1 workload change and 1 fix.');
  });

  it('says "100% or more" on the chart and in the table, as the server stops there', async () => {
    await open({ points: [point(15, 100), point(0, 100)] });
    expect(chart()).toHaveTextContent('100% or more');
    expect(document.querySelector('.zq-hist-figures tbody tr')).toHaveTextContent('100% or more');
    says('Above 100% it isn’t known how far.');
  });

  it('draws nothing where nothing was reported, and says when that was', async () => {
    await open({ points: [...steady(1425, 600), ...steady(300, 60)] });
    expect(chart().querySelectorAll('path.zq-hist-line')).toHaveLength(4);
    says(/No report between .* and .* today\. What happened then isn’t known\./);
    says(/No report since .*What happened since isn’t known\./);
  });

  it('draws no line without a measurement', async () => {
    await open({ points: steady(1425, 0, null, null) });
    expect(chart().querySelectorAll('.zq-hist-line, .zq-hist-point')).toHaveLength(0);
    says('CPU and memory use isn’t measured. It comes from metrics-server');
    expect(chart()).not.toHaveTextContent('100% or more');
  });

  it.each([
    [{}, 'No report in these 24 hours'],
    [{ connection_mode: 'direct' }, 'Kept only for clusters with an agent'],
    [{ is_mock: true }, 'Demo cluster: nothing is measured'],
  ])('without any point says why: %o', async (over, why) => {
    await open({ points: [] }, { ...CLUSTER, ...over });
    expect(chart()).toHaveTextContent(why);
    expect(chart().querySelectorAll('.zq-hist-line, .zq-hist-point')).toHaveLength(0);
    expect(screen.queryByText('CPU and memory as a table')).toBeNull();
  });

  it('doesn’t make a silent day look like a quiet one', async () => {
    const { unmount } = await open({ points: [] });
    says('sent no report in these 24 hours. What happened in the cluster isn’t known.');
    unmount();
    await open({ points: [] }, { ...CLUSTER, connection_mode: 'direct' });
    expect(document.body.textContent).not.toMatch(/sent no report/);
  });

  it('of a cluster that never reported says so, unless something else recorded an incident', async () => {
    const fresh = { ...CLUSTER, last_checked_at: 'Waiting for the first report', total_nodes: 0, ready_nodes: 0 };
    const { unmount } = await open({ points: [] }, fresh);
    says(/^Nothing is known about this cluster until its first report\./);
    expect(chart()).toBeNull();
    unmount();
    await open({ points: [], incidents: [incident('from-an-alert', 60)] }, fresh);
    expect(chart()).toHaveTextContent('Nothing reported yet');
    expect(screen.getByRole('link', { name: 'Keeps crashing' })).toBeInTheDocument();
  });

  it('says that nothing happened only when every list was loaded', async () => {
    const { unmount } = await open();
    says('No incident, workload change or fix was recorded in the last 24 hours.');
    unmount();
    await open({ incidents: undefined });
    expect(screen.getByRole('alert')).toHaveTextContent('Part of this cluster’s history couldn’t be loaded: the incidents.');
    expect(document.body.textContent).not.toMatch(/No incident, workload|0 incidents/);
    expect(chart()).toHaveTextContent('Couldn’t be loaded');
  });

  it('shows one error when nothing could be loaded, and tries again', async () => {
    await open({ points: undefined, incidents: undefined, changes: undefined, fixes: undefined, events: undefined });
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(chart()).toBeNull();
    server = { points: steady(30, 0), incidents: [], changes: [], fixes: [], events: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await settle();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(chart()).not.toBeNull();
  });

  it('takes an answer it can’t read for a failure, not for an empty list', async () => {
    await open({ incidents: { detail: 'something else' } });
    expect(screen.getByRole('alert')).toHaveTextContent('the incidents');
  });

  it('loads again every minute and after a fix’s news, and keeps what it had when that fails', async () => {
    await open({ incidents: [incident('i', 90)] });
    const calls = () => vi.mocked(apiFetch).mock.calls.length;
    expect(calls()).toBe(5);
    server.incidents = undefined;
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(calls()).toBe(10);
    expect(screen.getByRole('alert')).toHaveTextContent('may be incomplete or out of date');
    expect(screen.getByRole('link', { name: 'Keeps crashing' })).toBeInTheDocument();
    window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT, { detail: { cluster_id: 'other' } }));
    await settle();
    expect(calls()).toBe(10);
    window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT, { detail: { cluster_id: 'c1' } }));
    await settle();
    expect(calls()).toBe(15);
  });

  it('never shows another cluster’s history', async () => {
    const { rerender } = await open({ incidents: [incident('i', 90)] });
    vi.mocked(apiFetch).mockImplementation(() => new Promise(() => {}));
    rerender(<MemoryRouter><ClusterHistoryTab cluster={{ ...CLUSTER, cluster_id: 'c2' }} /></MemoryRouter>);
    await settle();
    expect(screen.getByRole('status')).toBeInTheDocument();
    expect(screen.queryByText('Keeps crashing')).toBeNull();
  });

  it('shows six rows, and the rest when asked', async () => {
    await open({ incidents: Array.from({ length: 14 }, (_, i) => incident(`i${i}`, 90 + i)) });
    const rows = () => within(screen.getByRole('table', { name: /What happened/ })).getAllByRole('row').length - 1;
    expect(rows()).toBe(6);
    expect(chart()).toHaveTextContent('9 more in the table');
    fireEvent.click(screen.getByRole('button', { name: 'Show all 14' }));
    expect(rows()).toBe(14);
  });

  it('reads the moment that is pointed at', async () => {
    await open({ points: [...steady(1425, 600, 62, 48), ...steady(300, 0, 20, 30)], incidents: [incident('i', 720, { status: 'RESOLVED', resolved_at: ago(660) })] });
    const svg = chart().querySelector('svg');
    svg.getBoundingClientRect = () => ({ left: 0, width: 1440 });
    const pointTo = (minutesAgo) => {
      const event = new window.MouseEvent('pointermove', { bubbles: true, clientX: 1440 - minutesAgo });
      act(() => { svg.dispatchEvent(event); });
      return document.querySelector('.zq-hist-says').textContent;
    };
    expect(pointTo(700)).toMatch(/^Today, .*: CPU 62%, memory 48%, 0 problems\. Keeps crashing\.$/);
    expect(pointTo(450)).toMatch(/: no report\.$/);
    expect(pointTo(100)).toMatch(/: CPU 20%, memory 30%, 0 problems\.$/);
  });
});
