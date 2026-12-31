// @ts-check
// Audit v5 item 5: GitOps, Pods, Nodes, Namespaces, Reports, Resources and Settings fit a phone, filled with long names.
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
    ...inCluster, namespace: NAMESPACE, resource_type: 'Deployment', resource_name: 'payment-processor-api-gateway',
    drift_type: 'GIT_IMAGE_MISMATCH', git_value: `${IMAGE}:2.14.0`, live_value: `${IMAGE}:2.13.9`,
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
    executive_summary: { incident_free_pct: 98.75, active_incidents: 12, incidents_resolved: 345, incidents_unmeasured: 6, remediations_completed: 78, remediations_failed: 9, remediation_success_rate_pct: 89.7, mean_time_to_recover_seconds: 4320 },
    incidents_per_day: Array.from({ length: 30 }, (_, n) => ({ date: `2026-11-${String(n + 1).padStart(2, '0')}`, detected: n < 3 ? null : n * 7, resolved: n < 3 ? null : n * 6 })),
    clusters_breakdown: [{ ...inCluster, provider: 'Outbound Agent', overall_status: 'Critical', incident_free_pct: 98.75, health_score: 64, incidents_active: 12, incidents_resolved: 345, incidents_unmeasured: 6, mean_time_to_recover_seconds: 4320, remediations_completed: 78, remediations_failed: 9, idle_cost_detected_usd: 12345.67, idle_cost_measured: true, idle_cost_unmeasured_namespaces: 14 }],
  },
  '**/api/v1/cost-radar': {
    total_monthly_waste_usd: 12345.67, total_leaks_found: 2, measured_namespaces: 8, pricing_source: 'CLOUD_LIST_RATES', rate_catalog: { aws: { label: 'AWS EKS', cpu_core_usd: 26.28, mem_gb_usd: 2.19, source: 'LIST' } },
    leaks: [
      { ...inCluster, id: 'l-1', kind: 'cpu', namespace: NAMESPACE, resource_name: NAMESPACE, requested: 128.25, used: 14.5, monthly_waste_usd: 12305.67, recommendation: 'Lower the CPU requests.', kubectl_cleanup_cmd: `kubectl top pods -n ${NAMESPACE} --sort-by=cpu` },
      { ...inCluster, id: 'l-2', kind: 'storage', namespace: NAMESPACE, resource_name: `${POD}-data-volume`, requested: 500, used: null, monthly_waste_usd: 40, recommendation: 'Check that nobody needs it first.', kubectl_cleanup_cmd: `kubectl delete pvc -n ${NAMESPACE} -- ${POD}-data-volume` },
    ],
  },
  '**/api/v1/gitops/drift*': drift,
  '**/api/v1/gitops/controllers/live': controllers,
  '**/api/v1/gitops/repositories': {
    limit: 10,
    repositories: ['clusters/production/eu-central-1/overlays/payments', 'charts/payment-processor-api-gateway/values-production-eu-central-1.yaml'].map((folder, n) => ({
      id: `repo-${n}`, repo_url: REPO, target_branch: BRANCH, available_branches: drift.available_branches, manifest_path: folder, auth_token_configured: true,
      pull_requests: n === 0, all_clusters: n === 0, cluster_ids: n === 0 ? [] : ['c-e2e'],
    })),
  },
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
  { route: '/namespaces', shows: NAMESPACE },
  { route: '/costs', shows: 'Storage no pod uses' },
  { route: '/reports', shows: 'Clusters compared' },
  { route: '/resources', shows: 'New rollout' },
  { route: '/settings', shows: 'Signed in as' },
  { route: '/sign-in', shows: 'Single sign-on with OIDC' },
  { route: '/ai', shows: 'Your own AI' },
  { route: '/data', shows: 'Your organization’s data' },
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
        const all = page.getByRole('button', { name: 'Show all details' });
        await expect(all).toHaveCount(['/pods', '/nodes', '/namespaces', '/resources'].includes(route) ? 1 : 0);
        if (await all.count()) {
          await all.click();
          await expect(page.getByRole('button', { name: 'Show fewer details' })).toBeVisible();
          expect(await tooWide(page)).toEqual([]);
        }
      });
    }

    if (width === 768) return;

    test('GitOps still fits with its forms and the branch list open', async ({ page }) => {
      await page.goto('/gitops');
      await page.getByRole('button', { name: 'Argo CD and Flux' }).click();
      await expect(page.getByLabel('Flux token')).toBeVisible();
      await page.getByRole('button', { name: 'Connect another repository' }).click();
      await expect(page.getByLabel('Repository address')).toBeVisible();
      await page.getByRole('button', { name: /^Settings of/ }).last().click();
      const settings = page.getByRole('form', { name: 'Repository settings' });
      await expect(settings.getByRole('checkbox', { name: CLUSTER })).toBeChecked();
      await page.getByRole('button', { name: BRANCH }).first().click();
      await expect(page.getByLabel('Search branches')).toBeVisible();
      expect(await tooWide(page)).toEqual([]);
    });

    test('a table row shows each value beside the name of its column', async ({ page }) => {
      await page.goto('/pods');
      const cell = page.getByRole('cell', { name: /CreateContainerConfigError/ });
      await expect(cell).toBeInViewport();
      expect(await cell.evaluate((el) => getComputedStyle(el, '::before').content)).toBe('"State"');
    });
  });
}
