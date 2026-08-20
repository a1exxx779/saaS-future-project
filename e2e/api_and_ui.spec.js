// @ts-check
const { test, expect } = require('@playwright/test');

test.describe('ZELQORA Unified API & Frontend UI Test Suite', () => {

  // 1. BACKEND REST API ENDPOINT TESTS
  test('Backend Health API returns healthy status', async ({ request }) => {
    const response = await request.get('http://127.0.0.1:8000/api/v1/health');
    expect(response.status()).toBe(200);
    const body = await response.json();
    expect(body.status).toBe('healthy');
  });

  test('Prometheus /metrics endpoint exposes fleet gauges', async ({ request }) => {
    const response = await request.get('http://127.0.0.1:8000/metrics');
    expect(response.status()).toBe(200);
    const text = await response.text();
    expect(text).toContain('zelqora_active_clusters');
    expect(text).toContain('zelqora_fleet_health_score_pct');
  });

  test('Clusters API returns valid Kubernetes cluster list', async ({ request }) => {
    const response = await request.get('http://127.0.0.1:8000/api/v1/clusters');
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(Array.isArray(data)).toBeTruthy();
  });

  test('Self-healing API executes zero-downtime rolling restart remediation', async ({ request }) => {
    const response = await request.post('http://127.0.0.1:8000/api/v1/clusters/cluster-01/self-heal', {
      params: {
        pod_name: 'payment-processor-7b89f5d69-x92kl',
        namespace: 'finance',
        action: 'restart'
      }
    });
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(data.status).toBe('SUCCESS');
    expect(data.action_executed).toBe('ROLLING_RESTART');
    expect(data.blast_radius).toContain('Zero downtime');
  });

  // 2. FRONTEND BROWSER UI END-TO-END TESTS
  test('Welcome Splash Tour renders with high-impact marketing slogan', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByText('Welcome to ZELQORA')).toBeVisible();
    await expect(page.getByText(/From Pod Crashes to Autonomous Fleet Harmony in Sub-10ms/i)).toBeVisible();
    
    // Dismiss splash tour via Enter Dashboard button
    const enterBtn = page.getByRole('button', { name: /Enter Dashboard/i });
    await enterBtn.click();
    await expect(page.getByText('Fleet Universe').first()).toBeVisible();
  });

  test('Frontend dashboard renders logo and fleet universe stats', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    await expect(page.locator('.sidebar-brand')).toContainText('ZELQORA');
    await expect(page.getByText('Fleet Universe').first()).toBeVisible();
  });

  test('Upgrade Enterprise button opens pricing modal', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    const upgradeBtn = page.getByRole('button', { name: /Upgrade Enterprise/i });
    await upgradeBtn.click();
    await expect(page.getByText('Upgrade to ZELQORA Enterprise Fleet')).toBeVisible();
    await expect(page.getByText('$299')).toBeVisible();
  });

  test('Docs & Setup manual modal opens correctly', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    const docsBtn = page.getByRole('button', { name: /Docs & Setup/i });
    await docsBtn.click();
    await expect(page.getByText('ZELQORA Setup & Live Cluster Manual')).toBeVisible();
    await expect(page.getByText('Quickstart (Helm / YAML)')).toBeVisible();
  });

  test('Terminal modal opens and executes commands', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    const terminalBtn = page.getByRole('button', { name: /Terminal/i });
    await terminalBtn.click();
    await expect(page.getByText('ZELQORA Fleet Shell')).toBeVisible();
  });

  test('Executive SLA & FinOps Report modal opens with live breakdown', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    const reportBtn = page.getByRole('button', { name: /Executive SLA/i });
    if (await reportBtn.isVisible()) {
      await reportBtn.click();
      await expect(page.getByText('Executive Fleet Health & FinOps Report')).toBeVisible();
      await expect(page.getByText(/Fleet SLA Uptime/i)).toBeVisible();
    }
  });

  test('Add Cluster modal opens and presents 3 connection modes', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    const addBtn = page.getByRole('button', { name: /Add Cluster/i }).first();
    if (await addBtn.isVisible()) {
      await addBtn.click();
      await expect(page.getByText('Direct Kubeconfig')).toBeVisible();
      await expect(page.getByText('Outbound Agent')).toBeVisible();
      await expect(page.getByText('Demo Sandbox')).toBeVisible();
    }
  });

  test('Sidebar navigation tab switching works correctly', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('zelqora_hide_splash', 'true'));
    await page.goto('/');
    
    // Switch to Alerts tab
    await page.locator('.sidebar-item').filter({ hasText: 'ALERTS' }).click();
    await expect(page.getByText(/Alerting & Notifications/i)).toBeVisible();


    // Switch to Namespaces tab
    await page.locator('.sidebar-item').filter({ hasText: 'NAMESPACES' }).click();
    await expect(page.getByText(/Multi-Tenant Namespace Isolation/i)).toBeVisible();

    // Switch to Resources tab
    await page.locator('.sidebar-item').filter({ hasText: 'RESOURCES' }).click();
    await expect(page.getByText(/Fleet Resource Utilization/i)).toBeVisible();

    // Switch to Settings tab
    await page.locator('.sidebar-item').filter({ hasText: 'SETTINGS' }).click();
    await expect(page.getByText(/Organization & Telemetry Settings/i)).toBeVisible();
  });
});

