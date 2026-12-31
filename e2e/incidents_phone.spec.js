// @ts-check
// UX item 6: reading incidents and long lists on a phone, with the same made-up answers on every width.
const AxeBuilder = require('@axe-core/playwright').default;
const { test, expect } = require('./visitor');

const API = 'http://127.0.0.1:8000';
const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const NAMES = [['OOMKilled', 'checkout-6d9f7c8b5-q2w4e'], ['CrashLoopBackOff', 'invoice-worker-0'], ['ImagePullBackOff', 'search-api-55b8d9c7f4-9xk2p']];
const INCIDENTS = Array.from({ length: 9 }, (_, i) => ({
  id: `inc-${i}`, cluster_id: 'c-1', cluster_name: 'prod-eu-central', issue_type: NAMES[i % 3][0], pod_name: NAMES[i % 3][1], namespace: 'shop',
  severity: i % 2 ? 'WARNING' : 'CRITICAL', message: 'Container checkout was killed: out of memory.', status: 'ACTIVE', assigned_to: 'unassigned',
  created_at: ago(20 + i * 40), resolved_at: null, latest_fix: i ? null : { action_type: 'scale_memory', runbook_name: null, status: 'PENDING_APPROVAL' },
  planned_fix: i ? { action_type: 'rollback', measuring: false, out_of_date: false } : null,
}));
const FIX = {
  action_id: 'a1', cluster_id: 'c-1', cluster_name: 'prod-eu-central', pod_name: INCIDENTS[0].pod_name, namespace: 'shop', action_type: 'scale_memory',
  status: 'PENDING_APPROVAL', reason: 'Raises the memory limit from 512 MB to 768 MB.', proposed_command: 'kubectl -n shop set resources deployment/checkout --limits=memory=768Mi',
};
const DETAIL = {
  ...INCIDENTS[0], timeline: [{ id: 'e1', event_type: 'DETECTED', details: 'status=OOMKilled, restarts=7', ts: ago(20) }], changes_before: [],
  fixes: [FIX], postmortem_markdown: '', pod_report: { reported_at: ago(0), is_demo: false, out_of_date: false, issue: {
    pod_name: INCIDENTS[0].pod_name, namespace: 'shop', status: 'OOMKilled', restart_count: 7, container_name: 'checkout', image: 'registry.example.com/shop/checkout:2.4.1',
    log_tail: Array.from({ length: 30 }, (_, i) => `INFO cart cache holds ${i * 9000} entries`).join('\n'),
  } },
};
const CLUSTERS = ['prod-eu-central', 'prod-us-east', 'staging', 'edge-lisbon'].map((name, i) => ({
  cluster_id: `c-${i + 1}`, name, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 6, ready_nodes: 6, total_pods: 84, problematic_pods_count: 0,
  last_checked_at: `${ago(0).slice(0, 19).replace('T', ' ')} UTC`, connection_mode: 'agent-push', is_mock: false, agent_version: '1.24.0',
}));

let session = { token: '', user: '' };
test.beforeAll(async ({ request }) => {
  const account = { email: 'e2e-phone@zelqora.io', password: 'ZelqoraE2EPassword2026!' };
  await request.post(`${API}/api/v1/auth/register`, { data: { ...account, full_name: 'E2E Phone' } });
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
  await page.route('**/api/v1/incidents/summary?*', (route) => route.fulfill({ json: {
    open: 9, resolved: 41, namespaces: ['shop'], clusters: [{ id: 'c-1', name: 'prod-eu-central' }], owners: [],
  } }));
  await page.route('**/api/v1/incidents/inc-0', (route) => route.fulfill({ json: DETAIL }));
});

const wide = (page) => page.evaluate(() => document.documentElement.scrollWidth);
const heights = (rows) => rows.evaluateAll((all) => all.map((row) => row.getBoundingClientRect().height));

for (const width of [320, 390]) {
  test.describe(`phone (${width} px)`, () => {
    test.use({ viewport: { width, height: 640 } });

    test('the first incidents are on the first screen, with the filters folded away', async ({ page }) => {
      await page.goto('/incidents');
      const rows = page.getByRole('table').locator('tbody tr');
      await expect(rows).toHaveCount(9);
      await expect(rows.nth(0)).toBeInViewport({ ratio: 1 });
      await expect(rows.nth(1)).toBeInViewport({ ratio: 1 });
      // All of it without a press: how serious, since when, what, where and the fix.
      for (const text of ['Critical', 'Open for 20 min', 'Ran out of memory', 'OOMKilled', 'prod-eu-central', 'Raise the memory limit', 'Waiting for approval']) {
        await expect(rows.nth(0).getByText(text, { exact: true })).toBeInViewport({ ratio: 1 });
      }
      const cluster = page.getByRole('combobox', { name: 'Cluster' });
      await expect(cluster).toBeHidden();

      const filters = page.getByRole('button', { name: /^Filters/ });
      await filters.focus();
      await page.keyboard.press('Enter');
      await expect(cluster).toBeVisible();
      await cluster.selectOption({ label: 'prod-eu-central' });
      await filters.press('Enter');
      await expect(cluster).toBeHidden();
      await expect(filters).toHaveText(/Filters \(1\)/);
      await expect(page.getByText('Cluster: prod-eu-central.')).toBeVisible();
      await expect(page).toHaveURL(/cluster_id=c-1/);
      expect(await wide(page)).toBe(width);
      await page.getByRole('button', { name: 'Clear filters' }).click();
      await expect(filters).toHaveText(/Filters$/);
    });

    test('the open fix is named at the bottom while reading, and one press away', async ({ page }) => {
      await page.goto('/incidents?incident=inc-0');
      const see = page.getByRole('button', { name: 'See the fix' });
      const approve = page.getByRole('button', { name: 'Approve' });
      await expect(see).toBeInViewport({ ratio: 1 });
      await expect(approve).not.toBeInViewport();
      const tall = await page.evaluate(() => document.documentElement.scrollHeight);
      const axe = await new AxeBuilder({ page }).include('main').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
      expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);

      await see.click();
      await expect(approve).toBeInViewport({ ratio: 1 });
      await expect(see).toBeHidden(); // it covers nothing of the fix
      await expect(page.locator('#incident-step-3')).toBeFocused();
      await page.keyboard.press('Tab'); // the command and the dry run, one press away
      await expect(page.getByText('Show the details: command')).toBeFocused();
      await page.keyboard.press('Tab');
      await expect(approve).toBeFocused();
      expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBe(tall); // nothing jumped

      // Folded, the page ends within sight of the fix; with the copilot and the timeline open it doesn't.
      await page.getByText('Ask the copilot about this incident').click();
      await page.getByText('Timeline (1)').click();
      await expect(page.getByRole('region', { name: 'Ask the copilot' })).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await expect(see).toBeInViewport({ ratio: 1 });
      const [last, bar] = await Promise.all([page.getByRole('button', { name: 'Download postmortem' }).boundingBox(), page.locator('.zq-inc-fixbar').boundingBox()]);
      expect((last?.y ?? 999) + (last?.height ?? 0)).toBeLessThanOrEqual(bar?.y ?? 0); // at the end it lies under the page, not over it
      expect(await wide(page)).toBe(width);
    });

    test('the bar never covers what the keyboard reaches', async ({ page }) => {
      await page.goto('/incidents?incident=inc-0');
      await expect(page.getByRole('button', { name: 'See the fix' })).toBeVisible();
      await page.getByRole('link', { name: 'All incidents' }).focus();
      let stops = 0;
      for (let i = 0; i < 12; i += 1) {
        await page.keyboard.press('Tab');
        const covered = await page.evaluate(() => {
          const el = document.activeElement;
          const bar = document.querySelector('.zq-inc-fixbar');
          if (!el || !bar || bar.contains(el) || !el.closest('article')) return null;
          if (getComputedStyle(bar).visibility === 'hidden') return false;
          return el.getBoundingClientRect().top >= bar.getBoundingClientRect().top;
        });
        if (covered === null) continue;
        stops += 1;
        expect(covered).toBe(false);
      }
      expect(stops).toBeGreaterThan(3);
    });

    test('two clusters fit where one did, the figures are one press away, and nothing here removes a cluster', async ({ page }) => {
      await page.goto('/clusters');
      const rows = page.getByRole('table', { name: 'Clusters' }).locator('tbody tr');
      await expect(rows).toHaveCount(4);
      expect(Math.max(...await heights(rows))).toBeLessThan(140); // 295 with a column under the other, 200 with nine columns
      const cells = rows.first().getByRole('cell');
      await expect(cells).toHaveCount(4);
      for (const text of ['Healthy', 'None reported', 'Just now']) await expect(cells.filter({ hasText: text }).first()).toBeVisible();
      await page.getByRole('button', { name: 'Show all details' }).click();
      expect(Math.max(...await heights(rows))).toBeLessThan(200);
      for (const text of ['Healthy', 'None reported', '84', '6 of 6', 'AWS EKS', 'Just now', 'v1.24.0']) await expect(cells.filter({ hasText: text }).first()).toBeVisible();
      const [failing, pods] = await Promise.all([cells.nth(4).boundingBox(), cells.nth(5).boundingBox()]);
      expect(pods?.y).toBe(failing?.y); // side by side
      expect(await wide(page)).toBe(width);

      const connect = await page.getByRole('button', { name: 'Connect a cluster' }).boundingBox();
      const table = await page.getByRole('table', { name: 'Clusters' }).boundingBox();
      expect(connect?.y ?? 999).toBeLessThan(table?.y ?? 0);
      await expect(page.getByRole('button', { name: /remove/i })).toHaveCount(0);
    });
  });
}

test('a larger screen folds the filters too, and has no bar', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 640 });
  await page.goto('/incidents');
  const filters = page.getByRole('button', { name: /^Filters/ });
  await expect(page.getByRole('combobox')).toHaveCount(0);
  await filters.click();
  for (const label of ['Open during', 'Cluster', 'Namespace', 'Severity', 'Owner']) await expect(page.getByRole('combobox', { name: label })).toBeVisible();
  await page.getByRole('combobox', { name: 'Severity' }).selectOption('CRITICAL');
  await expect(page.getByRole('button', { name: 'Clear filters' })).toBeVisible();
  await expect(page.getByText('Severity: Critical.')).toBeHidden(); // the filter itself says it
  await filters.click();
  await expect(page.getByText('Severity: Critical.')).toBeVisible();
  await page.goto('/incidents?incident=inc-0');
  await expect(page.getByRole('region', { name: 'The fix' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'See the fix' })).toBeHidden();
});
