import React, { StrictMode } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import AuthModal from '../components/AuthModal';
import PeoplePage from '../pages/PeoplePage';
import { readEmailLink, useEmailLink } from '../hooks/useEmailLink';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';

const jsonRes = (body, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
const SESSION = { access_token: 'access', refresh_token: null, user: { id: 'u', email: 'ana@acme.test', role: 'admin' } };
const PASSWORD = 'Correct-Horse-31!';

/** Answers each path with its response (or list of responses, one per call). Returns the posted bodies per path. */
function serve(routes) {
  const posted = {};
  apiFetch.mockImplementation((url, init) => {
    if (init?.body) (posted[url] ||= []).push(JSON.parse(init.body));
    const answer = routes[url];
    if (Array.isArray(answer)) return answer.shift()();
    return answer ? answer() : jsonRes({});
  });
  return posted;
}

function openModal(props = {}) {
  const handlers = { onClose: vi.fn(), onAuthSuccess: vi.fn() };
  render(<AuthModal {...handlers} {...props} />);
  return handlers;
}

const fill = (label, value) => fireEvent.change(label, { target: { value } });

function signUp() {
  fireEvent.click(screen.getByRole('button', { name: 'Create an account' }));
  fill(screen.getByPlaceholderText('e.g. Alex Morgan'), 'Ana Pop');
  fill(screen.getByPlaceholderText('devops@company.com'), 'ana@acme.test');
  fill(screen.getByPlaceholderText('••••••••••••'), PASSWORD);
  fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
}

describe('Signing up with an address to confirm', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('asks to check the inbox, and signs nobody in', async () => {
    serve({ '/api/v1/auth/register': () => jsonRes({ email_confirmation_required: true, access_token: null }) });
    const { onAuthSuccess, onClose } = openModal();
    signUp();
    expect(await screen.findByRole('dialog', { name: 'Check your email' })).toBeInTheDocument();
    expect(screen.getByText('ana@acme.test')).toBeInTheDocument();
    expect(onAuthSuccess).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(localStorage.getItem('zelqora_token')).toBeNull();
  });

  it('sends the email again, and says when it could not', async () => {
    const sent = () => jsonRes({ email_confirmation_required: true });
    const posted = serve({ '/api/v1/auth/register': [sent, sent, () => jsonRes({ detail: 'Several emails were sent.' }, 429)] });
    openModal();
    signUp();
    fireEvent.click(await screen.findByRole('button', { name: 'Send again' }));
    expect(await screen.findByText('Sent again.')).toBeInTheDocument();
    expect(posted['/api/v1/auth/register'][1]).toEqual(posted['/api/v1/auth/register'][0]);

    fireEvent.click(screen.getByRole('button', { name: 'Send again' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Several emails were sent.');
    expect(screen.queryByText('Sent again.')).toBeNull();
  });

  it('goes back to the form to change the address', async () => {
    serve({ '/api/v1/auth/register': () => jsonRes({ email_confirmation_required: true }) });
    openModal();
    signUp();
    fireEvent.click(await screen.findByRole('button', { name: 'Change address' }));
    expect(screen.getByPlaceholderText('devops@company.com')).toHaveValue('ana@acme.test');
    expect(screen.getByRole('button', { name: 'Create account' })).toBeInTheDocument();
  });
});

describe('Opening the confirmation link', () => {
  const emailLink = { kind: 'confirm', token: 'zq_confirm_x' };

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('signs in with the link and the password', async () => {
    const posted = serve({ '/api/v1/auth/register/confirm': () => jsonRes(SESSION) });
    const { onAuthSuccess } = openModal({ emailLink });
    fill(screen.getByLabelText('Password'), PASSWORD);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and sign in' }));
    await waitFor(() => expect(onAuthSuccess).toHaveBeenCalledWith(SESSION.user, 'access'));
    expect(posted['/api/v1/auth/register/confirm']).toEqual([{ token: 'zq_confirm_x', password: PASSWORD }]);
  });

  it('keeps the step after a wrong password, and leads to sign-in when the link is used up', async () => {
    serve({ '/api/v1/auth/register/confirm': () => jsonRes({ detail: 'This confirmation link has expired or was already used.' }, 400) });
    const { onAuthSuccess } = openModal({ emailLink });
    fill(screen.getByLabelText('Password'), 'wrong');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already used');
    expect(onAuthSuccess).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Back to sign in' }));
    expect(screen.getByRole('dialog', { name: 'Sign in to ZELQORA' })).toBeInTheDocument();
  });

  it('goes on to the MFA step an organization requires', async () => {
    serve({ '/api/v1/auth/register/confirm': () => jsonRes({ mfa_enrollment_required: true, mfa_token: 'mfa' }) });
    openModal({ emailLink });
    fill(screen.getByLabelText('Password'), PASSWORD);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and sign in' }));
    expect(await screen.findByRole('dialog', { name: 'Set up two-factor authentication' })).toBeInTheDocument();
  });
});

describe('Opening an emailed invite', () => {
  it('starts at sign-up with the address and the token filled in', async () => {
    const posted = serve({ '/api/v1/auth/register': () => jsonRes(SESSION) });
    const { onAuthSuccess } = openModal({ emailLink: { kind: 'invite', token: 'zq_inv_mail', email: 'ana@acme.test' } });
    expect(screen.getByText(/You were invited to an organization/)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/zq_inv_/)).toBeNull();
    fill(screen.getByPlaceholderText('e.g. Alex Morgan'), 'Ana Pop');
    fill(screen.getByPlaceholderText('••••••••••••'), PASSWORD);
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
    await waitFor(() => expect(onAuthSuccess).toHaveBeenCalled());
    expect(posted['/api/v1/auth/register'][0]).toMatchObject({ email: 'ana@acme.test', invite_token: 'zq_inv_mail' });
  });
});

describe('A forgotten password', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('asks for the address and says only that an email may be on its way', async () => {
    const posted = serve({ '/api/v1/auth/password/forgot': () => jsonRes({ message: 'ok' }, 202) });
    openModal();
    fill(screen.getByPlaceholderText('devops@company.com'), 'ana@acme.test');
    fireEvent.click(screen.getByRole('button', { name: 'Forgot password?' }));
    expect(screen.getByLabelText('Email address')).toHaveValue('ana@acme.test');
    fireEvent.click(screen.getByRole('button', { name: 'Send link' }));
    const sent = await screen.findByRole('dialog', { name: 'Check your email' });
    expect(sent).toHaveTextContent('If ana@acme.test has an account, an email is on its way');
    expect(posted['/api/v1/auth/password/forgot']).toEqual([{ email: 'ana@acme.test' }]);
    fireEvent.click(screen.getByRole('button', { name: 'Back to sign in' }));
    expect(screen.getByRole('dialog', { name: 'Sign in to ZELQORA' })).toBeInTheDocument();
  });

  it('shows why the server cannot send a link', async () => {
    serve({ '/api/v1/auth/password/forgot': () => jsonRes({ detail: "This server can't send email." }, 503) });
    openModal();
    fireEvent.click(screen.getByRole('button', { name: 'Forgot password?' }));
    fill(screen.getByLabelText('Email address'), 'ana@acme.test');
    fireEvent.click(screen.getByRole('button', { name: 'Send link' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("can't send email");
  });

  it('is not offered while signing up', () => {
    serve({});
    openModal();
    fireEvent.click(screen.getByRole('button', { name: 'Create an account' }));
    expect(screen.queryByRole('button', { name: 'Forgot password?' })).toBeNull();
  });

  it('chooses a new password with the link, then asks to sign in with it', async () => {
    const answers = [() => jsonRes({ detail: 'This password is too common.' }, 422), () => jsonRes({ email: 'ana@acme.test' })];
    const posted = serve({ '/api/v1/auth/password/reset': answers });
    const { onAuthSuccess, onClose } = openModal({ emailLink: { kind: 'reset', token: 'reset-token' } });
    fill(screen.getByLabelText('New password'), 'password1234');
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('too common');

    fill(screen.getByLabelText('New password'), PASSWORD);
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText(/Your password was changed. Sign in with the new one/)).toBeInTheDocument();
    expect(posted['/api/v1/auth/password/reset'][1]).toEqual({ token: 'reset-token', password: PASSWORD });
    expect(screen.getByPlaceholderText('devops@company.com')).toHaveValue('ana@acme.test');
    expect(screen.getByPlaceholderText('••••••••••••')).toHaveValue('');
    expect(onAuthSuccess).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe('useEmailLink', () => {
  function Probe({ onOpened }) {
    const { emailLink, clearEmailLink } = useEmailLink(onOpened);
    const { pathname, hash } = useLocation();
    return (
      <>
        <output>{JSON.stringify({ emailLink, address: pathname + hash })}</output>
        <button type="button" onClick={clearEmailLink}>done</button>
      </>
    );
  }

  const open = (address) => {
    const onOpened = vi.fn();
    render(
      <StrictMode>
        <MemoryRouter initialEntries={[address]}>
          <Probe onOpened={onOpened} />
        </MemoryRouter>
      </StrictMode>
    );
    return { onOpened, seen: () => JSON.parse(screen.getByRole('status').textContent) };
  };

  it('takes the token out of the address bar', () => {
    const { onOpened, seen } = open('/auth/invite#token=t%2B1&email=ana%2Bx%40acme.test');
    expect(seen()).toEqual({ emailLink: { kind: 'invite', token: 't+1', email: 'ana+x@acme.test', newOrg: false }, address: '/' });
    expect(onOpened).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'done' }));
    expect(seen().emailLink).toBeNull();
  });

  it('knows an invite to start an organization of their own', () => {
    expect(readEmailLink('/auth/invite', '#token=t&email=ana%40acme.test&new_org=1')).toEqual({ kind: 'invite', token: 't', email: 'ana@acme.test', newOrg: true });
    openModal({ emailLink: { kind: 'invite', token: 't', email: 'ana@acme.test', newOrg: true } });
    expect(screen.getByText(/You were invited to start your own organization on ZELQORA/)).toBeInTheDocument();
    expect(screen.queryByText(/to join it/)).toBeNull();
  });

  it('opens nothing without a token or on another page', () => {
    const { onOpened, seen } = open('/auth/confirm');
    expect(seen()).toEqual({ emailLink: null, address: '/' });
    expect(onOpened).not.toHaveBeenCalled();
    expect(readEmailLink('/clusters', '#token=x')).toBeNull();
    expect(readEmailLink('/auth/confirm', '#token=x')).toEqual({ kind: 'confirm', token: 'x' });
    expect(readEmailLink('/auth/reset', '#token=x')).toEqual({ kind: 'reset', token: 'x' });
  });
});

describe('Inviting somebody on the People page', () => {
  it.each([
    [{ emailed: true, email_problem: null }, /Invite emailed to ana@acme.test. You don't need to send them this token/],
    [{ emailed: false, email_problem: "The email couldn't be sent." }, /couldn't be sent. Send ana@acme.test this token yourself/],
    [{ emailed: false, email_problem: null }, /Send this token to the person you are inviting/],
  ])('says whether the invite was emailed: %o', async (delivery, text) => {
    apiFetch.mockImplementation((url, init) =>
      init?.method === 'POST' ? jsonRes({ invite_token: 'zq_inv_shown', email: 'ana@acme.test', ...delivery }) : jsonRes({}, 404)
    );
    render(<PeoplePage user={{ id: 'u', role: 'admin', org_id: 'org-a', email: 'boss@acme.test' }} triggerToast={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create invite' }));
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByText('zq_inv_shown')).toBeInTheDocument();
  });
});
