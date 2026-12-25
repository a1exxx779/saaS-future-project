// @ts-check
// Audit v5 item 5: GitOps, Pods, Nodes, Namespaces, Reports, Resources and Settings fit a phone, filled with long names.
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

const CLUSTER = 'Production US-East Primary (payments and checkout)';
const NAMESPACE = 'payments-production-eu-west';
const POD = 'payment-processor-api-gateway-7b89f5d69-x92kl';
const NODE = 'ip-10-0-143-217.eu-central-1.compute.internal';
const IMAGE = 'registry.eu-central-1.example.com/platform/payment-processor-api-gateway';
const REPO = 'https://github.com/example-organization/platform-kubernetes-manifests-production';
const BRANCH = 'release/2026-12-payments-and-checkout-hotfix';
const inCluster = { cluster_id: 'c-e2e', cluster_name: CLUSTER };

const cluster = {
  ...inCluster, id: 'c-e2e', name: CLUSTER, provider: 'Azure AKS', connection_mode: 'agent-push', is_mock: false, overall_status: 'Critical',
  total_nodes: 12, ready_nodes: 11, total_pods: 12840, problematic_pods_count: 137, last_checked_at: '2026-12-24 10:00:00 UTC',
};
const drift = {
  git_status: 'READ', git_manifest_source: 'KUSTOMIZE_RENDERED', git_repo_url: REPO, target_branch: BRANCH, available_branches: ['main', BRANCH],
  manifest_path: 'clusters/production/eu-central-1/overlays/payments', declared_workloads_count: 1, total_workloads_audited: 1, drifted_workloads_count: 1,
  drifts: [{
    cluster_name: CLUSTER, namespace: NAMESPACE, resource_type: 'Deployment', resource_name: 'payment-processor-api-gateway',
    drift_type: 'GIT_IMAGE_MISMATCH', git_declared: `${IMAGE}:2.14.0`, live_cluster_state: `${IMAGE}:2.13.9`,
    gitops_sync_command: `kubectl set image deployment/payment-processor-api-gateway app=${IMAGE}:2.14.0 -n ${NAMESPACE}`,
  }],
};
const controllers = {
  argocd_live: {
    connected: true, out_of_sync_count: 1,
    applications: [{ name: 'payment-processor-api-gateway-production', sync_status: 'OutOfSync', health_status: 'Progressing', target_revision: 'a1b2c3d4e5f6a7b8' }],
  },
  flux_live: { connected: true, failed_count: 0, resources: [{ name: 'platform-ingress-controller-production', kind: 'Kustomization', ready: true, revision: `${BRANCH}@sha1:a1b2c3` }] },
};
const page1 = (items) => ({ total: 120, items });
const ANSWERS = {
  '**/api/v1/clusters?limit=*': [cluster],
  '**/api/v1/clusters/c-e2e/changes*': {
    changes: [{ id: 'chg-1', change_type: 'deployment_revision', namespace: NAMESPACE, pod_name: POD, previous_value: `${IMAGE}:2.13.9`, new_value: `${IMAGE}:2.14.0`, ts: '2026-12-24T10:00:00Z' }],
  },
  '**/api/v1/fleet/failing-pods*': { ...page1([{
    ...inCluster, namespace: NAMESPACE, pod_name: POD, status: 'CreateContainerConfigError', state: 'warning', restart_count: 1204, node_name: NODE,
    last_reason: 'secret "payments-database-credentials-production" not found',
  }]), counts: { critical: 90, warning: 26, offline: 4 } },
  '**/api/v1/fleet/nodes*': { ...page1([{
    ...inCluster, name: NODE, status: 'NotReady', role: 'control-plane', kubelet_version: 'v1.31.2-eks-7f9249a', cpu_capacity: '16', memory_capacity: '65842936Ki',
    state: 'not_ready', cpu_cores: 16, memory_mb: 64299.7,
  }]), counts: { not_ready: 1, ready: 115, offline: 4 } },
  '**/api/v1/fleet/namespaces*': page1([{
    ...inCluster, namespace: NAMESPACE, pod_count: 1280, cpu_request_cores: 128.25, cpu_usage_cores: 101.75, memory_request_mb: 1048576, memory_usage_mb: 786432, pods_without_requests: 14,
  }]),
  '**/api/v1/reports/fleet-summary*': {
    generated_at: '2026-12-25 10:00 UTC', window_days: 30, methodology: 'From stored incidents.',
    executive_summary: { incident_free_pct: 98.75, active_incidents: 12, incidents_resolved: 345, incidents_unmeasured: 6, remediations_completed: 78, remediations_failed: 9, remediation_success_rate_pct: 89.7, mean_time_to_remediation_mttr: '1h 12m' },
    clusters_breakdown: [{ ...inCluster, provider: 'Outbound Agent', overall_status: 'Critical', incident_free_pct: 98.75, health_score: 64, incidents_active: 12, incidents_resolved: 345, incidents_unmeasured: 6, mean_time_to_remediation_mttr: '1h 12m', remediations_completed: 78, idle_cost_detected_usd: 12345.67 }],
  },
  '**/api/v1/cost-radar': {
    total_monthly_waste_usd: 12345.67, total_leaks_found: 1, pricing_source: 'CLOUD_LIST_RATES', rate_catalog: { aws: { label: 'AWS EKS', cpu_core_usd: 26.28, mem_gb_usd: 2.19, source: 'LIST' } },
    orphaned_pvcs: [{ cluster_name: inCluster.cluster_name, namespace: NAMESPACE, name: `${POD}-data-volume`, capacity_gb: 500, monthly_waste_usd: 40 }],
    leaks: [{ id: 'l-1', resource_name: POD, resource_type: 'Over-Provisioned CPU Allocation', cluster_name: inCluster.cluster_name, monthly_waste_usd: 12305.67, recommendation: 'Lower the CPU request.', kubectl_cleanup_cmd: `kubectl set resources deployment/${POD} -n ${NAMESPACE} --requests=cpu=1200m,memory=2Gi` }],
  },
  '**/api/v1/gitops/drift*': drift,
  '**/api/v1/gitops/controllers/live': controllers,
  '**/api/v1/gitops/config': { repo_url: REPO, target_branch: BRANCH, manifest_path: drift.manifest_path, available_branches: drift.available_branches },
};

test.beforeEach(async ({ page }) => {
  await page.addInitScript(({ t, u }) => {
    localStorage.setItem('zelqora_hide_splash', 'true');
    localStorage.setItem('zelqora_audio_muted', 'true');
    localStorage.setItem('zelqora_token', t);
    localStorage.setItem('zelqora_user', u);
  }, { t: token, u: user });
  for (const [url, json] of Object.entries(ANSWERS)) {
    await page.route(url, (route) => (route.request().method() === 'GET' ? route.fulfill({ json }) : route.continue()));
  }
});

/**
 * What makes the page too wide. The page's own width isn't enough: a parent that hides its overflow cuts its content
 * off without making the page wider. Icons and an ellipsis inside a control are fine.
 */
const tooWide = (page) => page.evaluate(() => {
  const width = document.documentElement.clientWidth;
  const found = [];
  if (document.documentElement.scrollWidth > width) found.push(`the page is ${document.documentElement.scrollWidth}px wide on a ${width}px screen`);
  for (const el of document.querySelectorAll('.main-content *')) {
    if (el.closest('svg, option')) continue;
    const box = el.getBoundingClientRect();
    if (box.width && box.height && (box.right > width + 1 || box.left < -1)) {
      found.push(`<${el.tagName.toLowerCase()} class="${el.className}"> spans ${Math.round(box.left)} to ${Math.round(box.right)}: ${(el.textContent || '').trim().slice(0, 40)}`);
    }
  }
  return found.slice(0, 8);
});

const PAGES = [
  { route: '/gitops', shows: 'Different image' },
  { route: '/pods', shows: POD },
  { route: '/nodes', shows: NODE },
  { route: '/namespaces', shows: `Namespace: ${NAMESPACE}` },
  { route: '/reports', shows: 'Over-Provisioned CPU Allocation' },
  { route: '/resources', shows: 'Deployment Revision' },
  { route: '/settings', shows: 'Signed in as:' },
];

for (const width of [320, 375, 768]) {
  test.describe(`${width === 768 ? 'upright tablet' : 'phone'} (${width} px)`, () => {
    test.use({ viewport: { width, height: 844 } });

    for (const { route, shows } of PAGES) {
      test(`${route} doesn't scroll sideways`, async ({ page }) => {
        await page.goto(route);
        await expect(page.getByText(shows).first()).toBeVisible();
        await page.waitForLoadState('networkidle');
        expect(await tooWide(page)).toEqual([]);
      });
    }

    test('choosing a namespace far down the list shows its details without moving the list', async ({ page }) => {
      const names = Array.from({ length: 30 }, (_, i) => `team-${i}-services`);
      await page.route('**/api/v1/fleet/namespaces*', (route) => route.fulfill({
        json: { total: names.length, items: names.map((namespace) => ({ ...inCluster, namespace, pod_count: 3 })) },
      }));
      await page.goto('/namespaces');
      const button = page.getByRole('button', { name: names[20] });
      await expect(button).toBeVisible();
      await page.evaluate(() => document.fonts.ready); // a font that arrives later moves the page by a few pixels
      // Safari doesn't keep the scroll position when something above changes its height; this makes Chromium the same.
      await page.addStyleTag({ content: '* { overflow-anchor: none !important; }' });
      await button.evaluate((el) => el.scrollIntoView({ block: 'center' }));
      const before = (await button.boundingBox())?.y ?? 0;
      await button.click();
      await expect(button).toHaveAttribute('aria-pressed', 'true');
      await expect(page.getByRole('heading', { name: `Namespace: ${names[20]}` })).toBeInViewport();
      expect(Math.abs(((await button.boundingBox())?.y ?? 0) - before)).toBeLessThan(2);
    });

    if (width === 768) return;

    test('GitOps still fits with its forms and the branch list open', async ({ page }) => {
      await page.goto('/gitops');
      await page.getByRole('button', { name: 'Argo CD and Flux' }).click();
      await expect(page.getByPlaceholder('Flux token')).toBeVisible();
      await page.getByRole('button', { name: 'Change repository' }).click();
      await expect(page.getByLabel('Repository address')).toBeVisible();
      await page.getByRole('button', { name: BRANCH }).click();
      await expect(page.getByLabel('Search branches')).toBeVisible();
      expect(await tooWide(page)).toEqual([]);
    });

    test('a table row shows each value beside the name of its column', async ({ page }) => {
      await page.goto('/pods');
      const cell = page.getByRole('cell', { name: 'CreateContainerConfigError' });
      await expect(cell).toBeInViewport();
      expect(await cell.evaluate((el) => getComputedStyle(el, '::before').content)).toBe('"State"');
    });
  });
}
