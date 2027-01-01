// UI item 12, part A: the whole audit log can be read, in words, and a check that didn't run isn't a pass.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import AuditPage from '../pages/AuditPage';
import { actionName, isDone, resultName } from '../utils/auditLog';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const ADMIN = { role: 'admin' };
const entry = (id: number, more = {}) => ({
  id: `aud-${id}`, action: 'AUTH_LOGIN', actor_email: 'ana@example.com', target: null, result: 'SUCCESS', ip_address: '10.0.0.7', details: null,
  entry_hash: `v2:abcdef12${id}`, created_at: '2026-12-25T10:00:00Z', ...more,
});
type Answer = object | (() => object);
const serve = (log: (params: URLSearchParams) => Answer | null, check: object | null = { valid: true, message: 'Verified 3 records.' }) =>
  vi.mocked(apiFetch).mockImplementation(async (input) => {
    const url = new URL(String(input), 'http://x');
    const body = url.pathname.endsWith('/verify') ? check : url.pathname.endsWith('/exports') ? { exports: [] } : log(url.searchParams);
    return { ok: body !== null, status: body === null ? 500 : 200, json: async () => body ?? {} } as Response;
  });
const asked = () => vi.mocked(apiFetch).mock.calls.map(([u]) => String(u)).filter((u) => u.includes('/audit-logs?'));

beforeEach(() => vi.clearAllMocks());

describe('the audit log', () => {
  it('says what happened in words, with who, from where and the code', async () => {
    serve(() => ({ total: 2, actions: ['AUTH_LOGIN'], logs: [entry(1), entry(2, { action: 'CLUSTER_DELETE', result: 'DENIED', target: 'prod', actor_email: null, actor_id: null, ip_address: null })] }));
    render(<AuditPage user={ADMIN} />);
    const first = within((await screen.findByText('Sign-in', { selector: 'td div' })).closest('tr') as HTMLElement);
    expect(first.getByText('AUTH_LOGIN')).toBeInTheDocument();
    expect(first.getByText('from 10.0.0.7')).toBeInTheDocument();
    expect(first.getByText('Done')).toBeInTheDocument();
    expect(first.getByRole('button', { name: 'abcdef12: copy the entry’s hash' })).toHaveAttribute('title', 'v2:abcdef121');
    const second = within(screen.getByText('Cluster removed').closest('tr') as HTMLElement);
    expect(second.getByText('Denied')).toBeInTheDocument();
    expect(second.getByText('ZELQORA')).toBeInTheDocument();
  });

  it('still names what was done in the terminal that ZELQORA had', () => {
    expect(actionName('TERMINAL_EXEC')).toBe('Terminal command');
  });

  it('has every page of it, and starts again when something else is shown', async () => {
    serve((p) => ({ total: p.get('action') ? 1 : 120, actions: ['AUTH_LOGIN', 'RUNBOOK_RUN'], logs: [entry(Number(p.get('offset')))] }));
    render(<AuditPage user={ADMIN} />);
    expect(await screen.findByText('120 in total')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(asked()).toContain('/api/v1/audit-logs?limit=50&offset=50'));
    fireEvent.change(screen.getByLabelText('Filter by action'), { target: { value: 'RUNBOOK_RUN' } });
    await waitFor(() => expect(asked()).toContain('/api/v1/audit-logs?limit=50&offset=0&action=RUNBOOK_RUN'));
    expect(await screen.findByText('1 in total')).toBeInTheDocument();
  });

  it('says whether the entries are as they were written, and when that could not be checked', async () => {
    serve(() => ({ total: 0, actions: [], logs: [] }));
    const { unmount } = render(<AuditPage user={ADMIN} />);
    expect(await screen.findByText('Nothing was changed or removed')).toBeInTheDocument();
    expect(screen.getByText('Verified 3 records.')).toBeInTheDocument();
    unmount();

    serve(() => ({ total: 0, actions: [], logs: [] }), { valid: false, message: "Tampering detected on audit record 'aud-2'." });
    const broken = render(<AuditPage user={ADMIN} />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/Entries were changed or removed.*aud-2/);
    broken.unmount();

    serve(() => ({ total: 0, actions: [], logs: [] }), null);
    render(<AuditPage user={ADMIN} />);
    expect(await screen.findByText('Not checked')).toBeInTheDocument();
    serve(() => ({ total: 0, actions: [], logs: [] }));
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(await screen.findByText('Nothing was changed or removed')).toBeInTheDocument();
  });

  it('says that it could not be loaded, and keeps what was shown', async () => {
    let up = true;
    serve(() => (up ? { total: 1, actions: ['AUTH_LOGIN'], logs: [entry(1)] } : null));
    render(<AuditPage user={ADMIN} />);
    await screen.findByText('ana@example.com');
    up = false;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('What is shown may be out of date.');
    expect(screen.getByText('ana@example.com')).toBeInTheDocument();
  });

  it('asks the server for nothing when somebody cannot read it', () => {
    render(<AuditPage user={{ role: 'operator' }} />);
    expect(screen.getByText(/Only an organization admin can read it/)).toBeInTheDocument();
    expect(screen.queryByText('Send to your security tools')).not.toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
  });
});

describe('names in the audit log', () => {
  it('has words for a name it does not know', () => {
    expect(actionName('SOME_NEW_THING')).toBe('Some new thing');
    expect(resultName('PENDING_MFA')).toBe('Waits for the code');
    expect(resultName('BLOCKED')).toBe('Blocked');
    expect([isDone('COMPLETED'), isDone('FAILURE')]).toEqual([true, false]);
  });
});
