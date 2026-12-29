import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ENCRYPTION_KEY } from '../components/EncryptionKeyCard';
import { NEW_CUSTOMERS } from '../components/NewCustomersCard';
import OrgAdminPage from '../pages/OrgAdminPage';
import { apiFetch } from '../api/client';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

const fetchMock = vi.mocked(apiFetch);
const operator = { id: 'u-1', email: 'me@zelqora.test', role: 'admin', org_id: 'org-mine', can_invite_organizations: true };
const answer = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body }) as Response;

let status: () => Response;
const asked = () => fetchMock.mock.calls.filter(([url]) => String(url) === ENCRYPTION_KEY).length;
const card = async () => within((await screen.findByRole('heading', { name: 'Encryption key' })).closest('section') as HTMLElement);
const nothingShown = async (times = 1) => {
  await screen.findByRole('heading', { name: 'New customers' });
  await waitFor(() => expect(asked()).toBe(times));
  await waitFor(() => expect(screen.queryByRole('heading', { name: 'Encryption key' })).toBeNull());
};

beforeEach(() => {
  fetchMock.mockImplementation(async (url) => {
    if (String(url) === ENCRYPTION_KEY) return status();
    return String(url) === NEW_CUSTOMERS ? answer({ invites: [] }) : answer({}, 503);
  });
});
afterEach(() => vi.clearAllMocks());

describe('The encryption key on the Organization page', () => {
  it.each([
    ['an admin who does not run the server', { ...operator, can_invite_organizations: false }],
    ['a member who is no admin', { ...operator, role: 'operator' }],
  ])('is not there for %s, and asks the server nothing', async (_who, user) => {
    status = () => answer({ replacing: true, stored: 3, waiting: 3, unreadable: [] });
    render(<OrgAdminPage user={user} />);
    await screen.findByRole('heading', { name: 'Organization' });
    expect(screen.queryByText('Encryption key')).toBeNull();
    expect(asked()).toBe(0);
  });

  it('is not there while there is nothing to do', async () => {
    status = () => answer({ replacing: false, stored: 3, waiting: 0, unreadable: [] });
    render(<OrgAdminPage user={operator} />);
    await nothingShown();
  });

  it('says to keep the previous key until nothing needs it, then that it can go', async () => {
    status = () => answer({ replacing: true, stored: 12, waiting: 5, unreadable: [] });
    render(<OrgAdminPage user={operator} />);
    const key = await card();
    expect(key.getByText('The key is being replaced.').closest('p')).toHaveTextContent('5 of 12 stored secrets still need the previous key.');
    expect(key.queryByText(/You can remove/)).toBeNull();

    status = () => answer({ replacing: true, stored: 12, waiting: 0, unreadable: [] });
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect((await key.findByText('The key is replaced.')).closest('p')).toHaveTextContent('You can remove ZELQORA_ENC_KEY_PREVIOUS');
    expect(key.queryByText('The key is being replaced.')).toBeNull();
    expect(key.queryByRole('alert')).toBeNull();
  });

  it('says what cannot be read after the key was changed without the previous one', async () => {
    status = () => answer({ replacing: false, stored: 4, waiting: 0, unreadable: [{ what: 'two-step sign-in', count: 1 }, { what: 'alert destinations', count: 2 }] });
    render(<OrgAdminPage user={operator} />);
    const key = await card();
    expect(key.getByRole('alert')).toHaveTextContent('3 stored secrets can’t be read with this server’s key: two-step sign-in (1), alert destinations (2).');
    expect(key.getByText(/If you still have the key they were saved with/)).toBeInTheDocument();
    expect(key.queryByText(/You can remove/)).toBeNull();
  });

  it('says when the state could not be loaded, and tries again', async () => {
    status = () => answer({ detail: 'down' }, 500);
    render(<OrgAdminPage user={operator} />);
    const key = await card();
    expect(key.getByRole('alert')).toHaveTextContent('Couldn\'t load the state of the encryption key');
    status = () => answer({ replacing: false, stored: 0, waiting: 0, unreadable: [] });
    fireEvent.click(key.getByRole('button', { name: 'Try again' }));
    await nothingShown(2);
  });
});
