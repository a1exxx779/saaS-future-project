// @ts-check
// UX item 7, part A: the app from the keyboard, with real key presses and made-up answers.
const AxeBuilder = require('@axe-core/playwright').default;
const { test, expect } = require('./visitor');

const API = 'http://127.0.0.1:8000';
const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const INCIDENTS = Array.from({ length: 30 }, (_, i) => ({
  id: `inc-${i}`, cluster_id: 'c-1', cluster_name: 'prod-eu', issue_type: `Problem${i + 1}`, pod_name: `checkout-${i}`, namespace: 'shop', severity: 'CRITICAL',
  message: 'It stopped.', status: 'ACTIVE', assigned_to: 'unassigned', created_at: ago(20 + i), resolved_at: null,
}));
const CLUSTERS = ['prod-eu', 'staging'].map((name, i) => ({
  cluster_id: `c-${i + 1}`, name, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 6, ready_nodes: 6, total_pods: 84, problematic_pods_count: 0,
  last_checked_at: `${ago(0).slice(0, 19).replace('T', ' ')} UTC`, connection_mode: 'agent-push', is_mock: false,
}));

let session = { token: '', user: '' };
test.beforeAll(async ({ request }) => {
  const account = { email: 'e2e-keyboard@zelqora.io', password: 'ZelqoraE2EPassword2026!' };
  await request.post(`${API}/api/v1/auth/register`, { data: { ...account, full_name: 'E2E Keyboard' } });
  const login = await request.post(`${API}/api/v1/auth/login`, { data: account });
  expect(login.status()).toBe(200);
  const data = await login.json();
  session = { token: data.access_token, user: JSON.stringify(data.user) };
});

test.beforeEach(async ({ page }) => {
  await page.addInitScript(({ token, user }) => {
    for (const key of ['zelqora_hide_splash', 'zelqora_audio_muted', 'zelqora_tour_seen']) localStorage.setItem(key, 'true');
    localStorage.setItem('zelqora_token', token);
    localStorage.setItem('zelqora_user', user);
  }, session);
  await page.route(/\/api\/v1\/clusters(\?.*)?$/, (route) => route.fulfill({ json: CLUSTERS }));
  await page.route('**/api/v1/incidents?*', (route) => route.fulfill({ json: INCIDENTS }));
  await page.route('**/api/v1/incidents/summary?*', (route) => route.fulfill({ json: { open: 30, resolved: 0, namespaces: ['shop'], clusters: [], owners: [] } }));
  await page.route(/\/api\/v1\/incidents\/inc-\d+$/, (route) => {
    const found = INCIDENTS.find((inc) => route.request().url().endsWith(`/${inc.id}`));
    return route.fulfill({ json: { ...found, timeline: [], changes_before: [], fixes: [], pod_report: null, postmortem_markdown: '' } });
  });
});

const row = (page, n) => page.getByRole('link', { name: `Problem${n}`, exact: true });

test('from the Overview into an incident, back, and on to the next one, without the mouse', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 640 });
  await page.goto('/');
  await expect(page.locator('.header-title')).toHaveText('Overview');
  await page.keyboard.press('g');
  await page.keyboard.press('i');
  await expect(page).toHaveURL(/\/incidents$/);
  await expect(row(page, 1)).toBeVisible();
  await page.keyboard.press('j');
  await page.keyboard.press('j');
  await expect(row(page, 2)).toBeFocused();
  // The whole row is marked, not only its link.
  const colour = (n) => row(page, n).evaluate((el) => getComputedStyle(/** @type {HTMLElement} */ (el.closest('tr'))).backgroundColor);
  expect(await colour(2)).not.toBe(await colour(3));
  const axe = await new AxeBuilder({ page }).include('tr:nth-child(2)').withTags(['wcag2aa']).analyze(); // its texts on that colour
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('article', { name: 'Problem2' })).toBeVisible();
  await page.goBack();
  await expect(row(page, 2)).toBeVisible();
  await page.keyboard.press('j');
  await expect(row(page, 3)).toBeFocused();

  for (let i = 0; i < 40; i += 1) await page.keyboard.press('j'); // the end is the end, and it scrolls along
  await expect(row(page, 30)).toBeFocused();
  await expect(row(page, 30)).toBeInViewport({ ratio: 1 });
  await page.keyboard.press('k');
  await expect(row(page, 29)).toBeFocused();
});

for (const width of [1280, 390]) {
  test(`the first Tab offers to skip the menu (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 });
    await page.goto('/incidents');
    await expect(row(page, 1)).toBeVisible();
    const skip = page.getByRole('link', { name: 'Skip to the content' });
    await expect(skip).not.toBeInViewport();
    await page.keyboard.press('Tab');
    await expect(skip).toBeFocused();
    await expect(skip).toBeInViewport({ ratio: 1 });
    const axe = await new AxeBuilder({ page }).include('.zq-skip').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    expect(axe.violations.map((v) => v.id)).toEqual([]);
    await page.keyboard.press('Enter');
    await expect(skip).not.toBeInViewport();
    await expect(page).toHaveURL(/\/incidents$/);
    await page.keyboard.press('Tab');
    expect(await page.evaluate(() => document.activeElement?.closest('#page') !== null)).toBe(true); // past the menu and the header
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test('typing stays typing', async ({ page }) => {
  await page.goto('/incidents');
  await expect(row(page, 1)).toBeVisible();
  const search = page.getByRole('textbox', { name: /Search clusters/ });
  await search.click();
  await page.keyboard.type('gc?jk');
  await expect(search).toHaveValue('gc?jk');
  await expect(search).toBeFocused();
  await expect(page).toHaveURL(/\/incidents\?q=/);
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

for (const width of [1280, 320]) {
  test(`"?" lists the keys, and they can be turned off for good (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 });
    await page.goto('/incidents');
    await expect(row(page, 1)).toBeVisible();
    await page.keyboard.press('j');
    await page.keyboard.press('?');
    const dialog = page.getByRole('dialog', { name: 'Keyboard shortcuts' });
    await expect(dialog).toContainText('Next row');
    const axe = await new AxeBuilder({ page }).include('[role="dialog"]').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    expect(await dialog.evaluate((el) => [...el.querySelectorAll('*')].filter((n) => n.getBoundingClientRect().right > window.innerWidth).length)).toBe(0);
    await page.keyboard.press('j'); // rests under the dialog
    await page.keyboard.press('Escape');
    await expect(row(page, 1)).toBeFocused();

    await page.keyboard.press('?');
    await dialog.getByRole('checkbox').press('Space');
    await expect(dialog.getByRole('heading', { name: 'In a list (off)' })).toBeVisible();
    const off = await new AxeBuilder({ page }).include('[role="dialog"]').withTags(['wcag2aa']).analyze();
    expect(off.violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    await page.reload();
    await expect(row(page, 1)).toBeVisible();
    for (const key of ['j', '?', 'g', 'c']) await page.keyboard.press(key);
    await expect(page).toHaveURL(/\/incidents$/);
    await expect(row(page, 1)).not.toBeFocused();
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });
}
