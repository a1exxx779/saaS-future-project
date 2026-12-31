// @ts-check
// UX item 7, part B: while a page loads it stands still, and what it loads comes where its shape was.
const AxeBuilder = require('@axe-core/playwright').default;
const { test, expect } = require('./visitor');

const API = 'http://127.0.0.1:8000';
const now = () => `${new Date().toISOString().slice(0, 19).replace('T', ' ')} UTC`;
const CLUSTERS = ['prod-eu', 'staging'].map((name, i) => ({
  cluster_id: `c-${i + 1}`, name, provider: 'AWS EKS', overall_status: i ? 'Healthy' : 'Warning', total_nodes: 6, ready_nodes: 6, total_pods: 84, problematic_pods_count: i ? 0 : 3,
  last_checked_at: now(), connection_mode: 'agent-push', is_mock: false,
}));
const INCIDENTS = Array.from({ length: 5 }, (_, i) => ({
  id: `inc-${i}`, cluster_id: 'c-1', cluster_name: 'prod-eu', issue_type: `Problem${i + 1}`, pod_name: `checkout-${i}`, namespace: 'shop', severity: 'CRITICAL',
  message: 'It stopped.', status: 'ACTIVE', assigned_to: 'unassigned', created_at: new Date(Date.now() - 3_600_000).toISOString(), resolved_at: null,
}));
const NODES = Array.from({ length: 12 }, (_, i) => ({
  cluster_id: 'c-1', cluster_name: 'prod-eu', name: `node-${i}`, status: 'Ready', role: 'worker', kubelet_version: 'v1.31.4', cpu_cores: 4, memory_gb: 16,
}));

const DAYS = Array.from({ length: 30 }, (_, i) => ({ date: new Date(Date.now() - (29 - i) * 86_400_000).toISOString().slice(0, 10), detected: i % 7, resolved: i % 5 }));
const REPORT = {
  window_days: 30, generated_at: now(), clusters_breakdown: [], incidents_per_day: DAYS, methodology: 'Measured from the reports of the agents.',
  executive_summary: {
    incident_free_pct: 98.2, active_incidents: 5, incidents_resolved: 80, incidents_unmeasured: 0, mean_time_to_recover_seconds: 640, remediation_success_rate_pct: 90,
    remediations_completed: 9, remediations_failed: 1,
  },
};

let session = { token: '', user: '' };
test.beforeAll(async ({ request }) => {
  const account = { email: 'e2e-loading@zelqora.io', password: 'ZelqoraE2EPassword2026!' };
  await request.post(`${API}/api/v1/auth/register`, { data: { ...account, full_name: 'E2E Loading' } });
  const login = await request.post(`${API}/api/v1/auth/login`, { data: account });
  expect(login.status()).toBe(200);
  const data = await login.json();
  session = { token: data.access_token, user: JSON.stringify(data.user) };
});

/** Opens a page whose answers wait until `answer()`. `status`: what the lists then answer. */
async function openSlowly(page, path, { width = 1280, status = 200 } = {}) {
  let answer = () => {};
  const asked = new Promise((resolve) => { answer = () => resolve(undefined); });
  const reply = (json) => async (route) => { await asked; await route.fulfill(status === 200 ? { json } : { status, json: { detail: 'Busy' } }).catch(() => {}); };
  await page.setViewportSize({ width, height: 800 });
  await page.addInitScript(({ token, user }) => {
    for (const key of ['zelqora_hide_splash', 'zelqora_audio_muted', 'zelqora_tour_seen']) localStorage.setItem(key, 'true');
    localStorage.setItem('zelqora_token', token);
    localStorage.setItem('zelqora_user', user);
    /** @type {any} */ (window).moved = 0;
    new PerformanceObserver((list) => list.getEntries().forEach((e) => { /** @type {any} */ (window).moved += /** @type {any} */ (e).value; })).observe({ type: 'layout-shift' });
  }, session);
  await page.route(/\/api\/v1\/(org|settings|remediations|reports|cost-radar|runbooks|audit)/, async (route) => { await asked; await route.continue().catch(() => {}); });
  await page.route(/\/api\/v1\/clusters(\?.*)?$/, (route) => route.fulfill({ json: CLUSTERS }));
  await page.route('**/api/v1/incidents?*', reply(INCIDENTS));
  await page.route('**/api/v1/incidents/summary?*', reply({ open: 5, resolved: 0, namespaces: ['shop'], clusters: [], owners: [] }));
  await page.route('**/api/v1/fleet/nodes?*', reply({ items: NODES, total: 12, counts: { healthy: 12, critical: 0 } }));
  await page.route('**/api/v1/fleet/failing-pods?*', reply({ items: [], total: 0, counts: {} }));
  await page.route('**/api/v1/reports/fleet-summary?format=json', reply(REPORT));
  await page.goto(path);
  return answer;
}

const PAGES = [
  { path: '/', words: 'Looking for failures, incidents and waiting fixes…', there: (page) => page.getByRole('link', { name: 'Problem1', exact: true }) },
  { path: '/incidents', words: 'Loading incidents…', there: (page) => page.getByRole('link', { name: 'Problem1', exact: true }) },
  { path: '/nodes', words: 'Loading the nodes…', there: (page) => page.getByRole('cell', { name: 'node-1', exact: true }) },
  { path: '/costs', words: 'Loading the idle costs…', there: (page) => page.getByText('Estimated idle cost') },
  { path: '/reports', words: 'Loading the report…', there: (page) => page.getByText('Incident-free time').first() },
  { path: '/organization', words: 'Loading the members…', there: (page) => page.getByRole('cell', { name: /E2E Loading/ }).first() },
  { path: '/sign-in', words: 'Loading the OIDC settings…', there: (page) => page.getByRole('button', { name: /OIDC/ }) },
  { path: '/plan', words: 'Loading the plan…', there: (page) => page.getByRole('heading', { name: /^Plan: / }) },
];

for (const { path, words, there } of PAGES) {
  for (const width of [1280, 390, 320]) {
    test(`${path} at ${width} px stands still while it loads, and doesn't jump when it has`, async ({ page }) => {
      const answer = await openSlowly(page, path, { width });
      const status = page.getByRole('status').filter({ hasText: words });
      await expect(status).toBeVisible();
      await expect(page.locator('.zq-ph').first()).toHaveCSS('opacity', '1');
      await page.evaluate(() => document.fonts.ready);
      await page.waitForTimeout(1000); // what is below waits no longer than this
      const running = () => page.evaluate(() => document.querySelector('#page')?.getAnimations({ subtree: true }).filter((a) => a.playState === 'running').length);
      await expect.poll(running, { timeout: 900 }).toBe(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      const axe = await new AxeBuilder({ page }).include('#page').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
      expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);

      await page.evaluate(() => { /** @type {any} */ (window).moved = 0; });
      answer();
      await expect(there(page)).toBeVisible();
      await expect(status).toHaveCount(0);
      await page.waitForTimeout(400);
      expect(await page.evaluate(() => /** @type {any} */ (window).moved)).toBeLessThan(0.1); // what browsers call good
    });
  }
}

test('the first row comes where the first shape was', async ({ page }) => {
  const answer = await openSlowly(page, '/nodes');
  const shape = page.getByRole('region', { name: 'Nodes', exact: true }).locator('.zq-ph tbody tr').first();
  await expect(shape).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  const before = await shape.boundingBox();
  answer();
  const row = page.getByRole('row').filter({ hasText: 'node-0' });
  await expect(row).toBeVisible();
  const after = await row.boundingBox();
  expect(Math.abs((after?.y || 0) - (before?.y || 0))).toBeLessThan(12);
});

test('a failure takes the place of the shapes', async ({ page }) => {
  const answer = await openSlowly(page, '/nodes', { status: 503 });
  await expect(page.getByRole('status').filter({ hasText: 'Loading the nodes…' })).toBeVisible();
  answer();
  await expect(page.getByRole('alert').filter({ hasText: 'Couldn’t load the nodes' })).toBeVisible();
  await expect(page.locator('.zq-ph')).toHaveCount(0);
});

test('with reduced motion the shapes show too', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await openSlowly(page, '/nodes', { width: 390 });
  await expect(page.getByRole('status').filter({ hasText: 'Loading the nodes…' })).toBeVisible();
  await expect(page.locator('.zq-ph')).toHaveCSS('opacity', '1');
});
