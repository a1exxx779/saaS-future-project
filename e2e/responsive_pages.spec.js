// @ts-check
// Audit v4 item 11, part B: the on-call pages (Overview, Clusters, Incidents, Approvals) fit a phone.
const { test, expect } = require('@playwright/test');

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

    test('the Clusters page fits in each view, and the table scrolls inside its card', async ({ page }) => {
      await page.goto('/clusters');
      const views = page.getByRole('group', { name: 'Cluster view' });
      await expect(views).toBeVisible();
      for (const view of ['Cards', 'Table', 'Honeycomb']) {
        const button = views.getByRole('button', { name: view });
        await button.click();
        await expect(button).toHaveAttribute('aria-pressed', 'true');
        expect(await pageWidth(page)).toBeLessThanOrEqual(width);
        if (view === 'Table') {
          const region = page.getByRole('region', { name: 'Clusters table' });
          await expect(region).toBeVisible();
          const box = await region.boundingBox();
          expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(width);
        }
      }
      await expect(page.getByRole('button', { name: '+ Connect Cluster' })).toBeInViewport();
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

    test('the Copilot button is an icon that keeps its name', async ({ page }) => {
      await page.goto('/');
      const fab = page.getByRole('button', { name: 'AI SRE Copilot' });
      await expect(fab).toBeVisible();
      expect((await fab.boundingBox())?.width ?? 999).toBeLessThan(64);
    });
  });
}
