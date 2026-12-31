// @ts-check
// Audit v4 item 16, part B: every page and the main dialogs pass axe's WCAG 2.1 A and AA checks.
// A failure lists each rule with the elements it found, so the fix can start from the report.
const { test, expect } = require('./visitor');
const AxeBuilder = require('@axe-core/playwright').default;

const API = 'http://127.0.0.1:8000';
const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

const credentials = { email: 'e2e-access@zelqora.io', password: 'ZelqoraE2EPassword2026!' };
let token = '';
let user = '';

test.beforeAll(async ({ request }) => {
  // Its own account, so the cluster below doesn't change what the other specs see.
  const { email, password } = credentials;
  await request.post(`${API}/api/v1/auth/register`, { data: { email, password, full_name: 'E2E Accessibility' } });
  const login = await request.post(`${API}/api/v1/auth/login`, { data: { email, password } });
  expect(login.status()).toBe(200);
  const data = await login.json();
  token = data.access_token;
  user = JSON.stringify(data.user);

  // One agent cluster with a failing pod, so cluster cards, the detail dialog and the incident views have content.
  const headers = { Authorization: `Bearer ${token}` };
  const existing = await (await request.get(`${API}/api/v1/clusters`, { headers })).json();
  if (!JSON.stringify(existing).includes('Accessibility Check Cluster')) {
    const reg = await request.post(`${API}/api/v1/clusters`, {
      headers,
      data: { name: 'Accessibility Check Cluster', is_mock: false, connection_mode: 'agent-push', kubeconfig_content: 'agent-push' },
    });
    expect(reg.status()).toBe(200);
    const { cluster_id: clusterId, agent_token: agentToken } = await reg.json();
    const push = await request.post(`${API}/api/v1/telemetry/push`, {
      headers: { 'X-Zelqora-Agent-Token': agentToken },
      data: {
        cluster_name: 'Accessibility Check Cluster',
        cluster_id: clusterId,
        overall_status: 'Warning',
        total_nodes: 2,
        ready_nodes: 2,
        total_pods: 8,
        problematic_pods_count: 1,
        nodes: [{ name: 'node-01', status: 'Ready', role: 'worker', cpu_capacity: '4', memory_capacity: '16Gi', kubelet_version: 'v1.30.0' }],
        issues: [{ pod_name: 'checkout-6d9f7c8b5-q2w4e', namespace: 'shop', status: 'CrashLoopBackOff', restart_count: 9, message: 'Back-off restarting failed container' }],
        namespaces: [{ namespace: 'shop', pod_count: 8, cpu_request_cores: 2.0, memory_request_mb: 4096.0, cpu_usage_cores: 1.1, memory_usage_mb: 2048.0 }],
        deployments: [{ name: 'checkout', namespace: 'shop', replicas: 1, ready_replicas: 0, strategy: 'RollingUpdate' }],
        pushed_at: new Date().toISOString(),
      },
    });
    expect(push.ok()).toBeTruthy();
  }
});

test.beforeEach(async ({ page }) => {
  await page.addInitScript(({ t, u }) => {
    localStorage.setItem('zelqora_hide_splash', 'true');
    localStorage.setItem('zelqora_audio_muted', 'true');
    localStorage.setItem('zelqora_token', t);
    localStorage.setItem('zelqora_user', u);
  }, { t: token, u: user });
});

/** Runs axe on the page (or one part of it) and fails with a readable list of what it found. */
async function expectNoViolations(page, include) {
  let builder = new AxeBuilder({ page }).withTags(WCAG);
  if (include) builder = builder.include(include);
  const { violations } = await builder.analyze();
  const report = violations.map((v) =>
    `${v.id} (${v.impact}): ${v.help}\n${v.nodes.slice(0, 12).map((n) => `    ${n.target.join(' ')}  ${(n.any[0] || n.all[0] || n.none[0])?.message ?? ''}`).join('\n')}`);
  expect(report, report.join('\n')).toEqual([]);
}

const ROUTES = ['/', '/showcase', '/clusters', '/gitops', '/costs', '/reports', '/incidents', '/pods', '/nodes', '/namespaces',
  '/resources', '/alerts', '/faq', '/audit', '/organization', '/sign-in', '/ai', '/plan', '/data', '/server', '/approvals', '/rules', '/runbooks', '/settings'];

test.describe('accessibility (axe, WCAG 2.1 AA)', () => {
  for (const route of ROUTES) {
    test(`page ${route}`, async ({ page }) => {
      await page.goto(route);
      await expect(page.locator('.header-title')).toBeVisible();
      await page.waitForLoadState('networkidle');
      await expectNoViolations(page);
    });
  }

  const ACCOUNT = /: account and tools$/;
  const DIALOGS = [
    { name: 'command palette', button: 'Go to a page or cluster Ctrl K' },
    { name: 'Terminal', button: ACCOUNT, item: 'Terminal' },
    { name: 'Security', button: ACCOUNT, item: 'Security checks' },
    { name: 'Setup guide', from: '/faq', button: 'Setup guide' },
    { name: 'Product tour', from: '/faq', button: 'Product tour' },
    { name: 'Keyboard shortcuts', from: '/faq', button: 'Keyboard shortcuts' },
  ];
  for (const { name, from = '/', button, item } of DIALOGS) {
    test(`dialog: ${name}`, async ({ page }) => {
      await page.goto(from);
      await page.waitForLoadState('networkidle');
      await page.getByRole('button', { name: button, exact: true }).click();
      if (item) {
        await expectNoViolations(page, '.header-account');
        await page.getByRole('menuitem', { name: item }).click();
      }
      const dialog = page.getByRole('dialog').first();
      await expect(dialog).toBeVisible();
      await page.waitForLoadState('networkidle');
      await expectNoViolations(page, '[role="dialog"]');
    });
  }

  test('the Overview says first that something needs you, and opens it from the keyboard', async ({ page }) => {
    await page.goto('/');
    const attention = page.getByRole('region', { name: /problems? needs? you$/ });
    const problem = attention.getByRole('link', { name: 'Keeps crashing', exact: true });
    await expect(problem).toBeVisible();
    await expect(attention).toContainText('CrashLoopBackOff');
    await expect(attention).toContainText('shop/checkout-6d9f7c8b5-q2w4e on Accessibility Check Cluster');
    const top = async (locator) => (await locator.boundingBox())?.y ?? 0;
    expect(await top(attention)).toBeLessThan(await top(page.getByRole('region', { name: 'Clusters' })));
    await problem.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/incidents\?incident=/);
    await page.goBack();
    // The one main button opens the same: it is the first in the list.
    const main = page.getByRole('main').locator('.btn-primary');
    await expect(main).toHaveCount(1);
    expect((await main.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    await main.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/incidents\?incident=/);
  });

  test('the forms of Runbooks, Alerts and Audit Log fit a 320 px phone with long names', async ({ page }) => {
    const long = 'production-eu-central-1-'.repeat(4);
    await page.route('**/api/v1/integrations/configs', (route) => (route.request().method() === 'POST'
      ? route.fulfill({ json: { id: 'intg-e2e', provider: 'slack', name: long, webhook_token: 'not-a-real-token-'.repeat(5), has_signing_secret: true, is_active: true } })
      : route.fulfill({ json: { configs: [{ id: 'intg-e2e', provider: 'slack', name: long, has_signing_secret: true, is_active: true, last_used_at: null }] } })));
    await page.setViewportSize({ width: 320, height: 640 });
    const check = async () => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      await expectNoViolations(page);
    };

    await page.goto('/runbooks');
    await page.getByRole('button', { name: 'New runbook' }).click();
    await expect(page.getByLabel('Name', { exact: true })).toBeFocused();
    await check();

    await page.goto('/alerts');
    await page.getByRole('button', { name: 'Add destination' }).click();
    await page.getByRole('button', { name: `Revoke ${long}` }).click();
    await expect(page.getByRole('button', { name: `Confirm revoke ${long}` })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Cancel', description: /can’t reach ZELQORA any more/ })).toBeFocused();
    await page.getByRole('button', { name: 'Add a tool' }).click();
    const form = page.getByRole('form', { name: 'New token for a tool' });
    await form.getByLabel('Tool').selectOption('slack');
    await form.getByLabel('Name').fill(long);
    await form.getByLabel('Signing secret').fill('not-a-real-secret');
    await check();
    await form.getByRole('button', { name: 'Create token' }).click();
    await expect(page.getByTestId('issued-integration-token')).toBeVisible();
    await check();

    await page.goto('/audit');
    await expect(page.getByText('Nothing was changed or removed')).toBeVisible();
    await page.getByRole('button', { name: 'Add export' }).click();
    await check();
  });

  test('the pages of Settings and Help fit a 320 px phone with long names', async ({ page }) => {
    const long = 'production-eu-central-1-'.repeat(4);
    const email = `${'firstname-lastname-'.repeat(3)}@platform.example-company.com`;
    const issuer = `https://login.example.com/${long}/v2.0`;
    const ANSWERS = {
      '**/api/v1/org/members': { members: [{ id: 'm-e2e', email, full_name: long, role: 'operator', is_active: true, mfa_enabled: true }] },
      '**/api/v1/org/sso/oidc': { enabled: true, provider_name: long, issuer_url: issuer, client_id: long, masked_client_secret: 'abcd...wxyz', allowed_domains: ['example-company.com'], default_role: 'viewer', auto_provision: true },
      '**/api/v1/org/sso/oidc/verify': { valid: true, issuer, jwks_uri: `${issuer}/keys` },
      '**/api/v1/org/sso/saml': {
        enabled: true, provider_name: long, idp_entity_id: issuer, idp_sso_url: issuer, idp_certificates: '', entity_id: `${issuer}/saml`, acs_url: `${issuer}/acs`, sp_problem: null, allowed_domains: [], default_role: 'viewer', auto_provision: true,
        certificates: [{ subject: `CN=${long}`, sha256_fingerprint: 'AB:'.repeat(32), not_valid_after: '2026-12-01T00:00:00Z', expired: true }],
      },
      '**/api/v1/org/scim': { base_url: `${issuer}/scim`, problem: null, sso_enabled: true, jit_enabled: true, default_role: 'viewer', max_tokens: 2, tokens: [{ id: 't-e2e', hint: 'wxyz', created_by: email, creator_is_admin: false, created_at: '2026-12-01T00:00:00Z', last_used_at: null }] },
      '**/api/v1/settings/ai-config': { enabled: true, auto_heal: true, provider: 'openai_compatible', base_url: issuer, masked_api_key: 'sk-a...wxyz', model_name: long },
      '**/api/v1/settings/observability-context': { prometheus_enabled: true, prometheus_url: issuer, masked_prometheus_token: 'abcd...wxyz', loki_enabled: true, loki_url: issuer, query_window_minutes: 15, max_log_lines: 30 },
      '**/api/v1/settings/observability-context/verify': { prometheus: { reachable: true, message: 'ok' }, loki: { reachable: false, message: `No answer from ${issuer}` } },
    };
    for (const [url, json] of Object.entries(ANSWERS)) await page.route(url, (route) => route.fulfill({ json }));
    await page.route('**/api/v1/org/invites', (route) => route.fulfill({
      json: route.request().method() === 'POST' ? { invite_token: 'zq_inv_not-a-real-token-'.repeat(3), email, emailed: false, email_problem: null }
        : { invites: [{ id: 'i-e2e', email, role: 'viewer', created_by: email, expires_at: '2026-12-01T00:00:00Z' }] },
    }));
    // Somebody who runs the server also invites new customers.
    await page.route('**/api/v1/auth/me', async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), can_invite_organizations: true } });
    });
    const customer = { id: 'n-e2e', email, org_name: long.slice(0, 100), created_by: email, expires_at: '2999-01-01T00:00:00Z', used_at: null };
    await page.route('**/api/v1/operator/organization-invites', (route) => route.fulfill({
      json: route.request().method() === 'POST' ? { ...customer, invite_token: 'zq_inv_not-a-real-token-'.repeat(3), emailed: true, email_problem: null } : { invites: [customer] },
    }));
    await page.route('**/api/v1/operator/server-alerts', (route) => route.fulfill({ json: { emails: [email, `${'x'.repeat(60)}@customer.example`], can_send: true } }));
    await page.setViewportSize({ width: 320, height: 640 });
    const check = async () => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      expect(await page.evaluate(() => [...document.querySelectorAll('.main-content *')]
        .filter((el) => !el.closest('svg, option, pre') && el.getBoundingClientRect().right > window.innerWidth + 1).map((el) => el.className))).toEqual([]);
      await expectNoViolations(page);
    };

    await page.goto('/organization');
    await page.getByRole('button', { name: `Remove ${long}` }).click();
    await expect(page.getByRole('button', { name: 'Cancel' })).toBeFocused();
    await page.getByRole('button', { name: 'Create invite' }).click();
    await expect(page.getByTestId('invite-token')).toBeVisible();
    await expect(page.getByText('Expired')).toBeVisible();
    await check();

    await page.goto('/server');
    await expect(page.getByRole('button', { name: 'Send a test email' })).toBeVisible();
    await page.getByLabel('Their email address').fill('ana@customer.example');
    await page.getByLabel('Name of their organization').fill('Customer Ltd');
    await page.getByRole('button', { name: 'Invite customer' }).click();
    await expect(page.getByTestId('customer-invite-token')).toBeVisible();
    await check();

    await page.goto('/sign-in');
    await expect(page.getByText(/^Its signing certificate expired/)).toBeVisible();
    await check(); // as it opens: on, and what is wrong
    for (const name of ['OIDC', 'SAML', 'SCIM']) await page.getByRole('button', { name: `Change the ${name} settings` }).click();
    await page.getByRole('button', { name: 'Test the provider' }).click();
    await expect(page.getByText(/^The provider answers/)).toBeVisible();
    await check();

    await page.goto('/settings');
    await page.getByRole('button', { name: 'Change password' }).click();
    await check();

    await page.goto('/ai');
    await page.getByRole('button', { name: 'Test the connection' }).click();
    await expect(page.getByText('Prometheus answers.')).toBeVisible();
    await expect(page.getByText(/^Loki doesn/)).toBeVisible();
    await check();

    await page.goto('/faq');
    const search = page.getByRole('combobox', { name: 'Search the FAQ' });
    await search.fill('secret');
    await check();
    await search.press('ArrowDown');
    await search.press('Enter');
    await expect(page.locator('.zq-faq-card button:focus')).toBeInViewport();
    await check();
  });

  test('the 3D view has a list with the same content, by keyboard and on a 320 px phone', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto('/showcase');
    await expect(page.locator('.zq-map-stage canvas')).toBeVisible();
    const tooWide = () => page.evaluate(() => [...document.querySelectorAll('.main-content *')]
      .filter((el) => !el.closest('.zq-map-labels') && el.getBoundingClientRect().right > window.innerWidth).map((el) => el.className));
    expect(await tooWide()).toEqual([]);
    await expectNoViolations(page);
    await page.getByRole('button', { name: 'List', exact: true }).focus();
    await page.keyboard.press('Enter');
    await page.getByRole('button', { name: 'Open Accessibility Check Cluster' }).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading', { name: 'Accessibility Check Cluster' })).toBeFocused();
    await expect(page.getByRole('heading', { name: 'Failing pods (1)' })).toBeVisible();
    expect(await tooWide()).toEqual([]);
    await expectNoViolations(page);
    await page.keyboard.press('Escape');
    await expect(page.getByRole('heading', { name: 'Your clusters' })).toBeVisible();
  });

  test('the Overview fits a 320 px phone', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto('/');
    await expect(page.getByRole('link', { name: 'Keeps crashing', exact: true })).toBeVisible();
    await page.waitForLoadState('networkidle');
    expect(await page.evaluate(() => [...document.querySelectorAll('.main-content *')]
      .filter((el) => el.getBoundingClientRect().right > window.innerWidth).map((el) => el.className))).toEqual([]);
    await expectNoViolations(page);
  });

  test('the command palette goes to a page and a cluster from the keyboard, and hands the focus back', async ({ page }) => {
    await page.goto('/');
    await page.waitForLoadState('networkidle');
    await page.getByRole('button', { name: 'Copilot' }).focus();
    await page.keyboard.press('Control+k');
    const field = page.getByRole('combobox', { name: 'Page, cluster or action' });
    const results = page.getByRole('listbox', { name: 'Results' });
    await expect(field).toBeFocused();
    const top = (await field.boundingBox())?.y;
    await field.fill('no such thing');
    expect((await field.boundingBox())?.y).toBe(top); // a shorter list doesn't move the field
    await page.keyboard.press('Tab'); // the close button, and then the field again: the focus stays in the dialog
    await page.keyboard.press('Tab');
    await expect(field).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(field).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Copilot' })).toBeFocused();

    await page.keyboard.press('Control+k');
    await page.keyboard.type('invite');
    await expect(results.getByRole('option', { selected: true })).toContainText('People');
    await expectNoViolations(page, '[role="dialog"]');
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/organization$/);
    await expect(page.getByRole('combobox', { name: 'Role', exact: true })).toBeVisible(); // a dropdown, with a selected option of its own

    await page.keyboard.press('Control+k');
    await page.keyboard.press('ArrowUp'); // from the first entry to the last, which has to scroll into view
    await expect(results.getByRole('option', { selected: true })).toBeInViewport({ ratio: 1 });
    await results.getByRole('option', { name: /(Critical|Warning|Offline|Healthy)$/ }).first().click();
    await expect(page).toHaveURL(/cluster=/);
    await expect(page.getByRole('dialog')).toBeVisible();
  });

  test('dialog: Connect a cluster', async ({ page }) => {
    await page.goto('/clusters');
    await page.getByRole('button', { name: 'Connect a cluster' }).first().click();
    await expect(page.getByRole('dialog').first()).toBeVisible();
    await expectNoViolations(page, '[role="dialog"]');
  });

  test('dialog: cluster detail', async ({ page }) => {
    await page.goto('/clusters');
    await page.getByRole('button', { name: 'Open Accessibility Check Cluster' }).click();
    await expect(page.getByRole('dialog').first()).toBeVisible();
    await page.waitForLoadState('networkidle');
    await expectNoViolations(page, '[role="dialog"]');
  });

  for (const width of [1280, 320]) {
    test(`every tab of a cluster at ${width} px: no violations, and nothing cut off`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.goto('/clusters');
      await page.getByRole('button', { name: 'Open Accessibility Check Cluster' }).click();
      const dialog = page.getByRole('dialog').first();
      for (const tab of ['All pods', 'History', 'Nodes', 'Namespaces', 'Agent and token', 'Pods']) {
        await dialog.getByRole('button', { name: new RegExp(`^${tab}`) }).click();
        await page.waitForLoadState('networkidle');
        await expectNoViolations(page, '[role="dialog"]');
        const cutOff = await dialog.evaluate((el) => {
          const edge = el.getBoundingClientRect().right;
          return [...el.querySelectorAll('button, input, h2, h3, p, dd, td, pre, .badge')].filter((x) => x.getBoundingClientRect().right > edge).map((x) => x.textContent);
        });
        expect(cutOff, tab).toEqual([]);
      }
    });
  }

  for (const width of [1280, 320]) {
    test(`connecting a cluster at ${width} px, in its dialog and in its own window: what to check, and what to expect`, async ({ page }) => {
      const cutOff = (dialog) => dialog.evaluate((el) => {
        const edge = el.getBoundingClientRect().right;
        return [...el.querySelectorAll('button, input, h2, h3, h4, p, li, summary, pre, .badge')].filter((x) => x.getBoundingClientRect().right > edge).map((x) => x.textContent);
      });
      // The answers are made up: this organization's plan has no room for a second cluster.
      const added = { cluster_id: 'cluster-e2e-new', name: 'edge-lisbon', provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 0, ready_nodes: 0, total_pods: 0, problematic_pods_count: 0, last_checked_at: 'Waiting for the first report', is_mock: false };
      let reported = false;
      await page.route('**/api/v1/clusters/cluster-e2e-new**', (route) => route.fulfill({ json: { ...added, heartbeat_received: reported } }));
      await page.route(/\/api\/v1\/clusters(\?.*)?$/, (route) => (route.request().method() === 'POST'
        ? route.fulfill({ json: { ...added, agent_token: `zq_live_${'0'.repeat(32)}` } })
        : route.fulfill({ json: [added] })));
      await page.clock.install();
      await page.setViewportSize({ width, height: 800 });
      await page.goto('/clusters');
      await page.getByRole('button', { name: 'Connect a cluster' }).first().click();
      const dialog = page.getByRole('dialog').first();
      await dialog.getByLabel('Cluster name').fill('edge-lisbon');
      await dialog.getByRole('button', { name: 'Register and get the token' }).click();
      await expect(dialog.getByRole('status')).toHaveText('Waiting for the agent’s first report…');
      const checks = dialog.getByTestId('check-agent-log');
      await expect(checks).toBeHidden();
      await dialog.getByText('Nothing arrives? What to check').press('Enter');
      await expect(checks).toBeVisible();
      await dialog.getByText('Nothing arrives? What to check').press('Enter');
      await expect(checks).toBeHidden();
      await page.reload();
      await page.getByRole('button', { name: 'Connect a cluster' }).first().click();
      await dialog.getByLabel('Cluster name').fill('edge-lisbon');
      await dialog.getByRole('button', { name: 'Register and get the token' }).click();
      await expect(dialog.getByRole('status')).toHaveText('Waiting for the agent’s first report…');
      await page.clock.runFor(190_000);
      await expect(dialog.getByRole('status')).toHaveText('Still no report. What to check is above.');
      await expect(checks).toBeVisible();
      await expectNoViolations(page, '[role="dialog"]');
      expect(await cutOff(dialog)).toEqual([]);
      reported = true;
      await page.clock.runFor(4000);
      await expect(dialog.getByRole('status')).toHaveText('Connected: the first report arrived.');
      await expect(dialog.getByRole('heading', { name: 'What to expect now' })).toBeVisible();
      await expectNoViolations(page, '[role="dialog"]');
      await dialog.getByRole('button', { name: 'Done' }).click();

      // The list still says that it never reported: its own window has the way on.
      await page.getByRole('button', { name: 'Open edge-lisbon' }).click();
      await expect(dialog.getByRole('button', { name: 'Replace the token' })).toBeVisible();
      await expect(checks).toBeVisible();
      await expectNoViolations(page, '[role="dialog"]');
      expect(await cutOff(dialog)).toEqual([]);
      await dialog.getByRole('button', { name: 'Show the install commands' }).click();
      await expect(dialog.getByTestId('security-agent-helm-command')).toBeVisible();
    });
  }

  for (const width of [1440, 1280, 1024, 320]) {
    test(`page /clusters at ${width} px: every column fits with long names, also the agent’s version`, async ({ page }) => {
      const cluster = (name, more) => ({ cluster_id: name, name, provider: 'Red Hat OpenShift (ARO)', overall_status: 'Offline', total_nodes: 14, ready_nodes: 14, total_pods: 1231, problematic_pods_count: 0, last_checked_at: '2026-12-01 10:00:00 UTC', connection_mode: 'agent-push', ...more });
      const agent = (current, severity) => ({ agent_version: current, agent_update: { state: 'outdated', severity, current, latest: '1.24.0', missing: [] } });
      await page.route(/\/api\/v1\/clusters(\?.*)?$/, (route) => route.fulfill({ json: [
        cluster('production-eu-central-1', {
          overall_status: 'Critical', problematic_pods_count: 12, ...agent('1.20.0', 'warning'),
          top_issue: { pod_name: 'checkout-6d9f7c8b5-q2w4e', namespace: 'shop', status: 'CreateContainerConfigError', restart_count: 3, fix_plan: { action: 'rollback', automatic: true, problem: 'x', fix: 'y', needs_approval: false } },
        }),
        cluster('new', { overall_status: 'Healthy', total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' }),
        cluster('silent', agent('1.1.0', 'critical')),
      ] }));
      await page.setViewportSize({ width, height: 800 });
      await page.goto('/clusters');
      const table = page.locator('.table-scroll');
      const overflow = () => table.evaluate((el) => el.scrollWidth - el.clientWidth);
      await expect(page.getByText('Its agent can’t run fixes until it is updated')).toBeVisible();
      expect(await overflow()).toBeLessThanOrEqual(0);
      await expectNoViolations(page);
      await page.getByRole('button', { name: 'Show all details' }).click();
      await expect(page.getByText('Update to v1.24.0')).toBeVisible();
      await expect(page.getByText('Update needed: can’t run fixes')).toBeVisible();
      expect(await overflow()).toBeLessThanOrEqual(0);
      await expectNoViolations(page);
    });
  }

  for (const width of [1280, 320]) {
    test(`the last 24 hours of a cluster at ${width} px: the time line, its tables, and the way to an incident and back`, async ({ page, request }) => {
      await page.setViewportSize({ width, height: 800 });
      const headers = { Authorization: `Bearer ${token}` };
      const clusters = await (await request.get(`${API}/api/v1/clusters`, { headers })).json();
      const { cluster_id: id } = clusters.find((c) => c.name === 'Accessibility Check Cluster');
      const change = { pod_name: 'checkout', namespace: 'shop', change_type: 'image_update', previous_value: 'registry.example.com/shop/checkout:2.4.0', new_value: 'registry.example.com/shop/checkout:2.4.1' };
      expect((await request.post(`${API}/api/v1/clusters/${id}/changes`, { headers, data: change })).ok()).toBeTruthy();
      // A day of figures can't be reported in a test: this one has five hours without a report.
      const points = Array.from({ length: 96 }, (_, i) => 95 - i).filter((n) => n < 30 || n > 50).map((n) => ({
        timestamp: '', ts: new Date(Date.now() - n * 15 * 60_000).toISOString(), cpu_usage_pct: n < 8 ? 100 : 40 + (n % 9), memory_usage_pct: 60, active_pods: 8, issues_count: 1, nodes: 2,
      }));
      await page.route(`**/api/v1/clusters/${id}/trends`, (route) => route.fulfill({ json: { points } }));

      await page.goto(`/clusters?cluster=${id}`);
      const dialog = page.getByRole('dialog').first();
      await dialog.getByRole('button', { name: 'History', exact: true }).click();
      await expect(dialog.locator('.zq-hist-line')).toHaveCount(4); // two figures, each on both sides of the gap
      await expect(dialog.getByText(/^No report between .* What happened then isn’t known\.$/)).toBeVisible();
      const table = dialog.getByRole('table', { name: 'What happened in the last 24 hours' });
      await expect(table.getByText('New image: registry.example.com/shop/checkout:2.4.0 to registry.example.com/shop/checkout:2.4.1').first()).toBeVisible();
      await dialog.getByText('CPU and memory as a table').click();
      await expect(dialog.getByRole('cell', { name: '100% or more' }).first()).toBeVisible();
      await expectNoViolations(page, '[role="dialog"]');
      const cutOff = await dialog.evaluate((el) => [...el.querySelectorAll('td, th, p, li, button')].filter((x) => x.getBoundingClientRect().right > el.getBoundingClientRect().right).map((x) => x.textContent));
      expect(cutOff).toEqual([]);

      await table.getByRole('link', { name: 'Keeps crashing' }).first().focus();
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(/\/incidents\?incident=/);
      await expect(page.getByRole('dialog')).toHaveCount(0);
      await expect(page.getByRole('heading', { name: 'Keeps crashing' })).toBeVisible();
      await page.goBack();
      await expect(page.getByRole('dialog').first()).toBeVisible();
    });
  }

  test('the fleet report, opened from the keyboard, and the price settings one tab further', async ({ page }) => {
    await page.goto('/costs');
    await page.getByRole('navigation', { name: 'Costs: pages' }).getByRole('link', { name: 'Reports' }).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading', { name: 'Fleet report' })).toBeVisible();
    await expectNoViolations(page);
    await page.getByRole('navigation', { name: 'Costs: pages' }).getByRole('link', { name: 'Costs' }).focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/costs$/);
    await page.getByRole('button', { name: 'Price settings' }).click();
    await expect(page.getByRole('form', { name: 'Price settings' })).toBeVisible();
    await page.getByText('The prices behind the estimate').click();
    await expectNoViolations(page);
  });

  test('the forms that connect a repository, Argo CD and Flux, on the GitOps page', async ({ page }) => {
    await page.goto('/gitops');
    await page.getByRole('button', { name: /^Connect (a|another) repository$/ }).click();
    await expect(page.getByRole('form', { name: 'Git repository' })).toBeVisible();
    await page.getByRole('button', { name: 'Argo CD and Flux' }).click();
    await expect(page.getByRole('form', { name: 'Argo CD and Flux settings' })).toBeVisible();
    await page.waitForLoadState('networkidle');
    await expectNoViolations(page);
  });

  test('several connected repositories, with the settings of one changed from the keyboard', async ({ page }) => {
    const repo = {
      id: 'repo-1', repo_url: 'https://github.com/acme/fleet', target_branch: 'main', available_branches: ['main'], manifest_path: 'k8s', auth_token_configured: true,
      pull_requests: false, all_clusters: true, cluster_ids: [],
    };
    const other = { ...repo, id: 'repo-2', manifest_path: 'charts/web', pull_requests: true };
    const difference = {
      cluster_id: 'c', cluster_name: 'prod-eu', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: 'GIT_REPLICA_DRIFT (main)',
      git_value: '3', live_value: '1', gitops_sync_command: 'kubectl scale deployment/web --replicas=3 -n shop',
    };
    await page.route('**/api/v1/gitops/repositories', (route) => route.fulfill({ json: { repositories: [repo, other], limit: 10 } }));
    await page.route('**/api/v1/gitops/repositories/repo-1', (route) => route.fulfill({ json: { ...repo, ...route.request().postDataJSON() } }));
    await page.route('**/api/v1/gitops/drift*', (route) => route.fulfill({
      json: { git_status: 'READ', git_manifest_source: 'LIVE_GIT_FETCH', declared_workloads_count: 1, total_workloads_audited: 1, drifted_workloads_count: 1, drifts: [difference] },
    }));
    await page.goto('/gitops');
    await expect(page.getByRole('cell', { name: 'acme/fleet, folder charts/web' })).toBeVisible();
    await expectNoViolations(page);

    const settings = page.getByRole('button', { name: 'Settings of acme/fleet, folder k8s' });
    await settings.focus();
    await page.keyboard.press('Enter');
    const form = page.getByRole('form', { name: 'Repository settings' });
    await expect(form.getByLabel('Folder with the manifests')).toBeFocused();
    await expectNoViolations(page);
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type('apps');
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading', { name: 'acme/fleet apps' })).toBeVisible();
    await expect(form).toBeHidden();
    await expect(page.getByRole('button', { name: 'Settings of acme/fleet, folder apps' })).toBeFocused();
  });

  test('an incident, opened from the list: its story, the copilot and its timeline', async ({ page }) => {
    await page.goto('/incidents');
    await page.getByRole('link', { name: 'Keeps crashing' }).first().click();
    const incident = page.getByRole('article', { name: 'Keeps crashing' });
    await expect(incident.getByText('checkout-6d9f7c8b5-q2w4e').first()).toBeVisible();
    for (const step of ['What happened', 'Why', 'The fix', 'The result']) await expect(incident.getByRole('region', { name: step })).toBeVisible();
    expect(new URL(page.url()).searchParams.get('incident')).toBeTruthy();
    await expectNoViolations(page);

    // The rest is one press away, also with the keyboard.
    const timeline = incident.getByRole('list', { name: 'Timeline' });
    await expect(timeline).toBeHidden();
    await expect(incident.getByRole('region', { name: 'Ask the copilot' })).toBeHidden();
    const folds = incident.locator('summary');
    for (let i = 0; i < await folds.count(); i += 1) await folds.nth(i).press('Enter');
    await expect(timeline.getByRole('listitem').first()).toContainText('Detected');
    await expect(incident.getByText('Back-off restarting failed container').first()).toBeVisible();
    await expectNoViolations(page);

    // The copilot answers about this incident, on its page.
    const copilot = incident.getByRole('region', { name: 'Ask the copilot' });
    await copilot.getByRole('button', { name: 'How do I check it myself?' }).click();
    await expect(copilot.getByText(/kubectl describe pod checkout-6d9f7c8b5-q2w4e -n shop/)).toBeVisible();
    await expectNoViolations(page);
    await incident.getByRole('link', { name: 'All incidents' }).click();
    await expect(page.getByRole('table')).toBeVisible();
  });

  test('the approvals page: a waiting fix with its incident, a recent one, and the way to the rules from the keyboard', async ({ page }) => {
    const fix = { cluster_id: 'c-e2e', cluster_name: 'prod-eu', namespace: 'shop', pod_name: 'web-7d9f8b6c5d-abcde', action_type: 'restart', queued_at: new Date().toISOString() };
    const waiting = {
      ...fix, action_id: 'e2e-1', status: 'PENDING_APPROVAL', incident_id: 'inc-e2e', reason: 'CrashLoopBackOff',
      proposed_command: 'kubectl rollout restart deployment/web -n shop',
      preview: {
        change: 'Restarts every pod of web.', pods_replaced: 3, replicas: 3, ready_replicas: 1, strategy: 'RollingUpdate', image: 'shop/web:1.4.2',
        revision: '7', cluster_wide: true, impact: { level: 'interruption_possible', summary: 'Some requests may fail.' }, data_age_seconds: 42,
      },
      expires_at: new Date(Date.now() + 5 * 3600_000 + 30_000).toISOString(),
      dry_run: { state: 'PASSED', details: 'Nothing was changed.', commands: ['kubectl rollout restart deployment/web --dry-run=server'] },
      rollback_plan: { reversible: 'nothing_to_undo', on_failure: 'The old pods stay.', watch: 'The agent watches it.', undo: 'Nothing to undo.', undo_commands: [], caveats: ['It may fail again.'] },
    };
    const recent = { ...fix, action_id: 'e2e-2', status: 'FAILED', approved_by: 'ana@example.com', verification_details: 'The pod still fails.' };
    await page.route('**/api/v1/remediations/approvals', (route) => route.fulfill({ json: { approvals: [waiting, recent] } }));
    await page.goto('/approvals');
    const item = page.getByRole('article', { name: /Restart shop\/web-7d9f8b6c5d-abcde on prod-eu/ });
    await expect(item.getByRole('link', { name: /See the incident/ })).toHaveAttribute('href', '/incidents?incident=inc-e2e');
    await expect(item.getByRole('button', { name: 'Approve' })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Recent fixes' }).getByText('Fix failed')).toBeVisible();

    await expect(item.getByText(/If nobody decides, it expires in 5 h and nothing runs\./)).toBeVisible();
    await expect(item.getByText('Affects the whole cluster.')).toBeVisible();
    await expect(item.getByText('kubectl rollout restart deployment/web -n shop')).toBeHidden();
    await item.getByText('Show the details: command').press('Enter');
    await expect(item.getByText('kubectl rollout restart deployment/web -n shop')).toBeVisible();
    await expectNoViolations(page);

    await page.getByRole('link', { name: 'See the rules' }).press('Enter');
    await expect(page).toHaveURL(/\/rules$/);
    await expect(page.getByRole('list', { name: 'How fixes work, in order' }).getByRole('listitem')).toHaveCount(3);
    const rules = page.getByRole('region', { name: 'What ZELQORA may do' });
    const mode = rules.getByRole('radio', { name: 'Ask first' });
    await mode.focus();
    await page.keyboard.press('ArrowDown');
    await expect(rules.getByRole('radio', { name: 'Run without asking' })).toBeChecked();
    await expect(rules.getByRole('checkbox', { name: 'Restart', exact: true })).toBeHidden();
    await rules.getByText(/^Allowed fixes: \d+ of 10$/).press('Enter');
    await expect(rules.getByRole('checkbox', { name: 'Restart', exact: true })).toBeVisible();
    // Nothing is saved with an empty field, and what has to change opens by itself.
    await rules.getByText(/^Limits: /).press('Enter');
    await rules.getByLabel('Namespaces').fill('');
    await rules.getByText(/^Limits: no namespace/).press('Enter');
    await expect(rules.getByLabel('Namespaces')).toBeHidden();
    await rules.getByRole('button', { name: 'Save the rules' }).press('Enter');
    await expect(rules.getByRole('alert')).toContainText('Name at least one namespace');
    await expect(rules.getByLabel('Namespaces')).toBeVisible();
    await expectNoViolations(page);
    await page.setViewportSize({ width: 320, height: 640 });
    // The menu slides away after the change of size, and its links go last.
    await expect(page.locator('#app-sidebar').locator('a:visible, button:visible')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    await expectNoViolations(page);
  });

  test('the approvals page: a fix goes to Git from the keyboard, on a small phone', async ({ page }) => {
    const pull = 'https://github.com/acme/fleet/pull/7';
    const fix = {
      action_id: 'e2e-git', cluster_id: 'c-e2e', cluster_name: 'prod-eu', namespace: 'shop', pod_name: 'web-7d9f8b6c5d-abcde', action_type: 'scale_memory',
      queued_at: new Date().toISOString(), reason: 'OOMKilled', proposed_command: 'kubectl set resources deployment/web -n shop --limits=memory=512Mi',
    };
    const undone = {
      ...fix, action_id: 'e2e-undone', pod_name: 'api-7d9f8b6c5d-abcde', status: 'REGRESSED', completed_at: new Date().toISOString(), can_open_pull_request: true,
      verification_details: 'Memory limit raised. Fixed, but the error came back: pod api-7d9f8b6c5d-fghij shows OOMKilled 1 min after the fix.',
    };
    let sent = null;
    await page.route('**/api/v1/remediations/approvals', (route) => route.fulfill({ json: { approvals: [
      undone,
      sent ? { ...fix, status: 'PULL_REQUEST', approved_at: new Date().toISOString(), approved_by: 'ana@example.com', pull_request: { url: pull, opened: true, arrived_at: null } }
        : { ...fix, status: 'PENDING_APPROVAL', can_open_pull_request: true },
    ] } }));
    await page.route('**/api/v1/remediations/e2e-git/pull-request', (route) => {
      if (route.request().method() === 'POST') {
        sent = route.request().postDataJSON();
        return route.fulfill({ json: { status: 'PULL_REQUEST', pull_request: { url: pull, opened: true } } });
      }
      return route.fulfill({ json: {
        repository: 'https://github.com/acme/a-repository-with-a-very-long-name-that-has-to-wrap', base: 'main', branch: 'zelqora/web-e2e', title: 'Raise the memory limit of web to 512Mi',
        body: '**Why:** Container `app` used more memory than its limit.', opened_by_hand: false, check_cluster: 'prod-eu', digest: 'shown',
        files: [{ path: 'clusters/production/shop/overlays/europe/web-deployment.yaml', created: false, lines: [
          { kind: 'place', text: 'Line 12' }, { kind: 'same', text: '            limits:' }, { kind: 'removed', text: '              memory: 256Mi' },
          { kind: 'added', text: `              memory: 512Mi # ${'x'.repeat(80)}` }] }],
      } });
    });
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto('/approvals');
    await expect(page.getByRole('button', { name: 'Send to Git too' })).toHaveAccessibleDescription(/the fix only stays once it is in Git/);
    const send = page.getByRole('button', { name: 'Send to Git instead' });
    await send.focus();
    await page.keyboard.press('Enter');
    const dialog = page.getByRole('dialog', { name: 'Send this fix to Git' });
    await expect(dialog.getByRole('region', { name: /^The change in/ })).toContainText('Removed: memory: 256Mi');
    await expectNoViolations(page, '[role="dialog"]');
    expect(await dialog.evaluate((el) => [...el.querySelectorAll('*')].filter((n) => n.getBoundingClientRect().right > window.innerWidth).length)).toBe(0);
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(send).toBeFocused();
    expect(sent).toBeNull();

    await page.keyboard.press('Enter');
    const open = dialog.getByRole('button', { name: 'Open the pull request' });
    await open.focus();
    await page.keyboard.press('Enter');
    const waiting = page.getByRole('region', { name: /^Waiting in Git/ });
    await expect(waiting.getByRole('link', { name: 'See the pull request on github.com' })).toHaveAttribute('href', pull);
    expect(sent).toEqual({ digest: 'shown' });
    await expect(waiting.getByText(fix.proposed_command)).toBeHidden();
    await waiting.getByText('What “Run it now too” runs in the cluster').focus();
    await page.keyboard.press('Enter');
    await expect(waiting.getByText(fix.proposed_command)).toBeVisible();
    await expectNoViolations(page);
  });

  test('a new organization: the tour and the first steps on a small phone, then the demo cluster', async ({ page, request }) => {
    const mine = { email: `e2e-first-steps-${Date.now()}@zelqora.io`, password: credentials.password };
    await request.post(`${API}/api/v1/auth/register`, { data: { ...mine, full_name: 'E2E First Steps' } });
    const login = await request.post(`${API}/api/v1/auth/login`, { data: mine });
    expect(login.status()).toBe(200);
    const session = await login.json();
    await page.addInitScript(({ t, u }) => { // after the init script above
      localStorage.removeItem('zelqora_hide_splash');
      localStorage.setItem('zelqora_token', t);
      localStorage.setItem('zelqora_user', u);
    }, { t: session.access_token, u: JSON.stringify(session.user) });
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto('/');

    const tour = page.getByRole('dialog', { name: 'Product tour' });
    await expect(tour).toContainText('No cluster is connected yet');
    await expectNoViolations(page);
    for (let step = 2; step <= 7; step += 1) {
      if (step === 2) await tour.getByRole('button', { name: 'Next' }).focus();
      await page.keyboard.press('Enter'); // the focus stays on "Next"
      await expect(tour).toContainText(`${step} of 7`);
      const card = await tour.boundingBox();
      expect(card.x).toBeGreaterThanOrEqual(0);
      expect(card.x + card.width).toBeLessThanOrEqual(320);
      expect(card.y).toBeGreaterThanOrEqual(0);
      expect(card.y + card.height).toBeLessThanOrEqual(568);
    }
    await expectNoViolations(page);
    await page.keyboard.press('Escape');
    await expect(tour).toHaveCount(0);

    await expect(page.getByRole('heading', { level: 3 })).toHaveText(['Connect a cluster', 'Or look around with a demo', 'Invite a colleague']);
    await expectNoViolations(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    await page.getByRole('link', { name: 'Invite a colleague' }).click();
    await expect(page.getByLabel('Email address (optional)')).toBeFocused();
    await expect(page.getByLabel('Email address (optional)')).toBeInViewport();
    await page.goBack();

    await page.getByRole('button', { name: 'Add a demo cluster' }).click();
    await expect(page.getByText('This is a demo: everything in it is made up.')).toBeVisible();
    await expect(page.locator('main.main-content')).toBeFocused();
    await expectNoViolations(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });

  test.describe('signed out', () => {
    test.beforeEach(async ({ page }) => {
      // Runs after the signed-in init script above, so the app starts without a session.
      await page.addInitScript(() => {
        localStorage.removeItem('zelqora_token');
        localStorage.removeItem('zelqora_user');
      });
    });

    test('the sign-in screen, registering and SSO have no violations, and fit a small phone', async ({ page }) => {
      await page.setViewportSize({ width: 320, height: 568 });
      await page.goto('/');
      await expect(page.getByRole('heading', { name: 'Sign in to ZELQORA' })).toBeVisible();
      await expectNoViolations(page);
      await page.getByRole('button', { name: 'Sign in with SSO' }).click();
      await expect(page.getByLabel('Organization ID')).toBeVisible();
      await expectNoViolations(page);
      await page.getByRole('button', { name: 'Create an account' }).click();
      await page.getByRole('button', { name: 'Create account' }).scrollIntoViewIfNeeded();
      await expect(page.getByRole('button', { name: 'Create account' })).toBeInViewport();
      await expectNoViolations(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    });

    test('from the keyboard: a wrong password keeps the doors shut, the right one opens them onto the page', async ({ page }) => {
      await page.goto('/clusters');
      await page.getByLabel('Email address').focus();
      await page.keyboard.type(credentials.email);
      await page.keyboard.press('Tab');
      await page.keyboard.type('not-the-password');
      await page.keyboard.press('Enter');
      await expect(page.getByRole('alert')).toBeVisible();
      await expect(page.locator('.zq-entrance')).toBeVisible();

      await page.getByLabel('Password').fill(credentials.password);
      await page.keyboard.press('Enter');
      await expect(page.locator('.zq-entrance')).toHaveCount(0, { timeout: 8000 });
      await expect(page.locator('.header-title')).toHaveText('Clusters');
      await expect(page.locator('main.main-content')).toBeFocused();
      // Nothing of the movement stays behind on the page.
      expect(await page.evaluate(() => getComputedStyle(document.querySelector('.app-layout')).transform)).toBe('none');
    });

    test('with reduced motion the doors only fade', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.goto('/');
      await page.getByLabel('Email address').fill(credentials.email);
      await page.getByLabel('Password').fill(credentials.password);
      await page.getByRole('button', { name: 'Sign in', exact: true }).click();
      await expect(page.locator('.zq-entrance')).toHaveCount(0);
      await expect(page.locator('.header-title')).toBeVisible();
    });
  });
});
