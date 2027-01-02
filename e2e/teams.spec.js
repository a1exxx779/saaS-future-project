// @ts-check
// Growth item 3, part B: an admin makes two teams, and their member changes only the first one's cluster.
const { test, expect } = require('./visitor');
const AxeBuilder = require('@axe-core/playwright').default;

const API = 'http://127.0.0.1:8000/api/v1';
const PASSWORD = 'ZelqoraE2EPassword2026!';
const THEIRS = 'payments-production-europe-central';
const OTHER = 'board-room-production-europe-west';
const TEAM = 'Payments and checkout on call, Europe';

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
  test(`a team gives a role for its own clusters only, at ${width} px`, async ({ page, request, browser }, testInfo) => {
    const mark = `${width}-${Date.now()}`;
    const post = async (path, data, token) => {
      const res = await request.post(`${API}${path}`, { data, headers: token ? { Authorization: `Bearer ${token}` } : {} });
      expect(res.ok(), await res.text()).toBeTruthy();
      return res.json();
    };
    const register = async (who, extra = {}) => {
      const account = { email: `${who}-${mark}@teams.example`, password: PASSWORD };
      await post('/auth/register', { ...account, full_name: who === 'admin' ? 'Ada Admin' : 'Oli Operator', ...extra });
      return post('/auth/login', account);
    };
    const admin = await register('admin');
    const ids = {};
    for (const name of [THEIRS, OTHER]) ids[name] = (await post('/clusters', { name, is_mock: true }, admin.access_token)).cluster_id;
    const { invite_token } = await post('/org/invites', { role: 'viewer' }, admin.access_token);
    const member = await register('member', { invite_token });
    await post('/org/teams', { name: 'Everybody', role: 'viewer', all_clusters: true, cluster_ids: [], member_ids: [member.user.id] }, admin.access_token);

    await page.setViewportSize({ width, height: 800 });
    await signIn(page, admin);
    await page.goto('/organization');
    const start = page.getByRole('button', { name: 'New team' });
    await start.focus();
    await page.keyboard.press('Enter');
    const form = page.getByRole('form', { name: 'New team' });
    await expect(form.getByLabel('Name of the team')).toBeFocused();
    await page.keyboard.type(TEAM);
    await form.getByLabel('Role').selectOption('operator');
    await form.getByLabel('All clusters, including ones added later').uncheck();
    await form.getByLabel(THEIRS).check();
    await form.getByLabel('Oli Operator').check();
    await form.getByRole('button', { name: 'See what changes' }).click();
    await expect(form.getByText(`member-${mark}@teams.example: Viewer to Operator. Clusters, before: All. After: All. Operator of: ${THEIRS}`)).toBeVisible();
    const create = form.getByRole('button', { name: 'Create the team' });
    await expect(create).toBeFocused();
    await check(page);
    await create.click();
    await expect(form).toHaveCount(0);
    await expect(start).toBeFocused();
    await expect(page.getByRole('row', { name: new RegExp(`^${TEAM}`) })).toContainText('Oli Operator');
    await expect(page.getByText(`from ${TEAM}`)).toBeVisible();
    await expect(page.getByRole('button', { name: 'Choose the clusters Oli Operator sees' })).toHaveCount(0);
    await check(page);

    // The member was signed in all along.
    const theirs = await browser.newContext({ baseURL: testInfo.project.use.baseURL, viewport: { width, height: 800 }, extraHTTPHeaders: { 'X-Forwarded-For': `198.19.1.${width % 250}` } });
    const view = await theirs.newPage();
    await signIn(view, member);
    for (const [name, buttons] of [[THEIRS, 1], [OTHER, 0]]) {
      await view.goto(`/clusters?cluster=${ids[name]}`);
      await expect(view.getByRole('dialog').getByRole('heading', { name })).toBeVisible();
      await expect(view.getByRole('dialog').getByRole('button', { name: 'Remove cluster' })).toHaveCount(buttons);
      const asked = await request.post(`${API}/clusters/${ids[name]}/ai-scan?auto_heal=false`, { headers: { Authorization: `Bearer ${member.access_token}` } });
      expect(asked.status()).toBe(buttons ? 200 : 404);
    }
    await view.goto('/clusters');
    await expect(view.getByRole('button', { name: `Open ${OTHER}` })).toBeVisible();
    await expect(view.getByRole('button', { name: 'Connect a cluster' })).toHaveCount(0);
    await theirs.close();

    await page.getByRole('button', { name: `Delete ${TEAM}` }).click();
    const gone = page.getByRole('form', { name: `Delete ${TEAM}` });
    await expect(gone.getByText('This changes what 1 person may do:')).toBeVisible();
    await check(page);
    await gone.getByRole('button', { name: 'Delete the team' }).click();
    await expect(page.getByRole('button', { name: `Delete ${TEAM}` })).toHaveCount(0);
    await expect(page.getByText('from Everybody')).toBeVisible();
  });
}
