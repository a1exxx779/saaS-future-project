// @ts-check
// v5 item 13, part A: the refresh token is in a cookie that scripts can't read. In a real browser: signing in, renewing,
// signing out, and another website trying to use the cookie.
const { test, expect } = require('@playwright/test');

const API = 'http://127.0.0.1:8000/api/v1/auth';
const APP = 'http://127.0.0.1:3000';
const PASSWORD = 'ZelqoraE2EPassword2026!';

/** @param {import('@playwright/test').BrowserContext} context */
async function refreshCookie(context) {
  return (await context.cookies(`${APP}/api/v1/auth/refresh`)).find((c) => c.name === 'zelqora_refresh');
}

const signOutButton = (page) => page.getByRole('button', { name: 'Sign Out' });
const signInHeading = (page) => page.getByRole('heading', { name: 'Sign in to ZELQORA' });
const isRefused = async (request, token) =>
  (await request.post(`${API}/refresh`, { data: { refresh_token: token } })).status() === 401;

test.describe('The session of a signed-in browser', () => {
  // A visitor of its own: the tests before these use up the requests one address may make in a minute.
  test.use({ extraHTTPHeaders: { 'X-Forwarded-For': '203.0.113.13' } });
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
    await expect(signOutButton(page)).toBeVisible();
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
    await expect(signOutButton(page)).toBeVisible();
    await expect(signOutButton(second)).toBeVisible();
    await expect.poll(() => page.evaluate(() => localStorage.getItem('zelqora_token'))).toMatch(/^eyJ/);
    await expect(signOutButton(page)).toBeVisible();
    await expect(signOutButton(second)).toBeVisible();
    expect((await refreshCookie(context))?.value).not.toBe(cookie?.value);
  });

  test('signing out removes the cookie and ends its session', async ({ page, context, request }) => {
    await signIn(page);
    const token = (await refreshCookie(context))?.value;
    await signOutButton(page).click();
    await expect(signInHeading(page)).toBeVisible();
    await expect.poll(() => refreshCookie(context)).toBeUndefined();
    expect(await isRefused(request, token)).toBe(true);
  });

  test('a sign-out without a connection is finished on the next visit', async ({ page, context, request }) => {
    await signIn(page);
    const token = (await refreshCookie(context))?.value;
    await context.setOffline(true);
    await signOutButton(page).click();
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
    await expect(signOutButton(page)).toBeVisible();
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
    await expect(signOutButton(page)).toBeVisible();
  });
});
