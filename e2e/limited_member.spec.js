// @ts-check
// Growth item 3, part A: an admin gives a member one of two clusters, and the member sees nothing of the other.
const { test, expect } = require('./visitor');
const AxeBuilder = require('@axe-core/playwright').default;

const API = 'http://127.0.0.1:8000/api/v1';
const PASSWORD = 'ZelqoraE2EPassword2026!';
const SEEN = 'payments-production-europe-central';
const HIDDEN = 'board-room-production-europe-west';

const signIn = async (page, session) => {
  await page.addInitScript(({ token, who }) => {
    for (const key of ['hide_splash', 'audio_muted', 'tour_seen']) localStorage.setItem(`zelqora_${key}`, 'true');
    localStorage.setItem('zelqora_token', token);
    localStorage.setItem('zelqora_user', who);
  }, { token: session.access_token, who: JSON.stringify(session.user) });
};
const check = async (page) => {
  const found = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
};

for (const width of [1280, 320]) {
  test(`a member sees only the clusters an admin chose, at ${width} px`, async ({ page, request, browser }, testInfo) => {
    const mark = `${width}-${Date.now()}`;
    const post = async (path, data, token) => {
      const res = await request.post(`${API}${path}`, { data, headers: token ? { Authorization: `Bearer ${token}` } : {} });
      expect(res.ok(), await res.text()).toBeTruthy();
      return res.json();
    };
    const register = async (who, extra = {}) => {
      const account = { email: `${who}-${mark}@limited.example`, password: PASSWORD };
      await post('/auth/register', { ...account, full_name: who === 'admin' ? 'Ada Admin' : 'Oli Operator', ...extra });
      return post('/auth/login', account);
    };
    const admin = await register('admin');
    const ids = {};
    for (const name of [SEEN, HIDDEN]) ids[name] = (await post('/clusters', { name, is_mock: true }, admin.access_token)).cluster_id;
    const { invite_token } = await post('/org/invites', { role: 'operator' }, admin.access_token);
    const member = await register('member', { invite_token });

    await page.setViewportSize({ width, height: 800 });
    await signIn(page, admin);
    await page.goto('/organization');
    const choose = page.getByRole('button', { name: 'Choose the clusters Oli Operator sees' });
    await choose.focus();
    await page.keyboard.press('Enter');
    const form = page.getByRole('form', { name: 'Clusters Oli Operator sees' });
    await expect(form.getByLabel('All clusters, including ones added later')).toBeFocused();
    await page.keyboard.press('Space');
    await form.getByLabel(SEEN).check();
    await check(page);
    await form.getByRole('button', { name: 'Save' }).click();
    await expect(form).toHaveCount(0);
    await expect(choose).toBeFocused();
    await expect(page.getByRole('row', { name: /Oli Operator/ })).toContainText(SEEN);
    await check(page);

    // The member was signed in all along: the limit counts for their session too.
    const theirs = await browser.newContext({ baseURL: testInfo.project.use.baseURL, viewport: { width, height: 800 }, extraHTTPHeaders: { 'X-Forwarded-For': `198.19.0.${width % 250}` } });
    const view = await theirs.newPage();
    await signIn(view, member);
    await view.goto('/clusters');
    await expect(view.getByRole('button', { name: `Open ${SEEN}` })).toBeVisible();
    await expect(view.getByText('You see only the clusters an admin of your organization chose for you.')).toBeVisible();
    await expect(view.getByRole('button', { name: 'Connect a cluster' })).toHaveCount(0);
    await check(view);
    for (const route of ['/clusters', '/', '/incidents', '/approvals', '/costs', '/reports', '/rules', '/namespaces', '/pods', '/gitops', '/alerts', '/settings']) {
      await view.goto(route);
      await expect(view.locator('main')).toBeVisible();
      await expect(view.getByText(/^Loading/)).toHaveCount(0);
      await expect(view.getByText(HIDDEN), route).toHaveCount(0);
    }
    await view.getByRole('button', { name: /account and tools$/ }).click();
    await view.getByRole('menuitem', { name: 'Security checks' }).click();
    const security = view.getByRole('dialog', { name: 'Security checks' });
    await expect(security.getByText(/^Score/)).toBeVisible();
    await expect(security.getByText(HIDDEN)).toHaveCount(0);
    await view.goto(`/clusters?cluster=${ids[HIDDEN]}`);
    await expect(view.getByText('This link is about a cluster that was removed or that you can’t see.')).toBeVisible();
    await theirs.close();
  });
}
