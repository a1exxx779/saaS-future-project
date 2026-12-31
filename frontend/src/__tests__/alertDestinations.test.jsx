import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within, renderHook, act } from '@testing-library/react';
import AlertDestinationsCard from '../components/AlertDestinationsCard';
import AlertsPage from '../pages/AlertsPage';
import { useAlerts } from '../hooks/useAlerts';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '../api/client';

const mockedApiFetch = vi.mocked(apiFetch);

const json = (body, status = 200) => Promise.resolve({ ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body) });

const SLACK_DEST = {
  id: 'dest-1',
  name: 'On-call Slack',
  channel: 'slack',
  target_hint: 'hooks.slack.com/…/abcd',
  min_severity: 'HIGH',
  all_clusters: false,
  cluster_ids: ['c1'],
  events: ['incident'],
  persona: 'standard',
  enabled: true,
  signed: false,
  last_delivery_at: '2026-12-01T10:00:00Z',
  last_delivery_ok: false,
  last_delivery_error: 'HTTP 404',
};

const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'staging' }];

function mockApi({ destinations = [SLACK_DEST], emailAvailable = false, handlers = {} } = {}) {
  mockedApiFetch.mockImplementation((input, init = {}) => {
    const url = String(input);
    const method = (init.method || 'GET').toUpperCase();
    const key = `${method} ${url}`;
    if (handlers[key]) return handlers[key](init);
    if (key === 'GET /api/v1/alerts/capabilities') return json({ channels: [], email_available: emailAvailable });
    if (key === 'GET /api/v1/alerts/destinations') return json({ destinations });
    return json({});
  });
}

const calls = (method, url) => mockedApiFetch.mock.calls.filter(([u, init]) => String(u) === url && ((init?.method || 'GET').toUpperCase() === method));

describe('Alert destinations card (v4 item 5, part B)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('lists destinations without their targets and shows a failed last delivery', async () => {
    mockApi();
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'viewer' }} triggerToast={vi.fn()} />);
    const row = (await screen.findByText('On-call Slack')).closest('tr');
    expect(within(row).getByText('On-call Slack')).toBeInTheDocument();
    expect(within(row).getByText('hooks.slack.com/…/abcd')).toBeInTheDocument();
    expect(within(row).getByText('prod-eu')).toBeInTheDocument();
    expect(within(row).getByText('High and above')).toBeInTheDocument();
    expect(within(row).getByText('Failed')).toBeInTheDocument();
    expect(within(row).getByText('HTTP 404')).toBeInTheDocument();
  });

  it('hides edit, delete and test from a viewer', async () => {
    mockApi();
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'viewer' }} triggerToast={vi.fn()} />);
    await screen.findByText('On-call Slack');
    expect(screen.queryByRole('button', { name: /Add destination/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Edit / })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Delete / })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Test / })).not.toBeInTheDocument();
    expect(screen.getByText('Only admins can change this.')).toBeInTheDocument();
  });

  it('lets an operator test but not edit, and reports a failed test honestly', async () => {
    const toast = vi.fn();
    mockApi({
      handlers: { 'POST /api/v1/alerts/destinations/dest-1/test': () => json({ delivered: false, error: 'HTTP 404' }) },
    });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'operator' }} triggerToast={toast} />);
    await screen.findByText('On-call Slack');
    expect(screen.queryByRole('button', { name: /^Edit / })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Test / }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining('failed: HTTP 404'), 'error'));
    expect(calls('POST', '/api/v1/alerts/destinations/dest-1/test')).toHaveLength(1);
  });

  it('creates a signed webhook and shows its signing secret once', async () => {
    let created = null;
    mockApi({
      destinations: [],
      handlers: {
        'POST /api/v1/alerts/destinations': (init) => {
          created = JSON.parse(init.body);
          return json({ id: 'dest-2', name: created.name, channel: 'webhook', signing_secret: 'zq_whsec_secret123' }, 201);
        },
      },
    });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /Add destination/i }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'PagerTree' } });
    fireEvent.change(screen.getByLabelText('Channel'), { target: { value: 'webhook' } });
    fireEvent.change(screen.getByLabelText('Webhook URL'), { target: { value: 'https://alerts.example.com/hook' } });
    fireEvent.change(screen.getByLabelText('Minimum severity'), { target: { value: 'CRITICAL' } });
    fireEvent.click(screen.getByLabelText('Agent offline'));
    fireEvent.click(screen.getByLabelText(/All clusters/));
    fireEvent.click(screen.getByLabelText('staging'));
    fireEvent.click(within(screen.getByRole('form', { name: /New alert destination/i })).getByRole('button', { name: /Add destination/i }));

    expect(await screen.findByTestId('alert-signing-secret')).toHaveTextContent('zq_whsec_secret123');
    expect(created).toEqual({
      name: 'PagerTree',
      channel: 'webhook',
      target: 'https://alerts.example.com/hook',
      min_severity: 'CRITICAL',
      all_clusters: false,
      cluster_ids: ['c2'],
      events: ['incident'],
      persona: 'standard',
      enabled: true,
    });

    fireEvent.click(screen.getByRole('button', { name: /Done/i }));
    expect(screen.queryByTestId('alert-signing-secret')).not.toBeInTheDocument();
  });

  it('refuses an empty cluster selection before calling the API', async () => {
    mockApi({ destinations: [] });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /Add destination/i }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Ops' } });
    fireEvent.change(screen.getByLabelText('Webhook URL'), { target: { value: 'https://hooks.slack.com/services/T/B/x' } });
    fireEvent.click(screen.getByLabelText(/All clusters/));
    fireEvent.click(within(screen.getByRole('form', { name: /New alert destination/i })).getByRole('button', { name: /Add destination/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/at least one cluster/i);
    expect(calls('POST', '/api/v1/alerts/destinations')).toHaveLength(0);
  });

  it('shows the server error when a create is refused', async () => {
    mockApi({
      destinations: [],
      handlers: { 'POST /api/v1/alerts/destinations': () => json({ detail: 'Webhook URLs must use https.' }, 400) },
    });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /Add destination/i }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Ops' } });
    fireEvent.change(screen.getByLabelText('Webhook URL'), { target: { value: 'http://hooks.slack.com/x' } });
    fireEvent.click(within(screen.getByRole('form', { name: /New alert destination/i })).getByRole('button', { name: /Add destination/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Webhook URLs must use https.');
  });

  it('keeps the stored target when an edit leaves it blank', async () => {
    let updated = null;
    mockApi({
      handlers: {
        'PUT /api/v1/alerts/destinations/dest-1': (init) => {
          updated = JSON.parse(init.body);
          return json({ id: 'dest-1' });
        },
      },
    });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /^Edit / }));
    expect(screen.getByLabelText('Webhook URL')).toHaveValue('');
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Renamed' } });
    fireEvent.click(screen.getByRole('button', { name: /Save changes/i }));
    await waitFor(() => expect(updated).not.toBeNull());
    expect(updated.name).toBe('Renamed');
    expect(updated).not.toHaveProperty('target');
    expect(updated.cluster_ids).toEqual(['c1']);
  });

  it('asks for a new target when an edit changes the channel', async () => {
    mockApi();
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /^Edit / }));
    fireEvent.change(screen.getByLabelText('Channel'), { target: { value: 'discord' } });
    fireEvent.click(screen.getByRole('button', { name: /Save changes/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/needs a new target/i);
    expect(calls('PUT', '/api/v1/alerts/destinations/dest-1')).toHaveLength(0);
  });

  it('deletes only after confirmation', async () => {
    mockApi({ handlers: { 'DELETE /api/v1/alerts/destinations/dest-1': () => json({ status: 'deleted' }) } });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /^Delete / }));
    expect(calls('DELETE', '/api/v1/alerts/destinations/dest-1')).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: /Confirm delete/i }));
    await waitFor(() => expect(calls('DELETE', '/api/v1/alerts/destinations/dest-1')).toHaveLength(1));
  });

  it('disables email when the operator has not configured SMTP', async () => {
    mockApi({ destinations: [], emailAvailable: false });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /Add destination/i }));
    expect(screen.getByRole('option', { name: /Email \(no SMTP server configured\)/ })).toBeDisabled();
  });

  it('offers email when SMTP is configured', async () => {
    mockApi({ destinations: [], emailAvailable: true });
    render(<AlertDestinationsCard clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /Add destination/i }));
    await waitFor(() => expect(screen.getByRole('option', { name: 'Email' })).not.toBeDisabled());
  });
});

describe('Browser-only Slack URL is retired', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('useAlerts clears the stale key and the sound test sends nothing to the server', async () => {
    mockApi();
    localStorage.setItem('zelqora_slack_url', 'https://hooks.slack.com/services/T/B/secret');
    const toast = vi.fn();
    const clusters = [{ name: 'prod', top_issue: { pod_name: 'api', status: 'CrashLoopBackOff', namespace: 'default' } }];
    const { result } = renderHook(() => useAlerts(clusters, toast));
    expect(localStorage.getItem('zelqora_slack_url')).toBeNull();
    expect(result.current).not.toHaveProperty('slackUrl');
    await act(async () => {
      await result.current.handleSoundTest('click');
    });
    expect(mockedApiFetch).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('Sound test played'), 'warning');
  });

  it('AlertsPage has no browser webhook field or "Connected" badge', async () => {
    mockApi();
    render(
      <AlertsPage
        alertPersona="standard"
        setAlertPersona={vi.fn()}
        clusters={CLUSTERS}
        handleSoundTest={vi.fn()}
        triggerToast={vi.fn()}
        user={{ role: 'admin' }}
      />
    );
    await screen.findByText('On-call Slack');
    expect(screen.queryByText(/Connected/)).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/hooks\.slack\.com/)).not.toBeInTheDocument();
    expect(localStorage.getItem('zelqora_slack_url')).toBeNull();
  });
});
