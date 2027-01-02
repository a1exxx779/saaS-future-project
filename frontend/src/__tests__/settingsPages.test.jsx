// Settings in short pages (issue #243, Simple item 7): who gets which, and technical settings only once they are needed.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import CommandPalette from '../components/CommandPalette';
import PageTabs from '../components/PageTabs';
import AiPage from '../pages/AiPage';
import AlertsPage from '../pages/AlertsPage';
import DataPage from '../pages/DataPage';
import PeoplePage from '../pages/PeoplePage';
import PlanPage from '../pages/PlanPage';
import ServerPage from '../pages/ServerPage';
import SettingsPage from '../pages/SettingsPage';
import SignInPage from '../pages/SignInPage';

const person = (role, more) => ({ id: 'u-1', email: 'a@acme.test', role, org_id: 'org-acme', ...more });
const ADMIN = person('admin');
const RUNS_THE_SERVER = person('admin', { can_invite_organizations: true });
const answer = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));

const OIDC = { enabled: false, provider_name: 'OIDC SSO', issuer_url: '', client_id: '', default_role: 'viewer', auto_provision: true };
const SAML = {
  enabled: false, provider_name: 'SAML SSO', idp_entity_id: '', idp_sso_url: '', idp_certificates: '', certificates: [], allowed_domains: [],
  default_role: 'viewer', auto_provision: true, entity_id: 'https://app.test/saml', acs_url: 'https://app.test/saml/acs', sp_problem: null,
};
const TOKEN = { id: 't1', hint: 'wxyz', created_by: 'a@acme.test', creator_is_admin: true, created_at: '2026-12-24T09:00:00Z', last_used_at: null };
const SCIM = { base_url: 'https://app.test/scim', problem: null, sso_enabled: true, jit_enabled: false, default_role: 'viewer', max_tokens: 2, tokens: [] };
const GROUPS = { default_role: 'viewer', groups: [] };
const EXPIRED = { subject: 'CN=okta', sha256_fingerprint: 'AB:CD', not_valid_after: '2026-12-01T12:00:00Z', expired: true };

const serve = ({ oidc, saml, scim, groups, ...rest } = {}) => {
  const pages = {
    '/api/v1/org/security': { require_mfa: false }, '/api/v1/org/sso/oidc': { ...OIDC, ...oidc }, '/api/v1/org/sso/saml': { ...SAML, ...saml },
    '/api/v1/auth/mfa/status': { enabled: false }, '/api/v1/org/scim': { ...SCIM, ...scim }, '/api/v1/org/groups': { ...GROUPS, ...groups }, ...rest,
  };
  apiFetch.mockImplementation((url) => (pages[url] ? answer(pages[url]) : answer({ detail: 'busy' }, 503)));
};
const loaded = () => waitFor(() => expect(screen.queryByText(/^Loading/)).toBeNull());
const panel = (title) => within(screen.getByRole('heading', { name: title }).closest('section'));
const signIn = async (server) => {
  serve(server);
  render(<SignInPage user={ADMIN} triggerToast={vi.fn()} />);
  await loaded();
};

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe('who is offered which settings', () => {
  const EVERYBODY = ['Your account', 'Alerts', 'Your data'];
  const ADMINS = ['Your account', 'People', 'Sign-in', 'Alerts', 'AI and data sources', 'Plan', 'Your data'];
  const tabs = () => screen.getAllByRole('link').map((link) => link.textContent);

  it.each([
    ['a viewer', person('viewer'), EVERYBODY],
    ['an operator', person('operator'), EVERYBODY],
    ['nobody known yet', null, EVERYBODY],
    ['an admin', ADMIN, ADMINS],
    ['an admin who runs the server', RUNS_THE_SERVER, [...ADMINS, 'This server']],
    ['an operator with an address of the server’s people', person('operator', { can_invite_organizations: true }), EVERYBODY],
  ])('%s: the tabs and the command palette name the same pages', (_who, user, pages) => {
    render(<PageTabs activeTab="settings" setActiveTab={vi.fn()} user={user} />);
    expect(tabs()).toEqual(pages);
    cleanup();
    render(<CommandPalette open clusters={[]} user={user} onClose={vi.fn()} onOpenPage={vi.fn()} onOpenCluster={vi.fn()} actions={[]} />);
    const inSettings = screen.getAllByRole('option').map((option) => option.textContent).filter((text) => text.endsWith('Settings'));
    expect(inSettings).toEqual(pages.map((page) => `${page}Settings`));
  });

  it('keeps the tab of a page somebody opened by its address', () => {
    render(<PageTabs activeTab="plan" setActiveTab={vi.fn()} user={person('viewer')} />);
    expect(screen.getByRole('link', { name: 'Plan' })).toHaveAttribute('aria-current', 'page');
  });

  it.each([
    ['People', PeoplePage, 'viewer', /an admin of your organization/],
    ['Sign-in', SignInPage, 'operator', /an admin of your organization/],
    ['AI and data sources', AiPage, 'operator', /an admin of your organization/],
    ['Plan', PlanPage, 'viewer', /an admin of your organization/],
    ['This server', ServerPage, 'admin', /the people who run this server/],
  ])('%s says who may see it, and asks the server nothing', (title, Page, role, who) => {
    render(<Page user={person(role)} triggerToast={vi.fn()} />);
    expect(screen.getByRole('heading', { name: title })).toBeInTheDocument();
    expect(screen.getByText(who)).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
    expect(apiFetch).not.toHaveBeenCalled();
  });

  it('Your data has the rest for an admin only', () => {
    apiFetch.mockImplementation(() => answer({}, 503));
    render(<DataPage user={person('operator')} clusters={[{ cluster_id: 'c-1', name: 'a' }]} onRemoveAllClusters={vi.fn()} />);
    expect(screen.getByText(/Only an admin of your organization can download it, bring it back or delete it/)).toBeInTheDocument();
    expect(screen.getByText(/CPU and memory history older than 7 days/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
    expect(apiFetch).not.toHaveBeenCalled();
  });
});

describe('every setting says who may change it', () => {
  const ONLY = /Only (admins|you) can change this|You see this because you run this server/;
  it.each([
    ['Sign-in', <SignInPage key="s" user={ADMIN} />, 4],
    ['AI and data sources', <AiPage key="a" user={ADMIN} />, 2],
    ['Your account', <MemoryRouter key="m"><SettingsPage user={ADMIN} /></MemoryRouter>, 2],
    ['This server', <ServerPage key="v" user={RUNS_THE_SERVER} />, 2],
    ['People', <PeoplePage key="p" user={ADMIN} />, 2],
    ['Your data', <DataPage key="d" user={ADMIN} />, 1],
    ['Alerts', <AlertsPage key="l" user={ADMIN} clusters={[]} alertPersona="none" setAlertPersona={vi.fn()} handleSoundTest={vi.fn()} />, 2],
  ])('%s', async (_page, page, settings) => {
    serve();
    render(page);
    await loaded();
    expect(screen.getAllByText(ONLY).length).toBeGreaterThanOrEqual(settings);
  });
});

describe('sign-in through an identity provider', () => {
  it('says that all of it is off, and shows no technical field', async () => {
    await signIn();
    for (const [name, title] of [['OIDC', 'Single sign-on with OIDC'], ['SAML', 'Single sign-on with SAML'], ['SCIM', 'Automatic accounts (SCIM)']]) {
      expect(panel(title).getByText('Off')).toBeInTheDocument();
      expect(panel(title).getByRole('button', { name: `Set up ${name}` })).toHaveAttribute('aria-expanded', 'false');
    }
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('form')).toBeNull();
    expect(document.querySelector('.zq-form-warning')).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Groups and roles' })).toBeNull();
  });

  it('opens the settings of one, and closes them', async () => {
    await signIn();
    const oidc = panel('Single sign-on with OIDC');
    fireEvent.click(oidc.getByRole('button', { name: 'Set up OIDC' }));
    expect(oidc.getByRole('form', { name: 'OIDC settings' })).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'SAML settings' })).toBeNull();
    fireEvent.click(oidc.getByRole('button', { name: 'Close the OIDC settings' }));
    expect(oidc.queryByRole('form')).toBeNull();
  });

  it('says what is saved, not what is only ticked', async () => {
    await signIn();
    const oidc = panel('Single sign-on with OIDC');
    fireEvent.click(oidc.getByRole('button', { name: 'Set up OIDC' }));
    fireEvent.click(oidc.getByRole('checkbox', { name: 'Let members sign in with OIDC' }));
    expect(oidc.getByText('Off')).toBeInTheDocument();
    expect(oidc.getByText('Nobody signs in with it.')).toBeInTheDocument();
  });

  it('turns to On once that is saved', async () => {
    await signIn();
    const oidc = panel('Single sign-on with OIDC');
    fireEvent.click(oidc.getByRole('button', { name: 'Set up OIDC' }));
    fireEvent.click(oidc.getByRole('checkbox', { name: 'Let members sign in with OIDC' }));
    apiFetch.mockImplementation(() => answer({ ...OIDC, enabled: true, provider_name: 'Okta', issuer_url: 'https://acme.okta.com' }));
    fireEvent.click(oidc.getByRole('button', { name: 'Save OIDC settings' }));
    expect(await oidc.findByText('On')).toBeInTheDocument();
    expect(oidc.getByText('Members can sign in with Okta.')).toBeInTheDocument();
    expect(oidc.getByText('org-acme')).toBeInTheDocument(); // they are asked for it at sign-in
  });

  it('says that details are saved but nobody signs in with them', async () => {
    await signIn({ oidc: { issuer_url: 'https://acme.okta.com' }, saml: { idp_entity_id: 'exk1' } });
    for (const [name, title] of [['OIDC', 'Single sign-on with OIDC'], ['SAML', 'Single sign-on with SAML']]) {
      expect(panel(title).getByText('Off')).toBeInTheDocument();
      expect(panel(title).getByText(/The details are saved, but nobody can sign in with them until it is on/)).toBeInTheDocument();
      expect(panel(title).getByRole('button', { name: `Change the ${name} settings` })).toBeInTheDocument();
    }
  });

  it('shows an expired certificate without opening anything, unless one still works', async () => {
    const on = { enabled: true, provider_name: 'Okta', idp_entity_id: 'exk1' };
    await signIn({ saml: { ...on, certificates: [EXPIRED] } });
    expect(screen.getByText(/Its signing certificate expired on .*2026/)).toBeInTheDocument();
    expect(screen.queryByRole('form')).toBeNull();
    cleanup();
    await signIn({ saml: { ...on, certificates: [EXPIRED, { ...EXPIRED, sha256_fingerprint: 'EF', not_valid_after: '2030-01-01T00:00:00Z', expired: false }] } });
    expect(screen.queryByText(/Its signing certificate expired/)).toBeNull();
    cleanup();
    await signIn({ saml: { ...on, enabled: false, certificates: [EXPIRED] } });
    expect(screen.queryByText(/Its signing certificate expired/)).toBeNull(); // nobody signs in with it
  });

  it('shows what keeps SAML or SCIM from working without opening anything', async () => {
    const problem = 'The operator must set SAML_SP_BASE_URL first.';
    await signIn({
      saml: { enabled: true, entity_id: null, acs_url: null, sp_problem: problem },
      scim: { base_url: null, problem, tokens: [{ ...TOKEN, creator_is_admin: false }] },
    });
    expect(panel('Single sign-on with SAML').getByText(problem)).toBeInTheDocument();
    expect(panel('Automatic accounts (SCIM)').getByText(problem)).toBeInTheDocument();
    expect(panel('Automatic accounts (SCIM)').getByText(/token ending in wxyz is no longer an admin here/)).toBeInTheDocument();
    // Opened, it says so once, not twice.
    fireEvent.click(screen.getByRole('button', { name: 'Change the SAML settings' }));
    expect(panel('Single sign-on with SAML').getAllByText(problem)).toHaveLength(1);
  });

  it('keeps a new SCIM token in view when the settings are closed', async () => {
    await signIn();
    const scim = panel('Automatic accounts (SCIM)');
    fireEvent.click(scim.getByRole('button', { name: 'Set up SCIM' }));
    apiFetch.mockImplementation((url, init) => answer(init?.method === 'POST' ? { ...TOKEN, token: 'zq_scim_secret' } : { ...SCIM, tokens: [TOKEN] }));
    fireEvent.click(scim.getByRole('button', { name: 'Create a SCIM token' }));
    expect(await scim.findByText('zq_scim_secret')).toBeInTheDocument();
    fireEvent.click(await scim.findByRole('button', { name: 'Close the SCIM settings' }));
    expect(scim.getByText('zq_scim_secret')).toBeInTheDocument();
    expect(scim.getByText('On')).toBeInTheDocument();
  });

  it('says when the identity provider last came', async () => {
    await signIn({ scim: { tokens: [TOKEN] } });
    expect(screen.getByText('Your identity provider hasn’t used it yet.')).toBeInTheDocument();
    cleanup();
    await signIn({ scim: { tokens: [{ ...TOKEN, last_used_at: '2026-12-30T09:00:00Z' }, { ...TOKEN, id: 't2', hint: 'abcd' }] } });
    expect(screen.getByText(/Your identity provider last used it .*2026/)).toBeInTheDocument();
  });

  it.each([
    ['an identity provider has a token', { scim: { tokens: [TOKEN] } }, true],
    ['groups are left of an earlier one', { groups: { groups: [{ id: 'g1', name: 'Platform', members: 3, role: 'operator', updated_at: '2026-12-30T09:00:00Z' }] } }, true],
    ['nothing sends groups', {}, false],
  ])('has the roles from groups when %s: %s', async (_when, server, shown) => {
    await signIn(server);
    expect(screen.queryAllByRole('heading', { name: 'Groups and roles' })).toHaveLength(shown ? 1 : 0);
  });

  it('says so when the groups could not be loaded', async () => {
    serve();
    const pages = apiFetch.getMockImplementation();
    apiFetch.mockImplementation((url) => (url === '/api/v1/org/groups' ? answer({ detail: 'busy' }, 503) : pages(url)));
    render(<SignInPage user={ADMIN} />);
    expect((await screen.findByRole('alert')).textContent).toMatch(/groups: busy/);
  });
});

describe('AI and data sources', () => {
  const AI = { enabled: false, provider: 'groq', masked_api_key: 'gsk_abc...wxyz', model_name: 'm', auto_heal: true };
  const METRICS = { prometheus_enabled: false, loki_enabled: false, loki_url: 'https://loki.acme.test', query_window_minutes: 15, max_log_lines: 30 };
  const open = async () => {
    serve({ '/api/v1/settings/ai-config': AI, '/api/v1/settings/observability-context': METRICS });
    render(<AiPage user={ADMIN} triggerToast={vi.fn()} />);
    await loaded();
  };

  it('shows the fields of what is used, and no others', async () => {
    await open();
    expect(screen.queryByLabelText('API key')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Test the connection' })).toBeNull();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Use your own AI' }));
    expect(screen.getByLabelText('API key')).toHaveValue('gsk_abc...wxyz');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Use Loki' }));
    expect(screen.getByLabelText('Loki address')).toHaveValue('https://loki.acme.test');
    expect(screen.queryByLabelText('Prometheus address')).toBeNull();
  });

  it('can be turned off and saved without its fields, which are kept', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Save AI settings' }));
    await waitFor(() => expect(apiFetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(true));
    const [, init] = apiFetch.mock.calls.find(([, options]) => options?.method === 'POST');
    expect(JSON.parse(init.body)).toMatchObject({ enabled: false, provider: 'groq', api_key: null, model_name: 'm' });
  });
});

describe('Your account', () => {
  const show = (user) => {
    apiFetch.mockImplementation(() => answer({}, 503));
    render(<MemoryRouter><SettingsPage user={user} /></MemoryRouter>);
    return within(screen.getByRole('heading', { name: 'Set on other pages' }).closest('section')).getAllByRole('link').map((link) => link.getAttribute('href'));
  };

  it('says where the rest is set', () => {
    expect(show(person('viewer'))).toEqual(['/rules', '/gitops', '/costs', '/clusters']);
    expect(screen.getByText(/An admin of your organization decides your role/)).toBeInTheDocument();
    cleanup();
    expect(show(ADMIN)).toContain('/audit');
    expect(screen.queryByText(/An admin of your organization decides your role/)).toBeNull();
  });
});
