import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import AuditExportsCard from '../components/AuditExportsCard';
import AuditPage from '../pages/AuditPage';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';

const BASE = '/api/v1/audit-logs/exports';
const SPLUNK = {
  id: 'aexp-1', name: 'Security Splunk', kind: 'splunk', url_hint: 'splunk.example.com:8088', splunk_index: 'security', enabled: true,
  pending: 0, last_success_at: '2026-12-15T10:00:00Z', last_error: null, next_attempt_at: null,
};

const json = (body, status = 200) => Promise.resolve({ ok: status < 300, status, json: () => Promise.resolve(body) });

/** @param {any[]} exports @param {Record<string, (init: any) => any>} [handlers] */
function mockApi(exports, handlers = {}) {
  vi.mocked(apiFetch).mockImplementation((url, init = {}) => {
    const key = `${init.method || 'GET'} ${url}`;
    if (handlers[key]) return handlers[key](init);
    return json(key === `GET ${BASE}` ? { exports } : {});
  });
}

const sentTo = (method, url) => vi.mocked(apiFetch).mock.calls.filter(([u, init]) => u === url && (init?.method || 'GET') === method);
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe('Audit exports (v4 item 22, part A)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('says how each export is doing', async () => {
    mockApi([
      SPLUNK,
      { ...SPLUNK, id: 'down', pending: 1200, last_error: 'Splunk answered HTTP 403: Invalid token.', next_attempt_at: '2026-12-15T11:00:00Z' },
      { ...SPLUNK, id: 'off', enabled: false, pending: 1, last_success_at: null },
      { ...SPLUNK, id: 'busy', pending: 2 },
    ]);
    render(<AuditExportsCard />);
    const row = async (id) => within(await screen.findByTestId(`audit-export-${id}`));
    expect((await row('aexp-1')).getByText('Up to date')).toBeInTheDocument();
    expect((await row('aexp-1')).getByText(/splunk\.example\.com:8088, index security/)).toBeInTheDocument();
    expect((await row('down')).getByText(/Invalid token\. 1.?200 events waiting\. Next try/)).toBeInTheDocument();
    expect((await row('down')).queryByText('Up to date')).not.toBeInTheDocument();
    expect((await row('off')).getByText('Paused, 1 event waiting')).toBeInTheDocument();
    expect((await row('off')).getByText('Nothing sent yet')).toBeInTheDocument();
    expect((await row('busy')).getByText('Sending: 2 events waiting')).toBeInTheDocument();
  });

  it('adds a Splunk export', async () => {
    mockApi([], { [`POST ${BASE}`]: () => json(SPLUNK, 201) });
    render(<AuditExportsCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add export' }));
    type('Name', 'Security Splunk');
    type('HTTP Event Collector address', 'https://splunk.example.com:8088');
    type('Token', 'abc');
    type('Start with', 'beginning');
    fireEvent.submit(screen.getByRole('form', { name: 'New audit export' }));
    await waitFor(() => expect(screen.queryByRole('form')).not.toBeInTheDocument());
    expect(JSON.parse(sentTo('POST', BASE)[0][1].body)).toEqual({
      name: 'Security Splunk', kind: 'splunk', url: 'https://splunk.example.com:8088', splunk_token: 'abc', splunk_index: '', start: 'beginning', enabled: true,
    });
    expect(screen.queryByTestId('audit-export-secret')).not.toBeInTheDocument();
  });

  it("shows a webhook's signing secret once and asks for no token", async () => {
    mockApi([], { [`POST ${BASE}`]: () => json({ ...SPLUNK, kind: 'webhook', signing_secret: 'zq_whsec_x' }, 201) });
    render(<AuditExportsCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add export' }));
    type('Send to', 'webhook');
    expect(screen.queryByLabelText('Token')).not.toBeInTheDocument();
    type('Name', 'Hook');
    type('Webhook URL', 'https://siem.example.com/x');
    fireEvent.submit(screen.getByRole('form'));
    expect(await screen.findByTestId('audit-export-secret')).toHaveTextContent('zq_whsec_x');
    expect(JSON.parse(sentTo('POST', BASE)[0][1].body)).toEqual({
      name: 'Hook', kind: 'webhook', url: 'https://siem.example.com/x', start: 'now', enabled: true,
    });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByTestId('audit-export-secret')).not.toBeInTheDocument();
  });

  it('keeps the stored address and token when they are left empty, and shows why a change was refused', async () => {
    mockApi([SPLUNK], { [`PUT ${BASE}/aexp-1`]: () => json({ detail: 'Changing the Splunk address needs the token again.' }, 400) });
    render(<AuditExportsCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    expect(screen.getByLabelText('Send to')).toBeDisabled();
    type('Index (optional)', '');
    fireEvent.submit(screen.getByRole('form', { name: 'Edit Security Splunk' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('needs the token again');
    expect(screen.getByRole('form')).toBeInTheDocument();
    expect(JSON.parse(sentTo('PUT', `${BASE}/aexp-1`)[0][1].body)).toEqual({ name: 'Security Splunk', splunk_index: '', enabled: true });
  });

  it('reports a refused test event, and deletes only after confirming', async () => {
    const toast = vi.fn();
    mockApi([SPLUNK], { [`POST ${BASE}/aexp-1/test`]: () => json({ delivered: false, error: 'Splunk answered HTTP 403.' }) });
    render(<AuditExportsCard triggerToast={toast} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Send test event' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining('failed: Splunk answered HTTP 403.'), 'error'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(sentTo('DELETE', `${BASE}/aexp-1`)).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(sentTo('DELETE', `${BASE}/aexp-1`)).toHaveLength(1));
  });

  it('says so when the exports cannot be loaded, instead of showing none', async () => {
    vi.mocked(apiFetch).mockRejectedValue(new TypeError('Failed to fetch'));
    render(<AuditExportsCard />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the audit exports.');
  });

  it('is on the audit page only for someone who can read the log', async () => {
    const logs = '/api/v1/audit-logs?limit=100';
    mockApi([], { [`GET ${logs}`]: () => json({ detail: 'Admin role required.' }, 403) });
    const { unmount } = render(<AuditPage />);
    expect(await screen.findByText('Admin role required.')).toBeInTheDocument();
    expect(screen.queryByText('Send to your security tools')).not.toBeInTheDocument();
    unmount();
    mockApi([], { [`GET ${logs}`]: () => json({ org_id: 'org-1', logs: [] }) });
    render(<AuditPage />);
    expect(await screen.findByText('Send to your security tools')).toBeInTheDocument();
  });
});
