// @ts-check
// Audit v4 item 11, part B: the on-call pages (Overview, Clusters, Incidents, Approvals) fit a phone.
const { test, expect } = require('./visitor');

const API = 'http://127.0.0.1:8000';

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
});

test.beforeEach(async ({ page }) => {
  await page.addInitScript(({ t, u }) => {
    localStorage.setItem('zelqora_hide_splash', 'true');
    localStorage.setItem('zelqora_audio_muted', 'true');
    localStorage.setItem('zelqora_token', t);
    localStorage.setItem('zelqora_user', u);
  }, { t: token, u: user });
});

const pageWidth = (page) => page.evaluate(() => document.documentElement.scrollWidth);

const PENDING_APPROVAL = {
  action_id: 'e2e-pending-1',
  status: 'PENDING_APPROVAL',
  action_type: 'scale_memory',
  namespace: 'payments-production-eu-west',
  pod_name: 'payment-processor-api-gateway-7b89f5d69-x92kl',
  cluster_name: 'Production US-East Primary',
  reason: 'OOMKilled 4 times in 10 minutes; raise the memory limit from 512Mi to 768Mi.',
  proposed_command:
    'kubectl -n payments-production-eu-west set resources deployment/payment-processor-api-gateway --limits=memory=768Mi',
};

for (const width of [360, 390]) {
  test.describe(`phone (${width} px)`, () => {
    test.use({ viewport: { width, height: 844 } });

    for (const route of ['/', '/incidents', '/approvals']) {
      test(`${route} has no horizontal overflow`, async ({ page }) => {
        await page.goto(route);
        await expect(page.locator('.header-title')).toBeVisible();
        await page.waitForLoadState('networkidle');
        expect(await pageWidth(page)).toBeLessThanOrEqual(width);
      });
    }

    test('the Incidents page fits with long names, in the list and in one incident', async ({ page }) => {
      const incident = {
        id: 'e2e-inc-1', cluster_id: 'c-e2e', cluster_name: 'Production US-East Primary', issue_type: 'CreateContainerConfigError',
        namespace: PENDING_APPROVAL.namespace, pod_name: PENDING_APPROVAL.pod_name, severity: 'WARNING', status: 'ACTIVE',
        message: `secret "${'payments-database-credentials-'.repeat(4)}" not found`, assigned_to: 'first.lastname-oncall@operations.example.com',
        created_at: '2026-12-01T08:00:00Z', resolved_at: null,
      };
      const summary = { open: 120, resolved: 3400, namespaces: [incident.namespace], clusters: [], owners: [incident.assigned_to] };
      const timeline = [{ id: 'ev-1', event_type: 'QUEUED', details: `action=scale_memory, mode=auto, cmd=${PENDING_APPROVAL.proposed_command}`, ts: '2026-12-01T08:01:00Z' }];
      await page.route('**/api/v1/incidents?*', (route) => route.fulfill({ json: [incident] }));
      await page.route('**/api/v1/incidents/summary?*', (route) => route.fulfill({ json: summary }));
      await page.route('**/api/v1/incidents/e2e-inc-1', (route) => route.fulfill({ json: {
        ...incident, timeline, postmortem_markdown: '', changes_before: [], fixes: [{ ...PENDING_APPROVAL, cluster_id: 'c-e2e' }],
        pod_report: { reported_at: new Date().toISOString(), is_demo: false, out_of_date: false, issue: {
          pod_name: incident.pod_name, namespace: incident.namespace, status: incident.issue_type, restart_count: 12, container_name: 'payments-api',
          image: `registry.example.com/${'payments/'.repeat(8)}api@sha256:${'ab12'.repeat(16)}`, log_tail: `error: ${'connection-refused-'.repeat(20)}`,
        } },
      } }));

      await page.goto('/incidents');
      const link = page.getByRole('link', { name: 'Can’t start: a setting is missing or wrong' });
      await expect(link).toBeVisible();
      expect(await pageWidth(page)).toBeLessThanOrEqual(width);
      await link.click();
      await expect(page.getByRole('region', { name: 'The fix' })).toBeVisible();
      expect(await pageWidth(page)).toBeLessThanOrEqual(width);
      const folds = page.getByRole('article').locator('summary');
      for (let i = 0; i < await folds.count(); i += 1) await folds.nth(i).click(); // nothing in them is wider either
      await expect(page.getByRole('article').getByText('Fix queued')).toBeVisible();
      await expect(page.getByRole('region', { name: 'The fix' }).getByRole('button', { name: 'Approve' })).toBeVisible();
      await expect(page.getByRole('region', { name: 'Ask the copilot' })).toBeVisible();
      expect(await pageWidth(page)).toBeLessThanOrEqual(width);
    });

    test('the Clusters page fits, and is sorted from a list', async ({ page }) => {
      await page.goto('/clusters');
      const table = page.getByRole('table', { name: 'Clusters' });
      await expect(table).toBeVisible();
      expect(await pageWidth(page)).toBeLessThanOrEqual(width);
      const box = await table.boundingBox();
      expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(width);
      await expect(page.getByRole('button', { name: 'Connect a cluster' })).toBeInViewport();
      const sort = page.getByRole('combobox', { name: 'Sort by' });
      await expect(sort).toHaveValue('state');
      await sort.selectOption({ label: 'Last report' });
      await expect(sort).toHaveValue('report');
      await expect(table).toBeVisible();
    });

    test('a pending approval wraps a long pod name and keeps Approve and Reject on screen', async ({ page }) => {
      await page.route('**/api/v1/remediations/approvals', (route) => route.fulfill({ json: { approvals: [PENDING_APPROVAL] } }));
      await page.goto('/approvals');
      await expect(page.getByText(PENDING_APPROVAL.pod_name, { exact: false })).toBeVisible();
      expect(await pageWidth(page)).toBeLessThanOrEqual(width);
      for (const name of ['Approve', 'Reject']) {
        const button = page.getByRole('button', { name, exact: true });
        await expect(button).toBeInViewport();
        expect((await button.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
      }
    });

    test('the command palette opens from the search box and fits', async ({ page }) => {
      await page.goto('/');
      const button = page.getByRole('button', { name: 'Go to a page or cluster' });
      const size = await button.boundingBox();
      expect(Math.min(size?.width ?? 0, size?.height ?? 0)).toBeGreaterThanOrEqual(32);
      await button.click();
      const dialog = page.getByRole('dialog', { name: 'Go to a page or cluster' });
      await expect(dialog).toBeVisible();
      await page.getByRole('combobox').fill('a');
      expect(await dialog.evaluate((el) => [...el.querySelectorAll('*')].filter((n) => n.getBoundingClientRect().right > window.innerWidth).length)).toBe(0);
      await page.getByRole('combobox').fill('approvals');
      await page.getByRole('option', { name: /^Approvals/ }).click();
      await expect(page).toHaveURL(/\/approvals$/);
    });

    test('the Copilot button is an icon in the header that keeps its name', async ({ page }) => {
      await page.goto('/faq'); // long, whatever clusters there are
      const button = page.locator('header').getByRole('button', { name: 'Copilot' });
      await expect(button).toBeVisible();
      expect((await button.boundingBox())?.width ?? 999).toBeLessThan(64);
      await expect.poll(() => page.evaluate(() => document.body.scrollHeight / window.innerHeight)).toBeGreaterThan(2);
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await expect(button).not.toBeInViewport(); // it scrolls away with the header instead of covering the page
    });
  });
}
