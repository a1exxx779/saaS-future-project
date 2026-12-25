// @ts-check
// Audit v4 item 11, part A: the app shell (navigation, header, fleet banner) on phones, tablets and desktops.
const { test, expect } = require('@playwright/test');

const API = 'http://127.0.0.1:8000';
const PHONE = { width: 390, height: 844 };
const TABLET = { width: 1024, height: 768 };

let token = '';
let user = '';

test.beforeAll(async ({ request }) => {
  const email = 'e2e-operator@zelqora.io';
  const password = 'ZelqoraE2EPassword2026!';
  await request.post(`${API}/api/v1/auth/register`, { data: { email, password, full_name: 'E2E Operator' } });
  const login = await request.post(`${API}/api/v1/auth/login`, { data: { email, password } });
  expect(login.status()).toBe(200);
  const data = await login.json();
  token = data.access_token;
  user = JSON.stringify(data.user);

  // The fleet banner shows once there is a cluster. A demo one doesn't count towards the plan's limit.
  const headers = { Authorization: `Bearer ${token}` };
  if ((await (await request.get(`${API}/api/v1/clusters`, { headers })).json()).length === 0) {
    expect((await request.post(`${API}/api/v1/clusters`, { headers, data: { name: 'E2E demo', is_mock: true } })).status()).toBe(200);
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

/** The page is no wider than the window, and the header and banner fit inside it. */
async function expectShellFits(page) {
  const { innerWidth, headerRight, bannerRight } = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    headerRight: document.querySelector('.app-header-container')?.getBoundingClientRect().right ?? 0,
    bannerRight: document.querySelector('.stats-banner')?.getBoundingClientRect().right ?? 0,
  }));
  expect(headerRight).toBeLessThanOrEqual(innerWidth);
  expect(bannerRight).toBeLessThanOrEqual(innerWidth);
}

test.describe('phone (390 px)', () => {
  test.use({ viewport: PHONE });

  test('the Overview fits the screen, with the fleet banner and no sidebar in the way', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('heading', { level: 1, name: 'Fleet Overview' })).toBeVisible();
    await expect(page.locator('.stats-banner')).toBeVisible();
    await expect(page.locator('#app-sidebar')).toBeHidden();
    await expectShellFits(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(PHONE.width);
  });

  test('the menu button opens the navigation drawer, which closes after choosing a page', async ({ page }) => {
    await page.goto('/');
    const toggle = page.getByRole('button', { name: 'Open navigation' });
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await toggle.click();
    await expect(page.locator('#app-sidebar')).toBeVisible();
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');

    await page.locator('.sidebar-item').filter({ hasText: 'APPROVALS' }).click();
    await expect(page).toHaveURL(/\/approvals$/);
    await expect(page.getByRole('heading', { level: 1, name: 'Approvals' })).toBeVisible();
    await expect(page.locator('#app-sidebar')).toBeHidden();
    // The fleet banner is on the Overview only.
    await expect(page.locator('.stats-banner')).toHaveCount(0);
  });

  test('Escape and a tap outside close the drawer', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: 'Open navigation' }).click();
    await expect(page.locator('#app-sidebar')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('#app-sidebar')).toBeHidden();

    await page.getByRole('button', { name: 'Open navigation' }).click();
    await page.locator('.nav-backdrop').click({ position: { x: 360, y: 400 } });
    await expect(page.locator('#app-sidebar')).toBeHidden();
  });

  test('the header tools are in the More menu', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: 'More tools' }).click();
    await page.getByRole('menuitem', { name: 'Docs & Setup' }).click();
    await expect(page.getByText('Setup guide', { exact: true })).toBeVisible();
  });

  // Each on-call page's own content: responsive_pages.spec.js.
});

test.describe('tablet (1024 px)', () => {
  test.use({ viewport: TABLET });

  test('the sidebar is an icon rail and the header tools keep their names', async ({ page }) => {
    await page.goto('/clusters');
    const rail = page.locator('#app-sidebar');
    await expect(rail).toBeVisible();
    expect((await rail.boundingBox())?.width).toBeLessThanOrEqual(80);
    await expect(page.getByRole('link', { name: 'Approvals' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Terminal' })).toBeVisible();
    await expect(page.getByRole('heading', { level: 1, name: 'Clusters' })).toBeVisible();
    await expectShellFits(page);
  });
});

test.describe('desktop', () => {
  test('the sidebar collapses to the rail and stays collapsed after a reload', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: 'Collapse sidebar' }).click();
    await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible();
    await page.reload();
    const width = async () => (await page.locator('#app-sidebar').boundingBox())?.width ?? 0;
    await expect.poll(width).toBeLessThanOrEqual(80);
    await page.getByRole('button', { name: 'Expand sidebar' }).click();
    await expect.poll(width).toBeGreaterThan(200);
  });

  test('the header is one row and the whole menu shows without scrolling', async ({ page }) => {
    for (const width of [1200, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/organization');
      await expect(page.locator('.header-title')).toHaveText('Organization');
      const height = await page.locator('.app-header-container').evaluate((el) => el.getBoundingClientRect().height);
      expect(height, `header at ${width} px`).toBeLessThan(50);
      const [content, shown] = await page.locator('.sidebar-menu').evaluate((el) => [el.scrollHeight, el.clientHeight]);
      expect(content).toBeLessThanOrEqual(shown);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
  });

  test("on a low window the menu scrolls to the current page's entry", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 500 });
    await page.goto('/settings');
    await expect(page.locator('.sidebar-item.active')).toHaveText('Settings');
    await expect(page.locator('.sidebar-item.active')).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('button', { name: 'Collapse sidebar' })).toBeInViewport({ ratio: 1 });
  });

  test('the fleet banner is one row', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.stats-banner')).toBeVisible();
    const tops = await page.locator('.stats-banner .stat-card').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
    expect(tops).toHaveLength(5);
    expect(new Set(tops).size).toBe(1);
  });
});
