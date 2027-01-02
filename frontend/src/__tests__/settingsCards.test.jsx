// UI item 12, part B: the settings' Prometheus and Loki card, what it deletes by itself, and the account panel.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import ObservabilityCard from '../components/ObservabilityCard';
import OldDataCard from '../components/OldDataCard';
import { MemoryRouter } from 'react-router-dom';
import DataPage from '../pages/DataPage';
import SettingsPage from '../pages/SettingsPage';
import { ClusterLoadContext } from '../hooks/useClusterLoad';
import RemoveClustersCard from '../components/RemoveClustersCard';
import { isMasked } from '../utils/secrets';

const json = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
const URL = '/api/v1/settings/observability-context';
const SAVED = {
  prometheus_enabled: true, prometheus_url: 'https://prom.acme.test', masked_prometheus_token: 'abcd...wxyz',
  loki_enabled: false, loki_url: '', masked_loki_token: '', query_window_minutes: 15, max_log_lines: 30,
};
const posted = (url) => apiFetch.mock.calls.filter(([u, init]) => u === url && init?.method === 'POST').map(([, init]) => JSON.parse(init.body));

beforeEach(() => vi.clearAllMocks());

describe('Prometheus and Loki', () => {
  it('says which service answers and which does not, with its own reason', async () => {
    apiFetch.mockImplementation((url) => (url.endsWith('/verify')
      ? json({ status: 'partial', prometheus: { reachable: true, message: 'Prometheus reachable' }, loki: { reachable: false, message: 'HTTP 502' } }) : json(SAVED)));
    render(<ObservabilityCard />);
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Use Loki' }));
    fireEvent.change(screen.getByLabelText('Loki address'), { target: { value: 'https://loki.acme.test' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test the connection' }));
    expect(await screen.findByText('Prometheus answers.')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Loki doesn’t answer: HTTP 502');
  });

  it('tests only what is used', async () => {
    apiFetch.mockImplementation((url) => (url.endsWith('/verify') ? json({ loki: { reachable: true, message: 'ok' } }) : json({ ...SAVED, loki_enabled: true, loki_url: 'https://loki.acme.test' })));
    render(<ObservabilityCard />);
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Use Prometheus' }));
    fireEvent.click(screen.getByRole('button', { name: 'Test the connection' }));
    expect(await screen.findByText('Loki answers.')).toBeInTheDocument();
    expect(posted(`${URL}/verify`)[0]).toMatchObject({ prometheus_url: '', prometheus_auth_token: '', loki_url: 'https://loki.acme.test' });
  });

  it('keeps the saved token when it is not typed again, and shows what the server kept', async () => {
    const toast = vi.fn();
    apiFetch.mockImplementation((_, init) => json(init?.method === 'POST' ? { ...SAVED, prometheus_url: 'https://new.test', masked_prometheus_token: '' } : SAVED));
    render(<ObservabilityCard triggerToast={toast} />);
    fireEvent.change(await screen.findByLabelText('Prometheus address'), { target: { value: 'https://new.test' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save these settings' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Prometheus and Loki settings saved.', 'success'));
    expect(posted(URL)[0]).toMatchObject({ prometheus_url: 'https://new.test', prometheus_auth_token: null, query_window_minutes: 15 });
    expect(screen.getByLabelText('Prometheus token (optional)')).toHaveValue('');
  });

  it('shows no form when the settings cannot be loaded', async () => {
    apiFetch.mockImplementation(() => json({ detail: 'busy' }, 503));
    render(<ObservabilityCard />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn\'t load the Prometheus and Loki settings: busy');
    expect(screen.queryByRole('button', { name: 'Save these settings' })).toBeNull();
  });
});

describe('Old data', () => {
  const run = async (answer) => {
    const toast = vi.fn();
    apiFetch.mockImplementation(answer);
    const { unmount } = render(<OldDataCard canDelete triggerToast={toast} />);
    fireEvent.click(screen.getByRole('button', { name: 'Delete now what is old enough' }));
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /^Yes, delete/ }));
    await waitFor(() => expect(toast).toHaveBeenCalled());
    unmount();
    const [url, init] = apiFetch.mock.calls[0];
    expect([url, init.method]).toEqual(['/api/v1/system/purge-metrics?days=7', 'POST']);
    apiFetch.mockClear();
    return toast.mock.calls[0];
  };

  it('deletes only after asking, and says how many records went or why none did', async () => {
    expect(await run(() => json({ purged_records: 42 }))).toEqual(['42 old records deleted.', 'success']);
    expect(await run(() => json({ purged_records: 0 }))).toEqual(['Nothing was old enough to delete.', 'success']);
    expect(await run(() => json({ detail: 'Requires admin role' }, 403))).toEqual(['Nothing was deleted: Requires admin role', 'error']);
    expect((await run(() => Promise.reject(new TypeError('Failed to fetch'))))[1]).toBe('error');
  });

  it('names everything that is deleted, to everybody', () => {
    render(<OldDataCard canDelete={false} />);
    expect(screen.getByText(/CPU and memory history older than 7 days, and resolved incidents, entries in incident timelines and finished fixes older than 30 days/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('Remove all clusters', () => {
  const within = (load, props) => <ClusterLoadContext.Provider value={{ loaded: true, loadError: '', onRetry: vi.fn(), ...load }}><RemoveClustersCard onRemoveAll={vi.fn()} {...props} /></ClusterLoadContext.Provider>;

  it('says what goes and what stays, asks first with how many there are, and keeps the focus', async () => {
    const onRemoveAll = vi.fn(async () => {});
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    const { rerender } = render(within({}, { clusterCount: 6, onRemoveAll }));
    expect(screen.getByText(/incidents, fixes, rules for fixes and history, for good\. The audit log stays\. Nothing changes inside your clusters/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove all (6)' }));
    expect(confirm.mock.calls[0][0]).toMatch(/^Remove all 6 clusters from ZELQORA\?/);
    expect(onRemoveAll).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Remove all (6)' }));
    expect(onRemoveAll).toHaveBeenCalledTimes(1);
    rerender(within({}, { clusterCount: 0, onRemoveAll }));
    expect(screen.getByText('No cluster is connected.')).toHaveFocus();
    expect(screen.queryByRole('button')).toBeNull();
    confirm.mockRestore();
  });

  it('doesn’t say that there are none before the clusters are known', () => {
    const { rerender } = render(within({ loaded: false }, { clusterCount: 0 }));
    expect(screen.getByText('Loading the clusters…')).toBeInTheDocument();
    rerender(within({ loaded: false, loadError: 'Busy' }, { clusterCount: 0 }));
    expect(screen.getByRole('alert')).toHaveTextContent('Couldn’t load the clusters: Busy');
    expect(screen.queryByText('No cluster is connected.')).toBeNull();
  });

  it.each([['admin', 1], ['operator', 0], ['viewer', 0]])('is there for an admin only (%s)', (role, times) => {
    apiFetch.mockImplementation(() => json({}));
    render(<DataPage user={{ email: 'a@acme.test', role }} clusters={[{ cluster_id: 'c-1', name: 'a' }, { cluster_id: 'c-2', name: 'b' }]} onRemoveAllClusters={vi.fn()} />);
    expect(screen.queryAllByRole('button', { name: 'Remove all (2)' })).toHaveLength(times);
  });
});

it('Settings says who is signed in and with which role', async () => {
  apiFetch.mockImplementation((url) => json(url === '/api/v1/system/status' ? { version: '2.3.0' } : {}));
  render(<MemoryRouter><SettingsPage user={{ email: 'op@acme.test', full_name: 'Bob Ops', role: 'operator', org_id: 'org-acme' }} /></MemoryRouter>);
  expect(screen.getByText('Bob Ops')).toBeInTheDocument();
  expect(screen.getByText('Operator')).toBeInTheDocument();
  expect(await screen.findByText('v2.3.0')).toBeInTheDocument();
});

it('recognises every way the server masks a secret', () => {
  for (const masked of ['sk-p...abcd', '•'.repeat(8), '****']) expect(isMasked(masked)).toBe(true);
  for (const typed of ['', 'sk-real.key', 'a.b..c']) expect(isMasked(typed)).toBe(false);
});
