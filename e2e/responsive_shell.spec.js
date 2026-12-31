// @ts-check
// Audit v4 item 11, part A: the app shell (navigation, header, fleet banner) on phones, tablets and desktops.
const { test, expect } = require('./visitor');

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

/** The page is no wider than the window, and the header and the page's panels fit inside it. */
async function expectShellFits(page) {
  const { innerWidth, headerRight, panelsRight } = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    headerRight: document.querySelector('.app-header-container')?.getBoundingClientRect().right ?? 0,
    panelsRight: Math.max(0, ...[...document.querySelectorAll('.zq-page-card')].map((panel) => panel.getBoundingClientRect().right)),
  }));
  expect(headerRight).toBeLessThanOrEqual(innerWidth);
  expect(panelsRight).toBeLessThanOrEqual(innerWidth);
}

test.describe('phone (390 px)', () => {
  test.use({ viewport: PHONE });

  test('the Overview fits the screen, with its answer on the first screen and no sidebar in the way', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('heading', { level: 1, name: 'Overview' })).toBeVisible();
    await expect(page.locator('#attention-title')).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('region', { name: 'Clusters' })).toBeVisible();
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
    await expect(page.locator('#attention-title')).toHaveCount(0); // the Overview's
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

  test('every tab of a menu entry is in sight, and big enough for a finger', async ({ page }) => {
    for (const width of [320, PHONE.width]) {
      await page.setViewportSize({ width, height: PHONE.height });
      await page.goto('/resources');
      const tabs = page.getByRole('navigation', { name: 'Clusters: pages' });
      await expect(tabs.getByRole('link', { name: 'Resources' })).toHaveAttribute('aria-current', 'page');
      const boxes = await tabs.getByRole('link').evaluateAll((links) => links.map((link) => ({
        name: link.textContent, height: link.getBoundingClientRect().height, left: link.getBoundingClientRect().left, right: link.getBoundingClientRect().right, cut: link.scrollWidth > link.clientWidth,
      })));
      expect(boxes).toHaveLength(6);
      for (const { name, height, left, right, cut } of boxes) {
        expect(height, name).toBeGreaterThanOrEqual(44);
        expect(left, name).toBeGreaterThanOrEqual(0);
        expect(right, name).toBeLessThanOrEqual(width);
        expect(cut, name).toBe(false);
      }
      await tabs.getByRole('link', { name: '3D View' }).click();
      await expect(page).toHaveURL(/\/showcase$/);
    }
  });

  test('the account menu has the tools, big enough for a finger', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: /account and tools$/ }).click();
    const items = page.getByRole('menuitem');
    await expect(items.last()).toHaveText('Sign out');
    for (const box of await items.evaluateAll((all) => all.map((item) => item.getBoundingClientRect().toJSON()))) {
      expect(box.height).toBeGreaterThanOrEqual(44);
      expect(box.left).toBeGreaterThanOrEqual(0);
      expect(box.right).toBeLessThanOrEqual(PHONE.width);
    }
    await page.getByRole('menuitem', { name: 'Security checks' }).click();
    await expect(page.getByRole('dialog')).toBeVisible();
  });

  // Each on-call page's own content: responsive_pages.spec.js.
});

test.describe('tablet (1024 px)', () => {
  test.use({ viewport: TABLET });

  test('the sidebar is an icon rail and the account menu keeps its name', async ({ page }) => {
    await page.goto('/clusters');
    const rail = page.locator('#app-sidebar');
    await expect(rail).toBeVisible();
    expect((await rail.boundingBox())?.width).toBeLessThanOrEqual(80);
    await expect(page.getByRole('link', { name: 'Approvals' })).toBeVisible();
    await expect(page.getByRole('button', { name: /account and tools$/ })).toBeVisible();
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

  test('the answer, its button and the clusters are on the first screen, side by side', async ({ page }) => {
    await page.route(/\/api\/v1\/clusters(\?.*)?$/, (route) => route.fulfill({
      json: ['eu', 'us', 'lab'].map((name, i) => ({
        cluster_id: `c-${i}`, name, provider: 'EKS', overall_status: i ? 'Healthy' : 'Offline', total_nodes: 2, ready_nodes: 2, total_pods: 9, problematic_pods_count: 0,
        last_checked_at: `${new Date(Date.now() - (i ? 0 : 3_600_000)).toISOString().slice(0, 19).replace('T', ' ')} UTC`, connection_mode: 'agent-push', is_mock: false,
      })),
    }));
    await page.goto('/');
    const [title, button] = [page.locator('#attention-title'), page.getByRole('main').locator('.btn-primary')];
    await expect(button).toBeInViewport({ ratio: 1 });
    const [words, press] = await Promise.all([title.boundingBox(), button.boundingBox()]);
    expect(press.x).toBeGreaterThanOrEqual(words.x + words.width);
    expect(Math.abs(press.y - words.y)).toBeLessThan(40);
    const tiles = page.locator('.zq-state');
    await expect(tiles).toHaveCount(3);
    await expect(tiles.last()).toBeInViewport({ ratio: 1 });
    const tops = await tiles.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
  });
});
