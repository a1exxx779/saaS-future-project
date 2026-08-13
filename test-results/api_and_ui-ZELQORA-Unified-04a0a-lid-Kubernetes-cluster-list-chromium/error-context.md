# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: api_and_ui.spec.js >> ZELQORA Unified API & Frontend UI Test Suite >> Clusters API returns valid Kubernetes cluster list
- Location: e2e\api_and_ui.spec.js:22:3

# Error details

```
Error: apiRequestContext.get: connect ECONNREFUSED 127.0.0.1:8000
Call log:
  - → GET http://127.0.0.1:8000/api/v1/clusters
    - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.7922.34 Safari/537.36
    - accept: */*
    - accept-encoding: gzip,deflate,br

```

# Test source

```ts
  1  | // @ts-check
  2  | const { test, expect } = require('@playwright/test');
  3  | 
  4  | test.describe('ZELQORA Unified API & Frontend UI Test Suite', () => {
  5  | 
  6  |   // 1. BACKEND REST API ENDPOINT TESTS
  7  |   test('Backend Health API returns healthy status', async ({ request }) => {
  8  |     const response = await request.get('http://127.0.0.1:8000/api/v1/health');
  9  |     expect(response.status()).toBe(200);
  10 |     const body = await response.json();
  11 |     expect(body.status).toBe('healthy');
  12 |   });
  13 | 
  14 |   test('Prometheus /metrics endpoint exposes fleet gauges', async ({ request }) => {
  15 |     const response = await request.get('http://127.0.0.1:8000/metrics');
  16 |     expect(response.status()).toBe(200);
  17 |     const text = await response.text();
  18 |     expect(text).toContain('zelqora_active_clusters');
  19 |     expect(text).toContain('zelqora_fleet_health_score_pct');
  20 |   });
  21 | 
  22 |   test('Clusters API returns valid Kubernetes cluster list', async ({ request }) => {
> 23 |     const response = await request.get('http://127.0.0.1:8000/api/v1/clusters');
     |                                    ^ Error: apiRequestContext.get: connect ECONNREFUSED 127.0.0.1:8000
  24 |     expect(response.status()).toBe(200);
  25 |     const data = await response.json();
  26 |     expect(Array.isArray(data)).toBeTruthy();
  27 |   });
  28 | 
  29 |   // 2. FRONTEND BROWSER UI END-TO-END TESTS
  30 |   test('Frontend dashboard renders logo and fleet universe stats', async ({ page }) => {
  31 |     await page.goto('/');
  32 |     await expect(page.locator('h1')).toContainText('ZELQORA');
  33 |     await expect(page.getByText('Fleet Universe')).toBeVisible();
  34 |   });
  35 | 
  36 |   test('Upgrade Enterprise button opens pricing modal', async ({ page }) => {
  37 |     await page.goto('/');
  38 |     const upgradeBtn = page.getByRole('button', { name: /Upgrade Enterprise/i });
  39 |     await upgradeBtn.click();
  40 |     await expect(page.getByText('Upgrade to ZELQORA Enterprise Fleet')).toBeVisible();
  41 |     await expect(page.getByText('$299')).toBeVisible();
  42 |   });
  43 | 
  44 |   test('Sidebar navigation tab switching works correctly', async ({ page }) => {
  45 |     await page.goto('/');
  46 |     
  47 |     // Switch to Alerts tab
  48 |     await page.click('text=ALERTS');
  49 |     await expect(page.getByText('Alerting Webhooks & Channels')).toBeVisible();
  50 | 
  51 |     // Switch to Resources tab
  52 |     await page.click('text=RESOURCES');
  53 |     await expect(page.getByText('Fleet Resource Utilization & Quotas')).toBeVisible();
  54 | 
  55 |     // Switch to Settings tab
  56 |     await page.click('text=SETTINGS');
  57 |     await expect(page.getByText('Organization & Telemetry Settings')).toBeVisible();
  58 |   });
  59 | });
  60 | 
```