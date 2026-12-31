// @ts-check
// v5 item 13, part A: the refresh token is in a cookie that scripts can't read. In a real browser: signing in, renewing,
// signing out, and another website trying to use the cookie.
const http = require('node:http');
const { test, expect } = require('./visitor');

const API = 'http://127.0.0.1:8000/api/v1/auth';
const APP = 'http://127.0.0.1:3000';
const PASSWORD = 'ZelqoraE2EPassword2026!';

/** @param {import('@playwright/test').BrowserContext} context */
async function refreshCookie(context) {
  return (await context.cookies(`${APP}/api/v1/auth/refresh`)).find((c) => c.name === 'zelqora_refresh');
}

const accountButton = (page) => page.getByRole('button', { name: /account and tools$/ });
const signOut = async (page) => {
  await accountButton(page).click();
  await page.getByRole('menuitem', { name: 'Sign out' }).click();
};
const signInHeading = (page) => page.getByRole('heading', { name: 'Sign in to ZELQORA' });
const isRefused = async (request, token) =>
  (await request.post(`${API}/refresh`, { data: { refresh_token: token } })).status() === 401;

test.describe('The session of a signed-in browser', () => {
  let email = '';

  test.beforeEach(async ({ page, request }) => {
    email = `session-${Date.now()}-${Math.floor(Math.random() * 1e6)}@zelqora.io`;
    const made = await request.post(`${API}/register`, { data: { email, password: PASSWORD, full_name: 'Session Test' } });
    expect(made.status()).toBe(200);
    await page.addInitScript(() => {
      localStorage.setItem('zelqora_hide_splash', 'true');
      localStorage.setItem('zelqora_audio_muted', 'true');
    });
  });

  async function signIn(page) {
    await page.goto(APP);
    await page.getByLabel('Email address').fill(email);
    await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    await expect(accountButton(page)).toBeVisible();
  }

  test('keeps the refresh token out of reach of scripts, and renews with it in every tab', async ({ page, context }) => {
    await signIn(page);
    const cookie = await refreshCookie(context);
    expect(cookie).toMatchObject({ httpOnly: true, sameSite: 'Strict', path: '/api/v1/auth' });
    const readable = await page.evaluate(() => document.cookie + JSON.stringify({ ...localStorage, ...sessionStorage }));
    expect(readable).toContain('zelqora_token');
    expect(readable).not.toContain(cookie?.value);

    // The access token has expired, in two tabs that load together.
    const second = await context.newPage();
    await page.evaluate(() => localStorage.setItem('zelqora_token', 'expired'));
    await Promise.all([page.reload(), second.goto(APP)]);
    await expect(accountButton(page)).toBeVisible();
    await expect(accountButton(second)).toBeVisible();
    await expect.poll(() => page.evaluate(() => localStorage.getItem('zelqora_token'))).toMatch(/^eyJ/);
    await expect(accountButton(page)).toBeVisible();
    await expect(accountButton(second)).toBeVisible();
    expect((await refreshCookie(context))?.value).not.toBe(cookie?.value);
  });

  // The server has used up the old token when the page goes; its answer comes 100 ms or 1.5 s later. The next page asks
  // after the first answer, and before the second.
  for (const late of [100, 1500]) {
    test(`a page reloaded while it renews the session stays signed in, with the answer ${late} ms late`, async ({ page, context }) => {
      await signIn(page);
      const cookie = (await refreshCookie(context))?.value;
      let answered = 0;
      const slow = http.createServer((req, res) => {
        const { hostname, port } = new URL(APP);
        const onward = http.request({ hostname, port, path: req.url, method: req.method, headers: { ...req.headers, host: `${hostname}:${port}` } }, (answer) => {
          const pass = () => { res.writeHead(answer.statusCode ?? 502, answer.headers); answer.pipe(res); };
          if (req.url === '/api/v1/auth/refresh' && ++answered === 1) {
            setTimeout(pass, late);
            void page.reload().catch(() => {});
          } else pass();
        });
        onward.on('error', () => res.destroy());
        res.on('close', () => { if (req.url !== '/api/v1/auth/refresh') onward.destroy(); });
        req.pipe(onward);
      });
      await new Promise((resolve) => { slow.listen(0, '127.0.0.1', () => resolve(undefined)); });
      try {
        const stored = await page.evaluate(() => ({ ...localStorage, zelqora_token: 'expired' }));
        await page.goto('about:blank');
        const address = `http://127.0.0.1:${/** @type {import('node:net').AddressInfo} */ (slow.address()).port}`;
        await page.addInitScript((s) => {
          if (location.protocol === 'http:' && !localStorage.getItem('zelqora_token')) Object.entries(s).forEach(([k, v]) => localStorage.setItem(k, v));
        }, stored);
        await page.goto(address).catch(() => {}); // cut off by the reload
        await expect.poll(() => page.evaluate(() => localStorage.getItem('zelqora_token')).catch(() => null), { timeout: 10_000 }).toMatch(/^eyJ/);
        await expect(accountButton(page)).toBeVisible();
        expect(answered).toBeGreaterThan(1); // the first page never got its answer
        expect((await refreshCookie(context))?.value).not.toBe(cookie);
      } finally {
        slow.closeAllConnections();
        slow.close();
      }
    });
  }

  test('signing out removes the cookie and ends its session', async ({ page, context, request }) => {
    await signIn(page);
    const token = (await refreshCookie(context))?.value;
    await signOut(page);
    await expect(signInHeading(page)).toBeVisible();
    await expect.poll(() => refreshCookie(context)).toBeUndefined();
    expect(await isRefused(request, token)).toBe(true);
  });

  test('a sign-out without a connection is finished on the next visit', async ({ page, context, request }) => {
    await signIn(page);
    const token = (await refreshCookie(context))?.value;
    await context.setOffline(true);
    await signOut(page);
    await expect(signInHeading(page)).toBeVisible();
    expect(await refreshCookie(context)).toBeDefined(); // only the server can remove it

    await context.setOffline(false);
    await page.reload();
    await expect(signInHeading(page)).toBeVisible();
    await expect.poll(() => refreshCookie(context)).toBeUndefined();
    expect(await isRefused(request, token)).toBe(true);
  });

  test('somebody signed in from before the cookie stays signed in, and the stored token goes', async ({ page, context, request }) => {
    const session = await (await request.post(`${API}/login`, { data: { email, password: PASSWORD } })).json();
    expect(session.refresh_token).toBeTruthy();
    await page.goto(APP);
    await page.evaluate((s) => {
      localStorage.setItem('zelqora_token', s.access_token);
      localStorage.setItem('zelqora_refresh_token', s.refresh_token);
      localStorage.setItem('zelqora_user', JSON.stringify(s.user));
    }, session);
    await page.reload();
    await expect(accountButton(page)).toBeVisible();
    await expect.poll(() => refreshCookie(context)).toBeDefined();
    await expect.poll(() => page.evaluate(() => localStorage.getItem('zelqora_refresh_token'))).toBeNull();
    expect(await isRefused(request, session.refresh_token)).toBe(true);
  });

  test('another website can neither renew nor end the session', async ({ page, context }) => {
    await signIn(page);
    const before = (await refreshCookie(context))?.value;
    const other = await context.newPage();
    await other.route('http://other-site.test/', (route) =>
      route.fulfill({
        contentType: 'text/html',
        body: ['refresh', 'logout']
          .map((path) => `<form method="post" action="${APP}/api/v1/auth/${path}"><button>${path}</button></form>`)
          .join(''),
      }));
    for (const path of ['refresh', 'logout']) {
      await other.goto('http://other-site.test/');
      const answer = other.waitForResponse((res) => res.url().endsWith(`/api/v1/auth/${path}`));
      await other.getByRole('button', { name: path }).click();
      expect((await answer).status()).toBe(401);
    }
    expect((await refreshCookie(context))?.value).toBe(before);
    await page.reload();
    await expect(accountButton(page)).toBeVisible();
  });
});

// UX item 2: the link in an alert opens its incident after signing in, whichever way that is.
test.describe('The link in an alert', () => {
  const email = `alert-link-${Date.now()}@zelqora.io`;
  let session;
  let cluster;
  let link = '';

  test.beforeAll(async ({ request }) => {
    const headers = { 'X-Forwarded-For': '198.18.77.1' };
    expect((await request.post(`${API}/register`, { headers, data: { email, password: PASSWORD, full_name: 'Alert Link' } })).status()).toBe(200);
    session = await (await request.post(`${API}/login`, { headers, data: { email, password: PASSWORD } })).json();
    const auth = { ...headers, Authorization: `Bearer ${session.access_token}` };
    const v1 = API.replace(/\/auth$/, '');
    cluster = await (await request.post(`${v1}/clusters`, { headers: auth, data: { name: 'alerting', is_mock: false, kubeconfig_content: 'agent-push' } })).json();
    const pushed = await request.post(`${v1}/telemetry/push`, {
      headers: { ...headers, 'X-Zelqora-Agent-Token': cluster.agent_token },
      data: {
        cluster_id: cluster.cluster_id, cluster_name: 'alerting', agent_version: '1.24.0', overall_status: 'Critical', total_nodes: 1, ready_nodes: 1,
        total_pods: 1, problematic_pods_count: 1,
        issues: [{ pod_name: 'orders-7c9d8f6b5-q2w4z', namespace: 'shop', status: 'OOMKilled', restart_count: 4, message: 'Killed' }],
      },
    });
    expect(pushed.status()).toBe(200);
    const [incident] = await (await request.get(`${v1}/incidents?status=ACTIVE`, { headers: auth })).json();
    link = `/incidents?incident=${incident.id}`;
  });

  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem('zelqora_hide_splash', 'true');
      localStorage.setItem('zelqora_audio_muted', 'true');
    });
  });

  const signIn = async (page) => {
    await page.getByLabel('Email address').fill(email);
    await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  };

  test('opens the incident after signing in with a password', async ({ page }) => {
    await page.goto(APP + link);
    await expect(signInHeading(page)).toBeVisible();
    await signIn(page);
    await expect(page.getByRole('article', { name: 'OOMKilled' })).toContainText('orders-7c9d8f6b5-q2w4z');
    expect(new URL(page.url()).pathname + new URL(page.url()).search).toBe(link);
  });

  test('opens it after single sign-on, which returns to another address', async ({ page }) => {
    const answer = (body) => (route) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    await page.route('**/api/v1/auth/oidc/providers*', answer({ org_id: 'org-default', enabled: true, provider_name: 'Test' }));
    await page.route('**/api/v1/auth/oidc/start', answer({ authorization_url: `${APP}/auth/oidc/callback?code=c&state=e2e` }));
    await page.route('**/api/v1/auth/oidc/callback', answer({ access_token: session.access_token, user: session.user }));
    await page.goto(APP + link);
    await page.getByRole('button', { name: /Sign in with SSO/ }).click();
    await page.getByRole('button', { name: /^Continue/ }).first().click();
    await expect(page.getByRole('article', { name: 'OOMKilled' })).toContainText('orders-7c9d8f6b5-q2w4z');
    expect(new URL(page.url()).pathname + new URL(page.url()).search).toBe(link);
  });

  test('opens the silent cluster, and says when a cluster or an incident is gone', async ({ page }) => {
    await page.goto(`${APP}/clusters?cluster=${cluster.cluster_id}`);
    await signIn(page);
    await expect(page.getByRole('dialog', { name: /alerting/ })).toBeVisible();

    await page.goto(`${APP}/clusters?cluster=cluster-gone`);
    await expect(page.getByText('This link is about a cluster that isn’t in your organization any more.')).toBeVisible();
    await expect(page).toHaveURL(`${APP}/clusters`);

    await page.goto(`${APP}/incidents?incident=inc-gone`);
    await expect(page.getByText(/This incident isn’t in your organization/)).toBeVisible();
  });

  // UX item 4: the address says how a page is shown.
  for (const width of [1280, 320]) {
    test(`keeps the view after a reload and with Back (${width} px)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      const at = (path) => expect(page).toHaveURL(APP + path);
      const dialog = page.getByRole('dialog', { name: /alerting/ });
      const pressed = (name) => expect(page.getByRole('button', { name })).toHaveAttribute('aria-pressed', 'true');
      await page.goto(`${APP}/runbooks`);
      await signIn(page);
      await expect(page).toHaveTitle('Runbooks · ZELQORA');

      // A sorted and filtered list, and a cluster open at a tab: all of it is there after a reload.
      await page.goto(`${APP}/clusters?state=critical&sort=-pods`);
      await pressed(/^Critical/);
      await page.getByRole('button', { name: 'Open alerting' }).click();
      await dialog.getByRole('button', { name: 'History' }).click();
      await at(`/clusters?state=critical&sort=-pods&cluster=${cluster.cluster_id}&show=events`);
      await expect(page).toHaveTitle('alerting · ZELQORA');
      await page.reload();
      await expect(dialog.getByRole('button', { name: 'History' })).toHaveAttribute('aria-pressed', 'true');

      // Back closes the cluster, also after the reload, and leaves the list as it was. The next one leaves the page.
      await page.goBack();
      await expect(dialog).toBeHidden();
      await at('/clusters?state=critical&sort=-pods');
      await pressed(/^Critical/);
      await expect(page).toHaveTitle('Clusters · ZELQORA');
      await page.getByRole('button', { name: 'Open alerting' }).click();
      await dialog.getByRole('button', { name: /^Close/ }).click();
      await expect(dialog).toBeHidden();
      await page.goBack();
      await at('/runbooks');

      // An incident opened from a filtered list leads back to it.
      await page.goto(`${APP}/incidents?namespace=shop&severity=CRITICAL`);
      await page.getByRole('link', { name: 'OOMKilled' }).click();
      await expect(page).toHaveTitle('OOMKilled: orders-7c9d8f6b5-q2w4z · ZELQORA');
      await page.getByRole('link', { name: 'All incidents' }).click();
      await at('/incidents?namespace=shop&severity=CRITICAL');
      if (width < 768) { // a phone folds the filters away, and names those in use
        await expect(page.getByText('Namespace: shop, Severity: Critical.')).toBeVisible();
        await page.getByRole('button', { name: 'Filters (2)' }).click();
      }
      await expect(page.getByRole('combobox', { name: 'Namespace' })).toHaveValue('shop');
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    });
  }

  test('the browser gets an icon and a picture for links', async ({ page, request }) => {
    await page.goto(APP);
    const icon = await page.locator('link[rel="icon"]').getAttribute('href');
    const picture = new URL((await page.locator('meta[property="og:image"]').getAttribute('content')) || '').pathname;
    expect((await request.get(APP + icon)).headers()['content-type']).toContain('image/svg+xml');
    expect((await request.get(APP + picture)).headers()['content-type']).toBe('image/png');
  });
});
