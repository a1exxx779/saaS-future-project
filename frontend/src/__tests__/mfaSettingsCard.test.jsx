// v4 item 16, part C: two-factor settings: what each account state offers, turning MFA off, new recovery codes.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

vi.mock('../components/MfaEnrollment', async (importOriginal) => ({
  ...(await importOriginal()),
  default: ({ onDone, onCancel }) => (
    <div>
      <p>Enrollment step</p>
      <button type="button" onClick={() => onDone({})}>Finish enrollment</button>
      <button type="button" onClick={onCancel}>Cancel enrollment</button>
    </div>
  ),
}));

import MfaSettingsCard from '../components/MfaSettingsCard';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const STATUS = { enabled: false, pending_setup: false, recovery_codes_remaining: 0, org_requires_mfa: false, sso_account: false };
const ENABLED = { ...STATUS, enabled: true, recovery_codes_remaining: 8 };

let statuses;
let fetchImpl;
function serve(responses = {}) {
  fetchImpl = vi.fn(async (url, init = {}) => {
    if (url === '/api/v1/auth/mfa/status') return json(statuses.length > 1 ? statuses.shift() : statuses[0]);
    const r = responses[`${init.method || 'GET'} ${url}`];
    return r ? r.clone() : json({ detail: 'unexpected' }, 500);
  });
  vi.stubGlobal('fetch', fetchImpl);
}
const bodyOf = (url) => JSON.parse(fetchImpl.mock.calls.find(([u]) => u === url)[1].body);
const statusLoads = () => fetchImpl.mock.calls.filter(([u]) => u === '/api/v1/auth/mfa/status').length;

describe('MfaSettingsCard', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it('says neither on nor off until the status is known, and why when it cannot be loaded', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    render(<MfaSettingsCard />);
    expect(screen.getByText('Loading…')).toBeInTheDocument();
    expect(await screen.findByRole('alert')).toHaveTextContent(/Couldn't load whether it is on: /);
    expect(screen.queryByText(/^(On|Off)$/)).toBeNull();
    statuses = [ENABLED];
    serve();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('On')).toBeInTheDocument();
  });

  it('offers set-up when off, and reports it on after enrolling', async () => {
    statuses = [STATUS, ENABLED];
    serve();
    const toast = vi.fn();
    render(<MfaSettingsCard triggerToast={toast} />);
    expect(await screen.findByText('Off')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Turn off' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /Set up two-factor authentication/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Finish enrollment' }));
    expect(toast).toHaveBeenCalledWith('Two-factor authentication is on.', 'success');
    expect(await screen.findByText('On')).toBeInTheDocument();
    expect(screen.getByText(/Recovery codes left: 8\./)).toBeInTheDocument();
  });

  it('goes back to the buttons when enrollment is cancelled', async () => {
    statuses = [STATUS];
    serve();
    render(<MfaSettingsCard />);
    fireEvent.click(await screen.findByRole('button', { name: /Set up two-factor authentication/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel enrollment' }));
    expect(screen.queryByText('Enrollment step')).toBeNull();
    expect(screen.getByRole('button', { name: /Set up two-factor authentication/ })).toBeInTheDocument();
  });

  it('tells an SSO user that their identity provider handles it, and offers nothing', async () => {
    statuses = [{ ...STATUS, sso_account: true }];
    serve();
    render(<MfaSettingsCard />);
    expect(await screen.findByText(/handled by your identity provider/)).toBeInTheDocument();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('does not offer to turn it off when the organization requires it', async () => {
    statuses = [{ ...ENABLED, org_requires_mfa: true }];
    serve();
    render(<MfaSettingsCard />);
    expect(await screen.findByText(/Your organization requires it\./)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /New recovery codes/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Turn off' })).toBeNull();
  });

  it('turns MFA off with the password and a trimmed code', async () => {
    statuses = [ENABLED, STATUS];
    serve({ 'POST /api/v1/auth/mfa/disable': json({ status: 'disabled' }) });
    const toast = vi.fn();
    render(<MfaSettingsCard triggerToast={toast} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'hunter2-long-password' } });
    fireEvent.change(screen.getByLabelText('Current authenticator code'), { target: { value: ' 123456 ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Turn it off' }));

    await waitFor(() => expect(toast).toHaveBeenCalledWith('Two-factor authentication is off.', 'warning'));
    expect(bodyOf('/api/v1/auth/mfa/disable')).toEqual({ password: 'hunter2-long-password', code: '123456' });
    expect(await screen.findByText('Off')).toBeInTheDocument();
    expect(statusLoads()).toBe(2);
  });

  it('shows why turning it off was refused, and keeps the form', async () => {
    statuses = [ENABLED];
    serve({ 'POST /api/v1/auth/mfa/disable': json({ detail: 'Invalid authentication code.' }, 400) });
    const toast = vi.fn();
    render(<MfaSettingsCard triggerToast={toast} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'pw' } });
    fireEvent.change(screen.getByLabelText('Current authenticator code'), { target: { value: '000000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Turn it off' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid authentication code.');
    expect(screen.getByLabelText('Password')).toHaveValue('pw');
    expect(toast).not.toHaveBeenCalled();
  });

  it('shows validation errors from the server as one sentence', async () => {
    statuses = [ENABLED];
    serve({ 'POST /api/v1/auth/mfa/recovery-codes': json({ detail: [{ msg: 'Value error, Code must be 6 digits.' }] }, 422) });
    render(<MfaSettingsCard />);
    fireEvent.click(await screen.findByRole('button', { name: /New recovery codes/ }));
    fireEvent.change(screen.getByLabelText('Current authenticator code'), { target: { value: '12' } });
    fireEvent.click(screen.getByRole('button', { name: 'Generate new codes' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Code must be 6 digits.');
  });

  it('shows new recovery codes once, without asking for the password, until the user has saved them', async () => {
    statuses = [ENABLED, { ...ENABLED, recovery_codes_remaining: 10 }];
    serve({ 'POST /api/v1/auth/mfa/recovery-codes': json({ recovery_codes: ['aaaa-1111', 'bbbb-2222'] }) });
    render(<MfaSettingsCard />);
    fireEvent.click(await screen.findByRole('button', { name: /New recovery codes/ }));
    expect(screen.queryByLabelText('Password')).toBeNull();
    fireEvent.change(screen.getByLabelText('Current authenticator code'), { target: { value: '654321' } });
    fireEvent.click(screen.getByRole('button', { name: 'Generate new codes' }));

    expect(await screen.findByText(/aaaa-1111\s+bbbb-2222/)).toBeInTheDocument();
    expect(bodyOf('/api/v1/auth/mfa/recovery-codes')).toEqual({ code: '654321' });
    fireEvent.click(screen.getByRole('button', { name: 'I saved them' }));
    expect(screen.queryByText(/aaaa-1111/)).toBeNull();
  });

  it('clears what was typed when the form is cancelled', async () => {
    statuses = [ENABLED];
    serve();
    render(<MfaSettingsCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'typed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    expect(screen.getByLabelText('Password')).toHaveValue('');
  });
});
