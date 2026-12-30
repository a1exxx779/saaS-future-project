import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { SERVER_ALERTS } from '../components/ServerAlertsCard';
import OrgAdminPage from '../pages/OrgAdminPage';
import { apiFetch } from '../api/client';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

const fetchMock = vi.mocked(apiFetch);
const operator = { id: 'u-1', email: 'me@zelqora.test', role: 'admin', org_id: 'org-mine', can_invite_organizations: true };
const answer = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body }) as Response;
const working = { emails: ['ana@zelqora.test', 'me@zelqora.test'], can_send: true };

let alerts: () => Response;
let test: () => Response;
const card = async () => within((await screen.findByRole('heading', { name: 'Problems of this server' })).closest('section') as HTMLElement);

beforeEach(() => {
  alerts = () => answer(working);
  test = () => answer(working);
  fetchMock.mockImplementation(async (url, options) => {
    if (String(url) === SERVER_ALERTS) return alerts();
    if (String(url) === `${SERVER_ALERTS}/test` && options?.method === 'POST') return test();
    return answer({}, 503);
  });
});
afterEach(() => vi.clearAllMocks());

describe('Problems of this server, on the Organization page', () => {
  it.each([
    ['an admin who does not run the server', { ...operator, can_invite_organizations: false }],
    ['a member who is no admin', { ...operator, role: 'operator' }],
  ])('is not there for %s, and asks the server nothing', async (_who, user) => {
    render(<OrgAdminPage user={user} />);
    await screen.findByRole('heading', { name: 'Organization' });
    expect(screen.queryByText('Problems of this server')).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).startsWith(SERVER_ALERTS))).toBe(false);
  });

  it('says who is told, and what an outside checker should open', async () => {
    render(<OrgAdminPage user={operator} />);
    const shown = await card();
    expect(await shown.findByText('ana@zelqora.test, me@zelqora.test')).toBeInTheDocument();
    expect(shown.getByText(`${window.location.origin}/readyz`)).toBeInTheDocument();
  });

  it('sends a test email and says to whom', async () => {
    const toast = vi.fn();
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    fireEvent.click(await (await card()).findByRole('button', { name: 'Send a test email' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Test email sent to ana@zelqora.test, me@zelqora.test.', 'success'));
  });

  it('says why a test email was not sent', async () => {
    const toast = vi.fn();
    test = () => answer({ detail: 'The test email wasn’t sent. SMTP: refused' }, 502);
    render(<OrgAdminPage user={operator} triggerToast={toast} />);
    const button = await (await card()).findByRole('button', { name: 'Send a test email' });
    fireEvent.click(button);
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining('SMTP: refused'), 'error'));
    await waitFor(() => expect(button).toBeEnabled());
  });

  it('says that nobody is told when the server cannot send email', async () => {
    alerts = () => answer({ emails: ['me@zelqora.test'], can_send: false });
    render(<OrgAdminPage user={operator} />);
    const shown = await card();
    expect(await shown.findByText('Nobody is told.')).toBeInTheDocument();
    expect(shown.queryByRole('button')).toBeNull();
  });

  it('says when it could not be loaded, and tries again', async () => {
    alerts = () => answer({ detail: 'down' }, 500);
    render(<OrgAdminPage user={operator} />);
    const shown = await card();
    expect(await shown.findByRole('alert')).toHaveTextContent('Couldn\'t load who is told about problems');
    alerts = () => answer(working);
    fireEvent.click(shown.getByRole('button', { name: 'Try again' }));
    expect(await shown.findByRole('button', { name: 'Send a test email' })).toBeInTheDocument();
  });
});
