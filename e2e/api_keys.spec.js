// @ts-check
// Growth item 4, part A: an admin makes a key for one cluster with the keyboard, a script reads with it, and it is withdrawn.
const { test, expect } = require('./visitor');
const AxeBuilder = require('@axe-core/playwright').default;

const API = 'http://127.0.0.1:8000/api/v1';
const PUBLIC = 'http://127.0.0.1:8000/api/public/v1';
const PASSWORD = 'ZelqoraE2EPassword2026!';
const THEIRS = 'payments-production-europe-central';
const OTHER = 'board-room-production-europe-west';
const NAME = 'Grafana board on the wall of the operations room';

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
  test(`a key reads its own cluster until it is withdrawn, at ${width} px`, async ({ page, request }) => {
    const account = { email: `admin-${width}-${Date.now()}@keys.example`, password: PASSWORD };
    const post = async (path, data, token) => {
      const res = await request.post(`${API}${path}`, { data, headers: token ? { Authorization: `Bearer ${token}` } : {} });
      expect(res.ok(), await res.text()).toBeTruthy();
      return res.json();
    };
    const read = (path, key) => request.get(`${PUBLIC}/${path}`, { headers: { Authorization: `Bearer ${key}` } });
    await post('/auth/register', { ...account, full_name: 'Ada Admin' });
    const admin = await post('/auth/login', account);
    for (const name of [THEIRS, OTHER]) await post('/clusters', { name, is_mock: true }, admin.access_token);

    await page.setViewportSize({ width, height: 800 });
    await signIn(page, admin);
    await page.goto('/data');
    await expect(page.getByText('No keys yet.')).toBeVisible();
    const start = page.getByRole('button', { name: 'New key' });
    await start.focus();
    await page.keyboard.press('Enter');
    const form = page.getByRole('form', { name: 'New key' });
    await expect(form.getByLabel(/^Name/)).toBeFocused();
    await page.keyboard.type(NAME);
    await form.getByLabel('All clusters, including ones added later').uncheck();
    await form.getByLabel(THEIRS).check();
    await check(page);
    await form.getByRole('button', { name: 'Create the key' }).focus();
    await page.keyboard.press('Enter');

    const key = await page.getByTestId('api-key').innerText();
    expect(key).toMatch(/^zq_api_/);
    await expect(start).toBeFocused();
    await expect(page.getByRole('row', { name: new RegExp(NAME) })).toContainText(THEIRS);
    await page.getByText('How to use a key').click();
    await check(page);

    const clusters = await read('clusters', key);
    expect(clusters.status()).toBe(200);
    expect((await clusters.json()).items.map((c) => c.name)).toEqual([THEIRS]);
    expect((await request.get(`${API}/clusters`, { headers: { Authorization: `Bearer ${key}` } })).status()).toBe(401);

    await page.reload();
    await expect(page.getByRole('row', { name: new RegExp(NAME) })).toBeVisible();
    await expect(page.getByTestId('api-key')).toHaveCount(0);
    await page.getByRole('button', { name: `Withdraw ${NAME}` }).click();
    await check(page);
    await page.getByRole('button', { name: `Confirm withdraw ${NAME}` }).click();
    await expect(page.getByText('No keys yet.')).toBeVisible();
    expect((await read('clusters', key)).status()).toBe(401);
  });
}
