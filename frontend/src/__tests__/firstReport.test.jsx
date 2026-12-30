// UX item 5: connecting a cluster says how long it takes and what to check, and an open one what to expect.
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));
vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import AddClusterModal from '../components/AddClusterModal';
import ClusterDetailModal from '../components/ClusterDetailModal';
import { reportRhythm } from '../utils/clusterState';

const answer = (body, status = 200) => new Response(JSON.stringify(body), { status });
const pause = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
const MINUTE = 60_000;
const NOW = new Date('2026-12-30T10:00:00Z');

let heartbeat;
beforeEach(() => {
  vi.useFakeTimers({ now: NOW });
  heartbeat = vi.fn(() => answer({ heartbeat_received: false }));
  vi.mocked(apiFetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith('/heartbeat-status')) return heartbeat();
    if (String(url).endsWith('/token/rotate') && options?.method === 'POST') return answer({ token_prefix: 'zq_live_new', agent_token: 'zq_live_brand_new' });
    if (String(url).endsWith('/token')) return answer({ token_prefix: 'zq_live_old' });
    return answer({});
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('the dialog that connects a cluster', () => {
  const register = async () => {
    const onClose = vi.fn();
    const onSubmit = vi.fn(async () => ({ success: true, cluster: { cluster_id: 'c-1', name: 'prod', agent_token: 'zq_live_secret' } }));
    render(<AddClusterModal onClose={onClose} onSubmit={onSubmit} />);
    fireEvent.change(screen.getByLabelText('Cluster name'), { target: { value: 'prod' } });
    fireEvent.click(screen.getByRole('button', { name: 'Register and get the token' }));
    await pause(0);
    return onClose;
  };
  const status = () => screen.getByRole('status').textContent;
  const details = () => screen.getByText('Nothing arrives? What to check').closest('details');

  it('says how long the first report takes, and has the checks closed at first', async () => {
    await register();
    expect(screen.getByText(/normally within a minute of the last command/)).toBeInTheDocument();
    expect(status()).toBe('Waiting for the agent’s first report…');
    expect(details().open).toBe(false);
    await pause(2 * MINUTE);
    expect(details().open).toBe(false);
  });

  it('shows what to check, with the commands, when nothing arrived after three minutes', async () => {
    await register();
    await pause(3 * MINUTE + 5000);
    expect(status()).toBe('Still no report. What to check is above.');
    expect(details().open).toBe(true);
    expect(screen.getByTestId('check-agent-pods')).toHaveTextContent('kubectl -n zelqora-system get pods');
    expect(screen.getByTestId('check-agent-log')).toHaveTextContent('kubectl -n zelqora-system logs deployment/zelqora-agent --tail=20');
    expect(details()).toHaveTextContent('ImagePullBackOff');
    expect(details()).toHaveTextContent(`can’t reach ${window.location.host}`);
  });

  it('opens and closes the checks on request, and leaves them as the reader wanted', async () => {
    await register();
    const summary = screen.getByText('Nothing arrives? What to check');
    fireEvent.click(summary);
    expect(details().open).toBe(true);
    fireEvent.click(summary);
    expect(details().open).toBe(false);
    await pause(4 * MINUTE);
    expect(details().open).toBe(false);
    expect(status()).toMatch(/^Still no report/);
  });

  it('says what to expect once the report arrived, and stops asking', async () => {
    await register();
    await pause(4 * MINUTE);
    heartbeat.mockImplementation(() => answer({ heartbeat_received: true }));
    await pause(3000);
    expect(status()).toBe('Connected: the first report arrived.');
    expect(screen.getByRole('heading', { name: 'What to expect now' })).toBeInTheDocument();
    expect(document.body).toHaveTextContent('A pod that can’t start counts after 2 minutes, a new one that isn’t ready after 5.');
    expect(screen.queryByText('Nothing arrives? What to check')).toBeNull();
    const asked = heartbeat.mock.calls.length;
    await pause(MINUTE);
    expect(heartbeat).toHaveBeenCalledTimes(asked);
  });

  it('keeps asking when the server doesn’t answer, and claims nothing', async () => {
    heartbeat.mockImplementationOnce(() => { throw new TypeError('Failed to fetch'); }).mockImplementationOnce(() => answer({ detail: 'Busy' }, 503));
    await register();
    await pause(3000);
    expect(heartbeat.mock.calls.length).toBeGreaterThan(1);
    expect(status()).toBe('Waiting for the agent’s first report…');
    heartbeat.mockImplementation(() => answer({ heartbeat_received: true }));
    await pause(3000);
    expect(status()).toMatch(/^Connected/);
  });

  it('isn’t closed by a click beside it while it shows the token', async () => {
    const onClose = await register();
    const overlay = document.querySelector('.modal-overlay');
    fireEvent.mouseDown(overlay);
    fireEvent.click(overlay);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByTestId('issued-agent-token')).toHaveTextContent('zq_live_secret');
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('still closes by a click beside it before there is a token', () => {
    const onClose = vi.fn();
    render(<AddClusterModal onClose={onClose} onSubmit={vi.fn()} />);
    const overlay = document.querySelector('.modal-overlay');
    fireEvent.mouseDown(overlay);
    fireEvent.click(overlay);
    expect(onClose).toHaveBeenCalled();
  });
});

const as = (role) => ({ id: 'u1', email: 'a@example.com', role });
const NEW = { cluster_id: 'c-new', name: 'new', provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 0, ready_nodes: 0, total_pods: 0, problematic_pods_count: 0, last_checked_at: 'Waiting for the first report' };
const PROD = { ...NEW, cluster_id: 'c-prod', name: 'prod', total_nodes: 3, ready_nodes: 3, total_pods: 12, last_checked_at: '2026-12-30 09:59:50 UTC', connection_mode: 'agent-push', report_every_seconds: 31 };
const open = async (cluster, role = 'admin') => {
  render(<ClusterDetailModal cluster={cluster} user={as(role)} onClose={vi.fn()} />);
  await pause(0);
};

describe('a cluster that never reported', () => {
  it('leads to the install commands, and says what to check', async () => {
    await open(NEW, 'viewer');
    expect(screen.getByTestId('check-agent-pods')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Replace the token' })).toBeNull();
    expect(screen.getByText(/an admin can replace it/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show the install commands' }));
    expect(screen.getByTestId('security-agent-helm-command')).toBeInTheDocument();
  });

  it('lets an admin replace the token, and shows the new one', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    await open(NEW);
    fireEvent.click(screen.getByRole('button', { name: 'Replace the token' }));
    await pause(0);
    expect(screen.queryByTestId('security-agent-install')).toBeNull(); // said no: nothing happens
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Replace the token' }));
    await pause(0);
    expect(screen.getByText('zq_live_brand_new')).toBeInTheDocument();
    expect(screen.getByTestId('security-agent-install')).toBeInTheDocument();
  });

  it('that is read with a kubeconfig has no agent to check', async () => {
    await open({ ...NEW, connection_mode: 'direct' });
    expect(screen.getByText('No report yet', { selector: 'strong' })).toBeInTheDocument();
    expect(screen.queryByTestId('check-agent-pods')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Show the install commands' })).toBeNull();
  });
});

describe('how often a cluster reports', () => {
  it.each([
    [31, 'about every 30 seconds'], [16, 'about every 15 seconds'], [1, 'about every 5 seconds'], [58, 'about every minute'], [62, 'about every minute'],
    [92, 'about every 90 seconds'], [119, 'about every 2 minutes'], [310, 'about every 5 minutes'], [null, null], [undefined, null], [0, null], [-5, null],
  ])('%s seconds: %s', (report_every_seconds, words) => {
    expect(reportRhythm({ report_every_seconds })).toBe(words);
  });

  it('shows beside the last report, and nothing when it isn’t known', async () => {
    await open(PROD);
    expect(screen.getByText('Last report less than a minute ago')).toBeInTheDocument();
    expect(screen.getByText('Usually reports about every 30 seconds')).toBeInTheDocument();
    cleanup();
    await open({ ...PROD, report_every_seconds: null });
    expect(screen.queryByText(/Usually reports/)).toBeNull();
    cleanup();
    await open({ ...PROD, is_mock: true });
    expect(screen.queryByText(/Usually reports/)).toBeNull();
  });
});

describe('the wait before a problem counts', () => {
  const WAITS = /can’t start after 2 minutes, a new one that isn’t ready after 5/;

  it('is said where failing pods are looked for', async () => {
    await open(PROD);
    expect(screen.getByText('Nothing is failing')).toBeInTheDocument();
    expect(screen.getByText(WAITS)).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('group', { name: 'Pods to show' })).getByRole('button', { name: /^All pods/ }));
    expect(screen.queryByText(WAITS)).toBeNull();
  });

  it.each([['a demo', { is_mock: true }], ['one read with a kubeconfig', { connection_mode: 'direct' }], ['one that went offline', { overall_status: 'Offline' }]])(
    'isn’t said for %s', async (_, over) => {
      await open({ ...PROD, ...over });
      expect(screen.getByRole('group', { name: 'Pods to show' })).toBeInTheDocument();
      expect(screen.queryByText(WAITS)).toBeNull();
    },
  );
});
