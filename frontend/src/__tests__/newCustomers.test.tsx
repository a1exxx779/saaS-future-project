import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { NEW_CUSTOMERS } from '../components/NewCustomersCard';
import OrgAdminPage from '../pages/OrgAdminPage';
import { apiFetch } from '../api/client';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

const fetchMock = vi.mocked(apiFetch);
const operator = { id: 'u-1', email: 'me@zelqora.test', role: 'admin', org_id: 'org-mine', can_invite_organizations: true };
const answer = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body }) as Response;
const OPEN = { id: 'n1', email: 'ana@acme.test', org_name: 'Acme Ltd', created_by: 'me@zelqora.test', expires_at: '2999-01-01T00:00:00Z', used_at: null };

let replies: Record<string, () => Response> = {};
const sent = (method: string) => fetchMock.mock.calls
  .filter(([url, init]) => String(url).startsWith(NEW_CUSTOMERS) && (init?.method || 'GET') === method)
  .map(([url, init]) => ({ url, body: init?.body ? JSON.parse(String(init.body)) : null }));
const card = async () => within((await screen.findByRole('heading', { name: 'New customers' })).closest('section') as HTMLElement);

beforeEach(() => {
  replies = { [`GET ${NEW_CUSTOMERS}`]: () => answer({ invites: [] }) };
  fetchMock.mockImplementation(async (url, init) => (replies[`${init?.method || 'GET'} ${url}`] || (() => answer({}, 503)))());
});
afterEach(() => vi.clearAllMocks());

const invite = (email: string, name: string) => {
  fireEvent.change(screen.getByLabelText('Their email address'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Name of their organization'), { target: { value: name } });
  fireEvent.click(screen.getByRole('button', { name: 'Invite customer' }));
};

describe('New customers on the Organization page', () => {
  it.each([
    ['an admin who does not run the server', { ...operator, can_invite_organizations: false }],
    ['an older server that does not say', { ...operator, can_invite_organizations: undefined }],
    ['a member who is no admin', { ...operator, role: 'operator' }],
  ])('is not there for %s, and asks the server nothing', async (_who, user) => {
    render(<OrgAdminPage user={user} />);
    await screen.findByRole('heading', { name: 'Organization' });
    expect(screen.queryByText('New customers')).toBeNull();
    expect(sent('GET')).toEqual([]);
  });

  it('invites somebody to an organization of their own', async () => {
    const toast = vi.fn();
    replies[`POST ${NEW_CUSTOMERS}`] = () => {
      replies[`GET ${NEW_CUSTOMERS}`] = () => answer({ invites: [OPEN] });
      return answer({ ...OPEN, invite_token: 'zq_inv_shown', emailed: true, email_problem: null });
    };
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    const customers = await card();
    expect(await customers.findByText('Nobody invited yet.')).toBeInTheDocument();
    expect(customers.getByText(/They can.t see your clusters or members, and you can.t see theirs/)).toBeInTheDocument();
    fireEvent.change(customers.getByLabelText('Invite valid for'), { target: { value: '720' } });
    invite(' ana@acme.test ', ' Acme Ltd ');
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Invite emailed to ana@acme.test.', 'success'));
    expect(sent('POST').map((s) => s.body)).toEqual([{ email: 'ana@acme.test', org_name: 'Acme Ltd', expires_hours: 720 }]);
    expect(await customers.findByText('Acme Ltd')).toBeInTheDocument();
    expect(customers.getByText('Open')).toBeInTheDocument();
    expect(customers.getByText('zq_inv_shown')).toBeInTheDocument();
    expect(customers.getByText(/You don.t need to send them this token/)).toBeInTheDocument();
    expect(customers.getByLabelText('Their email address')).toHaveValue('');
  });

  it.each([
    [{ emailed: false, email_problem: 'The email couldn\'t be sent.' }, 'Invite created, but it was not emailed.', 'warning', /couldn.t be sent\. Send ana@acme\.test this token yourself/],
    [{ emailed: false, email_problem: null }, 'Invite created. Copy its token now.', 'success', /Send this token to the person you are inviting/],
  ])('says when the invite was not emailed: %o', async (delivery, message, kind, text) => {
    const toast = vi.fn();
    replies[`POST ${NEW_CUSTOMERS}`] = () => answer({ ...OPEN, invite_token: 'zq_inv_shown', ...delivery });
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    const customers = await card();
    invite('ana@acme.test', 'Acme Ltd');
    await waitFor(() => expect(toast).toHaveBeenCalledWith(message, kind));
    expect(customers.getByText(text)).toBeInTheDocument();
  });

  it('keeps what was typed when the server refuses, and says why', async () => {
    const toast = vi.fn();
    replies[`POST ${NEW_CUSTOMERS}`] = () => answer({ detail: 'This address already has an account.' }, 409);
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    await card();
    invite('ana@acme.test', 'Acme Ltd');
    await waitFor(() => expect(toast).toHaveBeenCalledWith('This address already has an account.', 'error'));
    expect(screen.getByLabelText('Their email address')).toHaveValue('ana@acme.test');
    expect(screen.getByLabelText('Name of their organization')).toHaveValue('Acme Ltd');
  });

  it('withdraws an open invite after asking, with its token, and offers nothing for a used one', async () => {
    const toast = vi.fn();
    replies[`GET ${NEW_CUSTOMERS}`] = () => answer({ invites: [OPEN, { ...OPEN, id: 'n2', org_name: 'Used Ltd', used_at: '2026-12-02T00:00:00Z' }] });
    replies[`POST ${NEW_CUSTOMERS}`] = () => answer({ ...OPEN, invite_token: 'zq_inv_shown', emailed: true });
    replies[`DELETE ${NEW_CUSTOMERS}/n1`] = () => answer({});
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    const customers = await card();
    invite('ana@acme.test', 'Acme Ltd');
    expect(await customers.findByText('zq_inv_shown')).toBeInTheDocument();
    expect(customers.queryByRole('button', { name: /Used Ltd/ })).toBeNull();
    fireEvent.click(customers.getByRole('button', { name: 'Withdraw the invite for Acme Ltd' }));
    expect(sent('DELETE')).toEqual([]);
    fireEvent.click(customers.getByRole('button', { name: 'Confirm withdraw the invite for Acme Ltd' }));
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith('Invite withdrawn.', 'success'));
    expect(customers.queryByText('zq_inv_shown')).toBeNull();
  });

  it('says what could not be loaded or withdrawn', async () => {
    const toast = vi.fn();
    replies[`GET ${NEW_CUSTOMERS}`] = () => answer({ invites: [OPEN] });
    replies[`DELETE ${NEW_CUSTOMERS}/n1`] = () => answer({ detail: 'This invite was already used, so it can\'t be withdrawn.' }, 400);
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    const customers = await card();
    fireEvent.click(await customers.findByRole('button', { name: 'Withdraw the invite for Acme Ltd' }));
    fireEvent.click(customers.getByRole('button', { name: 'Confirm withdraw the invite for Acme Ltd' }));
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith(expect.stringContaining('already used'), 'error'));
    replies[`GET ${NEW_CUSTOMERS}`] = () => answer({ detail: 'busy' }, 503);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(await customers.findByText(/busy/)).toBeInTheDocument();
  });
});
