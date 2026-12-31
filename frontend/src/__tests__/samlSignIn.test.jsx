// v4 item 22, part C: SAML sign-in in the browser (the sign-in dialog, the callback and the admin settings).
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn(), apiClient: { settleStoredSession: vi.fn() } }));
vi.mock('../utils/audioFx', () => ({ soundFx: { playClick: vi.fn(), playHealSweep: vi.fn() } }));

import { apiFetch } from '../api/client';
import AuthModal from '../components/AuthModal';
import SamlSettingsCard from '../components/SamlSettingsCard';
import { useSession, SAML_CALLBACK_PATH } from '../hooks/useSession';
import { RETURN_TO_KEY } from '../api/returnTo';
import { newSamlChallenge, SAML_VERIFIER_KEY, takeSamlVerifier } from '../api/samlSignIn';

const jsonRes = (body, ok = true, status = ok ? 200 : 400) =>
  Promise.resolve({ ok, status, json: () => Promise.resolve(body), blob: () => Promise.resolve(new Blob(['<xml/>'])) });

const { btoa, crypto, TextEncoder } = globalThis;
const base64Url = (bytes) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

describe('the browser secret', () => {
  it('keeps a secret and sends only its SHA-256, once', async () => {
    const challenge = await newSamlChallenge();
    const verifier = sessionStorage.getItem(SAML_VERIFIER_KEY);
    expect(verifier).toMatch(/^[A-Za-z0-9_-]{43}$/);
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    expect(challenge).toBe(base64Url(digest));
    expect(takeSamlVerifier()).toBe(verifier);
    expect(takeSamlVerifier()).toBeNull();
  });
});

describe('the sign-in dialog', () => {
  let assign;
  beforeEach(() => {
    assign = vi.fn();
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, origin: 'http://localhost:3000', pathname: '/incidents', search: '?incident=inc-1', assign });
  });
  afterEach(() => vi.restoreAllMocks());

  const serve = (saml) =>
    apiFetch.mockImplementation((url) => {
      if (url.startsWith('/api/v1/auth/saml/providers')) return jsonRes(saml);
      if (url.startsWith('/api/v1/auth/oidc/providers')) return jsonRes({ org_id: 'org-acme', enabled: false });
      if (url === '/api/v1/auth/saml/start') return jsonRes({ redirect_url: 'https://idp.acme.test/sso?SAMLRequest=x' });
      return jsonRes({}, false);
    });

  const openSso = async () => {
    render(<AuthModal onClose={vi.fn()} onAuthSuccess={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Sign in with SSO/ }));
    fireEvent.change(screen.getByPlaceholderText('org-default'), { target: { value: 'org-acme' } });
  };

  it('offers SAML when the organization has it on, and starts at the identity provider', async () => {
    serve({ org_id: 'org-acme', enabled: true, provider_name: 'Acme Okta' });
    await openSso();
    const button = await screen.findByRole('button', { name: 'Continue with Acme Okta (SAML)' });
    expect(screen.getByText('SSO Ready: Acme Okta (SAML)')).toBeTruthy();
    // OIDC is off for this organization, so there is no OIDC button to fail.
    expect(screen.queryByRole('button', { name: /^Continue( with OIDC)?$/ })).toBeNull();
    fireEvent.click(button);
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://idp.acme.test/sso?SAMLRequest=x'));
    const [, opts] = apiFetch.mock.calls.find(([u]) => u === '/api/v1/auth/saml/start');
    const body = JSON.parse(opts.body);
    expect(body.org_id).toBe('org-acme');
    expect(body.return_origin).toBe('http://localhost:3000');
    const verifier = sessionStorage.getItem(SAML_VERIFIER_KEY);
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    expect(body.challenge).toBe(base64Url(digest));
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBe('/incidents?incident=inc-1');
  });

  it('keeps the page for OIDC too', async () => {
    apiFetch.mockImplementation((url) => {
      if (url.startsWith('/api/v1/auth/oidc/providers')) return jsonRes({ org_id: 'org-acme', enabled: true, provider_name: 'Acme Entra' });
      if (url === '/api/v1/auth/oidc/start') return jsonRes({ authorization_url: 'https://idp.acme.test/authorize' });
      return jsonRes({}, false);
    });
    await openSso();
    fireEvent.click(await screen.findByRole('button', { name: /^Continue/ }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://idp.acme.test/authorize'));
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBe('/incidents?incident=inc-1');
  });

  it('offers both when the organization has OIDC and SAML on', async () => {
    apiFetch.mockImplementation((url) => {
      if (url.startsWith('/api/v1/auth/saml/providers')) return jsonRes({ org_id: 'org-acme', enabled: true, provider_name: 'Acme Okta' });
      if (url.startsWith('/api/v1/auth/oidc/providers')) return jsonRes({ org_id: 'org-acme', enabled: true, provider_name: 'Acme Entra' });
      return jsonRes({}, false);
    });
    await openSso();
    expect(await screen.findByText('SSO Ready: Acme Entra (OIDC), Acme Okta (SAML)')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Continue with OIDC' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Continue with Acme Okta (SAML)' })).toBeTruthy();
  });

  it('offers no SAML button when it is off', async () => {
    serve({ org_id: 'org-acme', enabled: false, provider_name: null });
    await openSso();
    expect(await screen.findByText("SSO is not enabled yet for 'org-acme'")).toBeTruthy();
    expect(screen.queryByRole('button', { name: /\(SAML\)/ })).toBeNull();
  });
});

describe('the SAML callback', () => {
  const USER = { id: 'u1', email: 'dana@acme.test', role: 'operator', org_id: 'org-acme' };
  const renderAt = (entry, toast) =>
    renderHook(() => useSession(toast), {
      wrapper: ({ children }) => <MemoryRouter initialEntries={[entry]}>{children}</MemoryRouter>,
    });

  it('exchanges the code with the kept secret and signs in', async () => {
    sessionStorage.setItem(SAML_VERIFIER_KEY, 'v'.repeat(43));
    apiFetch.mockImplementation((url) =>
      url === '/api/v1/auth/saml/exchange'
        ? jsonRes({ access_token: 'saml-token', refresh_token: null, user: USER })
        : jsonRes(USER)
    );
    const toast = vi.fn();
    const { result } = renderAt({ pathname: SAML_CALLBACK_PATH, hash: '#code=code-1' }, toast);
    await waitFor(() => expect(result.current.token).toBe('saml-token'));
    const [, opts] = apiFetch.mock.calls.find(([u]) => u === '/api/v1/auth/saml/exchange');
    expect(JSON.parse(opts.body)).toEqual({ code: 'code-1', verifier: 'v'.repeat(43) });
    expect(localStorage.getItem('zelqora_token')).toBe('saml-token');
    expect(JSON.parse(localStorage.getItem('zelqora_user'))).toEqual(USER);
    expect(sessionStorage.getItem(SAML_VERIFIER_KEY)).toBeNull();
    expect(toast).toHaveBeenCalledWith('You are signed in as dana@acme.test.', 'success');
  });

  it('reports the reason the server gave and stores nothing', async () => {
    sessionStorage.setItem(SAML_VERIFIER_KEY, 'v'.repeat(43));
    const toast = vi.fn();
    renderAt({ pathname: SAML_CALLBACK_PATH, hash: '#error=The%20answer%20has%20expired.' }, toast);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('SAML sign-in failed: The answer has expired.', 'error'));
    expect(apiFetch).not.toHaveBeenCalledWith('/api/v1/auth/saml/exchange', expect.anything());
    expect(sessionStorage.getItem(SAML_VERIFIER_KEY)).toBeNull();
  });

  it('refuses a code without the secret from this tab', async () => {
    const toast = vi.fn();
    renderAt({ pathname: SAML_CALLBACK_PATH, hash: '#code=code-2' }, toast);
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringMatching(/started in another tab/), 'error'));
    expect(apiFetch).not.toHaveBeenCalledWith('/api/v1/auth/saml/exchange', expect.anything());
  });

  it('reports a refused exchange', async () => {
    sessionStorage.setItem(SAML_VERIFIER_KEY, 'v'.repeat(43));
    apiFetch.mockImplementation(() => jsonRes({ detail: 'The sign-in code was already used. Sign in again.' }, false));
    const toast = vi.fn();
    const { result } = renderAt({ pathname: SAML_CALLBACK_PATH, hash: '#code=code-3' }, toast);
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith('SAML sign-in failed: The sign-in code was already used. Sign in again.', 'error')
    );
    expect(result.current.token).toBeNull();
  });
});

describe('the SAML settings card', () => {
  const CONFIG = {
    org_id: 'org-acme',
    enabled: false,
    provider_name: 'SAML SSO',
    idp_entity_id: '',
    idp_sso_url: '',
    idp_certificates: '',
    certificates: [],
    allowed_domains: [],
    default_role: 'viewer',
    auto_provision: true,
    entity_id: 'https://app.zelqora.test/api/v1/auth/saml/org-acme',
    acs_url: 'https://app.zelqora.test/api/v1/auth/saml/org-acme/acs',
    sp_problem: null,
  };

  it('shows what to give the identity provider and saves its details', async () => {
    const saved = {
      ...CONFIG,
      enabled: true,
      provider_name: 'Acme Okta',
      idp_entity_id: 'http://www.okta.com/exk1',
      idp_sso_url: 'https://acme.okta.com/sso',
      idp_certificates: '-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n',
      certificates: [{ subject: 'CN=okta', sha256_fingerprint: 'AB:CD', not_valid_after: '2030-01-01T00:00:00+00:00', expired: false }],
      allowed_domains: ['acme.test'],
    };
    apiFetch.mockImplementation((url, opts) => (opts?.method === 'PUT' ? jsonRes(saved) : jsonRes(CONFIG)));
    const notify = vi.fn();
    render(<SamlSettingsCard orgId="org-acme" notify={notify} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up SAML' }));
    expect(screen.getByText(CONFIG.entity_id)).toBeTruthy();
    expect(screen.getByText(CONFIG.acs_url)).toBeTruthy();

    fireEvent.click(screen.getByLabelText('Let members sign in with SAML'));
    fireEvent.change(screen.getByLabelText('Name shown at sign-in'), { target: { value: 'Acme Okta' } });
    fireEvent.change(screen.getByLabelText('Identity provider’s entity ID (issuer)'), { target: { value: 'http://www.okta.com/exk1' } });
    fireEvent.change(screen.getByLabelText(/Identity provider’s sign-in address/), { target: { value: 'https://acme.okta.com/sso' } });
    fireEvent.change(screen.getByLabelText(/Signing certificate/), { target: { value: saved.idp_certificates } });
    fireEvent.change(screen.getByLabelText('Allowed domains (use commas)'), { target: { value: 'acme.test, ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save SAML settings' }));

    await waitFor(() => expect(notify).toHaveBeenCalledWith('SAML settings saved.', 'success'));
    const [, opts] = apiFetch.mock.calls.find(([, o]) => o?.method === 'PUT');
    expect(JSON.parse(opts.body)).toEqual({
      enabled: true,
      provider_name: 'Acme Okta',
      idp_entity_id: 'http://www.okta.com/exk1',
      idp_sso_url: 'https://acme.okta.com/sso',
      idp_certificates: saved.idp_certificates,
      allowed_domains: ['acme.test'],
      default_role: 'viewer',
      auto_provision: true,
    });
    expect(screen.getByText('SHA-256 AB:CD')).toBeTruthy();
  });

  it('shows why the settings were refused', async () => {
    apiFetch.mockImplementation((url, opts) =>
      opts?.method === 'PUT' ? jsonRes({ detail: 'A certificate could not be read.' }, false) : jsonRes(CONFIG)
    );
    const notify = vi.fn();
    render(<SamlSettingsCard orgId="org-acme" notify={notify} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up SAML' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save SAML settings' }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith('A certificate could not be read.', 'error'));
  });

  it('says when the server has no public address for SAML', async () => {
    apiFetch.mockImplementation(() =>
      jsonRes({ ...CONFIG, entity_id: null, acs_url: null, sp_problem: 'The operator must set SAML_SP_BASE_URL.' })
    );
    render(<SamlSettingsCard orgId="org-acme" notify={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up SAML' }));
    expect(screen.getByText('The operator must set SAML_SP_BASE_URL.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Download metadata/ })).toBeNull();
  });
});
