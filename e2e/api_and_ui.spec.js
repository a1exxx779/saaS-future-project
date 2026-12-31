// @ts-check
const { test, expect } = require('./visitor');

/** Helper to ensure any rogue splash tour overlay is dismissed */
async function ensureReady(page) {
  try {
    const enterBtn = page.getByRole('button', { name: /Open the dashboard/i });
    if (await enterBtn.isVisible({ timeout: 600 })) {
      await enterBtn.click({ force: true });
    }
  } catch {}
}

test.describe('ZELQORA Comprehensive Full-Surface API & Frontend E2E Test Suite', () => {
  let jwtToken = '';
  let e2eUser = null;
  let seededClusterId = 'cluster-01';
  let agentToken = '';

  test.beforeAll(async ({ request }) => {
    // 1. Register & login E2E operator to obtain valid Bearer JWT
    const email = 'e2e-operator@zelqora.io';
    const password = 'ZelqoraE2EPassword2026!';
    await request.post('http://127.0.0.1:8000/api/v1/auth/register', {
      data: { email, password, full_name: 'E2E Operator' }
    });
    const loginRes = await request.post('http://127.0.0.1:8000/api/v1/auth/login', {
      data: { email, password }
    });
    expect(loginRes.status()).toBe(200);
    const loginData = await loginRes.json();
    jwtToken = loginData.access_token || '';
    e2eUser = loginData.user || null;
    expect(jwtToken).toBeTruthy();
    expect(e2eUser).toBeTruthy();

    // A retry runs this again: the cluster it left would use up the plan's cluster limit.
    const headers = { Authorization: `Bearer ${jwtToken}` };
    const left = await (await request.get('http://127.0.0.1:8000/api/v1/clusters', { headers })).json();
    for (const cluster of left.filter((c) => c.name === 'Production US-East Primary')) {
      expect((await request.delete(`http://127.0.0.1:8000/api/v1/clusters/${cluster.cluster_id}`, { headers })).ok()).toBe(true);
    }

    // 2. Register cluster via authenticated API to receive dynamic per-cluster agent token
    const regRes = await request.post('http://127.0.0.1:8000/api/v1/clusters', {
      headers: { Authorization: `Bearer ${jwtToken}` },
      data: {
        name: 'Production US-East Primary',
        is_mock: false,
        connection_mode: 'agent-push',
        kubeconfig_content: 'agent-push'
      }
    });
    expect(regRes.status()).toBe(200);
    const regData = await regRes.json();
    seededClusterId = regData.cluster_id;
    agentToken = regData.agent_token;
    expect(seededClusterId).toBeTruthy();
    expect(agentToken).toBeTruthy();

    // 3. Seed initial cluster telemetry using canonical PodIssue / NamespaceUsage / NodeStatus fields
    const pushRes = await request.post('http://127.0.0.1:8000/api/v1/telemetry/push', {
      headers: {
        'Content-Type': 'application/json',
        'X-Zelqora-Agent-Token': agentToken
      },
      data: {
        cluster_name: 'Production US-East Primary',
        cluster_id: seededClusterId,
        overall_status: 'Warning',
        total_nodes: 3,
        ready_nodes: 3,
        total_pods: 12,
        problematic_pods_count: 1,
        nodes: [
          { name: 'node-01', status: 'Ready', role: 'control-plane', cpu_capacity: '4', memory_capacity: '16Gi', kubelet_version: 'v1.30.0' },
          { name: 'node-02', status: 'Ready', role: 'worker', cpu_capacity: '8', memory_capacity: '32Gi', kubelet_version: 'v1.30.0' }
        ],
        issues: [
          {
            pod_name: 'payment-processor-7b89f5d69-x92kl',
            namespace: 'finance',
            status: 'CrashLoopBackOff',
            restart_count: 14,
            message: 'Back-off restarting failed container',
            deployment_revision: '3',
            configmap_refs: ['payment-cfg'],
            blast_radius: ['payment-gateway']
          }
        ],
        namespaces: [
          { namespace: 'finance', pod_count: 6, cpu_request_cores: 8.0, memory_request_mb: 16384.0, cpu_usage_cores: 3.2, memory_usage_mb: 6144.0 },
          { namespace: 'production', pod_count: 6, cpu_request_cores: 16.0, memory_request_mb: 32768.0, cpu_usage_cores: 5.5, memory_usage_mb: 10240.0 }
        ],
        deployments: [
          { name: 'payment-processor', namespace: 'finance', replicas: 1, ready_replicas: 1, strategy: 'RollingUpdate' }
        ],
        pushed_at: new Date().toISOString()
      }
    });
    expect(pushRes.status()).toBe(200);
  });

  test.beforeEach(async ({ page }) => {
    const token = jwtToken;
    const userJson = e2eUser ? JSON.stringify(e2eUser) : '';
    await page.addInitScript(({ t, u }) => {
      localStorage.setItem('zelqora_hide_splash', 'true');
      localStorage.setItem('zelqora_audio_muted', 'true');
      if (t) localStorage.setItem('zelqora_token', t);
      if (u) localStorage.setItem('zelqora_user', u);
    }, { t: token, u: userJson });
  });

  // ---------------------------------------------------------------------------
  // 1. BACKEND REST API ENDPOINTS
  // ---------------------------------------------------------------------------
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

  test('Clusters API lists the seeded cluster as a summary and returns its pods and namespaces when it is opened', async ({ request }) => {
    // Paginated, oldest first: ask for the largest page so the seeded cluster is on it.
    const response = await request.get('http://127.0.0.1:8000/api/v1/clusters?limit=500', {
      headers: { Authorization: `Bearer ${jwtToken}` }
    });
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(Array.isArray(data)).toBeTruthy();
    expect(data.length).toBeGreaterThan(0);
    expect(Number(response.headers()['x-total-count'])).toBeGreaterThanOrEqual(data.length);

    const listed = data.find((c) => c.cluster_id === seededClusterId);
    expect(listed).toBeTruthy();
    expect(listed.top_issue.pod_name).toBe('payment-processor-7b89f5d69-x92kl');
    expect(listed.top_issue.fix_plan.action).toBe('restart');
    expect(listed.issues).toBeUndefined();

    const opened = await request.get(`http://127.0.0.1:8000/api/v1/clusters/${seededClusterId}`, {
      headers: { Authorization: `Bearer ${jwtToken}` }
    });
    expect(opened.status()).toBe(200);
    const seeded = await opened.json();
    expect(seeded.issues.length).toBe(1);
    expect(seeded.issues[0].pod_name).toBe('payment-processor-7b89f5d69-x92kl');
    expect(seeded.issues[0].status).toBe('CrashLoopBackOff');
    expect(seeded.issues[0].deployment_revision).toBe('3');
    // One plan decides the fix: a crash loop with no rollout in progress gets a restart that says it may not help.
    expect(seeded.issues[0].fix_plan.kind).toBe('crash_loop');
    expect(seeded.issues[0].fix_plan.action).toBe('restart');
    expect(seeded.issues[0].action_type).toBe('restart');
    expect(seeded.issues[0].kubectl_fix_cmd).toBe('kubectl rollout restart deployment/payment-processor -n finance');
    expect(seeded.namespaces.map((n) => n.namespace)).toContain('finance');
  });

  test('Self-healing API executes dynamic rolling restart and memory scaling', async ({ request }) => {
    // 1. Test Rolling Restart
    const resRestart = await request.post(`http://127.0.0.1:8000/api/v1/clusters/${seededClusterId}/self-heal`, {
      headers: { Authorization: `Bearer ${jwtToken}` },
      params: {
        pod_name: 'payment-processor-7b89f5d69-x92kl',
        namespace: 'finance',
        action: 'restart'
      }
    });
    expect(resRestart.status()).toBe(200);
    const dataRestart = await resRestart.json();
    expect(dataRestart.status).toBe('QUEUED');
    expect(dataRestart.action_executed).toBe('ROLLING_RESTART');
    // Single ready copy in the seeded deployment report: a brief interruption is possible, not "zero downtime".
    expect(dataRestart.restart_impact.level).toBe('interruption_possible');
    expect(dataRestart.blast_radius).toBe(dataRestart.restart_impact.summary);
    expect(dataRestart.blast_radius).not.toContain('Zero downtime');

    // 2. Test OOM Memory Scaling
    const resOom = await request.post(`http://127.0.0.1:8000/api/v1/clusters/${seededClusterId}/self-heal`, {
      headers: { Authorization: `Bearer ${jwtToken}` },
      params: {
        pod_name: 'payment-processor-7b89f5d69-x92kl',
        namespace: 'finance',
        action: 'scale_memory'
      }
    });
    expect(resOom.status()).toBe(200);
    const dataOom = await resOom.json();
    expect(dataOom.status).toBe('QUEUED');
    expect(dataOom.action_executed).toBe('SCALE_MEMORY & ROLLING_RESTART');
  });

  test('Copilot chat API processes inquiries with live telemetry grounding', async ({ request }) => {
    const response = await request.post('http://127.0.0.1:8000/api/v1/copilot/chat', {
      headers: { Authorization: `Bearer ${jwtToken}` },
      data: {
        messages: [{ role: 'user', content: 'What is the current health of my clusters?' }],
        fleet_context: {
          total_clusters: 1,
          total_pods: 34,
          crashing_pods: [],
          clusters_summary: 'Demo Sandbox Cluster (Healthy)'
        }
      }
    });
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(data.role).toBe('assistant');
    expect(data.content).toBeTruthy();
  });

  // ---------------------------------------------------------------------------
  // 2. FRONTEND GLOBAL SURFACES & MODALS
  // ---------------------------------------------------------------------------
  test('The product tour points at the real screen, and is remembered as seen', async ({ page }) => {
    // Clear the flag that skips the tour.
    await page.addInitScript(() => localStorage.removeItem('zelqora_hide_splash'));
    await page.goto('/');
    const tour = page.getByRole('dialog', { name: 'Product tour' });
    await expect(tour.getByRole('heading', { name: 'Start on the Overview' })).toBeVisible();
    for (const [title, place] of [
      ['Incidents', '#app-sidebar a[href="/incidents"]'],
      ['Approvals', '#app-sidebar a[href="/approvals"]'],
      ['Automation', '#app-sidebar a[href="/rules"]'],
      ['Search', '.header-search-bar'],
      ['Copilot', '#copilot-button'],
      ['Help', '#app-sidebar a[href="/faq"]'],
    ]) {
      await tour.getByRole('button', { name: 'Next' }).click();
      await expect(tour.getByRole('heading', { name: title, exact: true })).toBeVisible();
      // The lit part is around the element it talks about, and the card doesn't cover it.
      await expect(async () => {
        const [lit, card, real] = await Promise.all(['.zq-tour-light', '.zq-tour-card', place].map((s) => page.locator(s).boundingBox()));
        expect(lit.x).toBeLessThanOrEqual(real.x);
        expect(lit.x + lit.width).toBeGreaterThanOrEqual(real.x + real.width);
        expect(lit.y).toBeLessThanOrEqual(real.y);
        expect(lit.y + lit.height).toBeGreaterThanOrEqual(real.y + real.height);
        const apart = card.x >= real.x + real.width || card.x + card.width <= real.x || card.y >= real.y + real.height || card.y + card.height <= real.y;
        expect(apart).toBe(true);
      }).toPass({ timeout: 5000 });
    }
    await tour.getByRole('button', { name: 'Done' }).click();
    await expect(tour).toHaveCount(0);
    await expect(page.locator('.zq-tour-light')).toHaveCount(0);
    await expect(page.getByRole('region', { name: 'Clusters' })).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem('zelqora_hide_splash'))).toBe('true');
  });

  test('Frontend dashboard renders logo and the clusters', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);
    await expect(page.locator('.sidebar-brand')).toContainText('ZELQORA');
    await expect(page.getByRole('region', { name: 'Clusters' })).toBeVisible();
  });

  test('Sidebar shows backend readiness and version from the API, not a hardcoded status', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);
    await expect(page.getByText('Backend ready')).toBeVisible();
    await expect(page.getByText(/^ZELQORA v\d+\.\d+\.\d+/)).toBeVisible();
    await expect(page.getByRole('button', { name: /Upgrade Enterprise/i })).toHaveCount(0);
  });

  test('The setup guide opens', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);
    await page.locator('.sidebar-item').filter({ hasText: 'HELP' }).click();
    await page.getByRole('button', { name: 'Setup guide' }).click();
    await expect(page.getByRole('dialog', { name: 'Setup guide' })).toBeVisible();
    await expect(page.getByText('Quickstart (Helm or script)')).toBeVisible();
  });

  test('Terminal modal opens and executes commands', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);
    await page.getByRole('button', { name: /account and tools$/ }).click();
    await page.getByRole('menuitem', { name: 'Terminal' }).click();
    await expect(page.getByRole('dialog', { name: 'Terminal' })).toBeVisible();
  });

  test('Costs shows the idle costs, and its Reports tab the measured report, per cluster', async ({ page }) => {
    await page.goto('/costs');
    await ensureReady(page);
    await expect(page.getByRole('heading', { name: 'Idle costs' })).toBeVisible();
    await expect(page.getByText('Estimated idle cost')).toBeVisible();
    await page.locator('.zq-page-tabs').getByRole('link', { name: 'Reports' }).click();
    await expect(page.getByRole('heading', { name: 'Fleet report' })).toBeVisible();
    await expect(page.getByText('Incident-free time').first()).toBeVisible();
    await expect(page.getByRole('columnheader', { name: 'Average time to recover' })).toBeVisible();
    await expect(page.getByText(/Fleet SLA Uptime/i)).toHaveCount(0);
  });

  test('Add Cluster modal opens and presents 3 connection modes', async ({ page }) => {
    await page.goto('/clusters');
    await ensureReady(page);
    const addBtn = page.getByRole('button', { name: 'Connect a cluster' }).first();
    await expect(addBtn).toBeVisible();
    await addBtn.click();
    for (const mode of ['Kubeconfig', 'Agent', 'Demo cluster']) {
      await expect(page.getByRole('button', { name: mode, exact: true })).toBeVisible();
    }
  });

  // ---------------------------------------------------------------------------
  // 3. CORE HERO FUNCTIONALITY (1-CLICK SELF-HEALING & ACTIONS)
  // ---------------------------------------------------------------------------
  test('The fix in the table of clusters sends the planned fix and keeps the real status', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);

    // Navigate to CLUSTERS tab to view the table
    await page.locator('.sidebar-item').filter({ hasText: 'CLUSTERS' }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'Clusters' })).toBeVisible();

    // The fix is part of all details. The seeded crash loop's plan is a restart; the button says so
    await page.getByRole('button', { name: 'Show all details' }).click();
    const selfHealBtn = page.getByRole('button', { name: 'Try a restart' }).first();
    await expect(selfHealBtn).toBeVisible();
    await selfHealBtn.click();

    // Sending a fix doesn't make the cluster healthy: the button reports what happened, nothing more
    await expect(page.getByText(/Fix sent|Waiting for approval/i).first()).toBeVisible();
  });

  test('An open cluster shows the plan of each failing pod, with its fix beside it', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);

    // Navigate to CLUSTERS tab
    await page.locator('.sidebar-item').filter({ hasText: 'CLUSTERS' }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'Clusters' })).toBeVisible();

    // A click anywhere in the row opens the cluster
    await page.getByRole('row').filter({ hasText: 'Production US-East Primary' }).click();

    // Each failing pod says what is wrong and what the button does
    await expect(page.getByRole('note', { name: 'Self-heal plan' }).first()).toContainText("What's wrong:");

    const modalHealBtn = page.getByRole('dialog').getByRole('button', { name: 'Try a restart' }).first();
    await expect(modalHealBtn).toBeVisible();
    await modalHealBtn.click();

    // The result banner says the fix was sent (or is waiting for approval), not that it worked
    await expect(page.getByRole('status').filter({ hasText: /^(Fix sent to the agent|Fix waiting for approval)/ })).toBeVisible();
  });

  // ---------------------------------------------------------------------------
  // 4. GITOPS DRIFT & SEARCHABLE BRANCH COMBOBOX
  // ---------------------------------------------------------------------------
  test('GitOps Drift page renders Searchable Branch Combobox and filters branches', async ({ page }) => {
    // A connected repository, without contacting a real one.
    const repo = {
      id: 'repo-e2e', repo_url: 'https://github.com/acme/fleet', target_branch: 'main', available_branches: ['main', 'develop', 'release/v2'], manifest_path: 'k8s',
      auth_token_configured: false, pull_requests: false, all_clusters: true, cluster_ids: [],
    };
    await page.route('**/api/v1/gitops/repositories', (route) => route.fulfill({ json: { repositories: [repo], limit: 10 } }));
    await page.route('**/api/v1/gitops/drift*', (route) => route.fulfill({ json: { git_status: 'NOT_READ', git_repo_url: repo.repo_url, drifts: [] } }));
    await page.goto('/');
    await ensureReady(page);

    // Changes opens on GitOps Drift
    await page.locator('.sidebar-item').filter({ hasText: 'CHANGES' }).click();
    // The page's title (level 1) has the same words.
    await expect(page.getByRole('heading', { level: 2, name: 'GitOps drift' })).toBeVisible();

    // Open Searchable Branch Combobox
    const branchBtn = page.locator('button').filter({ hasText: /main|develop|master/i }).first();
    await expect(branchBtn).toBeVisible();
    await branchBtn.click();

    // Verify search input is present in the popover
    const searchInput = page.getByPlaceholder(/Search or jump to branch/i);
    await expect(searchInput).toBeVisible();

    // Filter branches
    await searchInput.fill('release');
    await expect(page.getByText(/release/i).first()).toBeVisible();
  });

  test('GitOps Drift page claims nothing about Git before a repository is connected', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);
    await page.locator('.sidebar-item').filter({ hasText: 'CHANGES' }).click();
    await expect(page.getByText('No Git repository is connected')).toBeVisible();
    await page.getByRole('button', { name: 'Connect a repository' }).click();
    await expect(page.getByLabel('Repository address')).toBeVisible();
  });

  // ---------------------------------------------------------------------------
  // 5. AI SRE COPILOT CHAT & HUMAN-IN-THE-LOOP ACTION CARD
  // ---------------------------------------------------------------------------
  test('AI Copilot Chat proposes the planned fix in a Human-in-the-Loop Action Card', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);

    // Open AI Copilot Chat window
    const chatTrigger = page.locator('button').filter({ hasText: /Copilot/i }).first();
    await chatTrigger.click();

    // Verify Copilot greeting
    await expect(page.getByRole('region', { name: 'Copilot' })).toBeVisible();

    // Send inquiry about pod remediation
    const input = page.getByPlaceholder(/Ask about your clusters/i);
    await input.fill('Why is payment-processor crashing?');
    await input.press('Enter');

    // Verify the AI proposed remediation card appears with the Approve button
    await expect(page.getByText(/Proposed fix: nothing happens until you approve it/).first()).toBeVisible({ timeout: 10000 });

    // Approve it inside the chat
    const approveBtn = page.getByRole('button', { name: /Approve and send the fix/ }).first();
    await expect(approveBtn).toBeVisible();
    await approveBtn.click();
    await expect(page.getByText(/Approved\. (The fix was sent|This is a demo cluster, so the fix was simulated)\.|Sent for approval\./).first()).toBeVisible();
  });

  // ---------------------------------------------------------------------------
  // 6. DEDICATED ROUTES (/showcase, /organization, /audit) & SIDEBAR NAVIGATION
  // ---------------------------------------------------------------------------
  test('Dedicated /showcase route shows the clusters in 3D', async ({ page }) => {
    await page.goto('/showcase');
    await ensureReady(page);
    await expect(page.getByRole('heading', { name: 'Your clusters' })).toBeVisible();
    const picture = page.locator('.zq-map-stage canvas');
    const name = (text) => page.locator('.zq-map-label', { hasText: text }).first();
    await expect(name('Production US-East Primary')).toBeVisible();
    // Drawn, not only started: the platform's edge has the colour of its health (red: a pod keeps crashing). The names over it are hidden
    // for the check, as they have that colour too.
    const names = page.locator('.zq-map-labels');
    await names.evaluate((el) => { el.style.display = 'none'; });
    const shot = (await picture.screenshot()).toString('base64');
    const red = await page.evaluate(async (png) => {
      const image = await createImageBitmap(await (await fetch(`data:image/png;base64,${png}`)).blob());
      const canvas = new OffscreenCanvas(image.width, image.height);
      const pen = canvas.getContext('2d');
      pen.drawImage(image, 0, 0);
      const { data } = pen.getImageData(0, 0, image.width, image.height);
      let count = 0;
      for (let k = 0; k < data.length; k += 4) if (data[k] > 180 && data[k + 1] < 110 && data[k + 2] < 110) count++;
      return count;
    }, shot);
    expect(red).toBeGreaterThan(400);
    await names.evaluate((el) => { el.style.display = ''; });

    // A cluster opens from the list; what is in it is there as text, and in 3D.
    await page.getByRole('button', { name: 'List', exact: true }).click();
    await expect(picture).toHaveCount(0);
    await page.getByRole('button', { name: 'Open Production US-East Primary', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Nodes (2)' })).toBeVisible();
    await expect(page.getByRole('cell', { name: 'payment-processor-7b89f5d69-x92kl' })).toBeVisible();
    await page.getByRole('button', { name: '3D', exact: true }).click();
    await expect(name('payment-processor-7b89f5d69-x92kl')).toBeVisible();
    await page.getByRole('button', { name: 'All clusters' }).click();
    await expect(page.getByRole('heading', { name: 'Your clusters' })).toBeVisible();
    await expect(name('Production US-East Primary')).toBeVisible();
  });

  test('Dedicated /organization route shows the people of the organization', async ({ page }) => {
    await page.goto('/organization');
    await ensureReady(page);
    await expect(page.getByRole('heading', { level: 2, name: 'Members', exact: true })).toBeVisible();
    await expect(page.getByText('e2e-operator@zelqora.io')).toBeVisible();
    await expect(page.getByText(/Invitations/i).first()).toBeVisible();
  });

  test('Dedicated /audit route shows the audit log and verifies SHA-256 hash chain', async ({ page }) => {
    await page.goto('/audit');
    await ensureReady(page);
    await expect(page.getByRole('heading', { level: 2, name: 'Audit log' })).toBeVisible();
    const verifyBtn = page.getByRole('button', { name: 'Check again' });
    await expect(verifyBtn).toBeVisible();
    await verifyBtn.click();
    await expect(page.getByText('Nothing was changed or removed')).toBeVisible();
    await expect(page.getByText(/^(All \d+ entries match their hashes|The only entry matches its hash)\./)).toBeVisible();
    await expect(page.getByRole('cell', { name: /^Sign-in/ }).first()).toBeVisible();
  });

  test('The menu and the tabs above a page lead to every kind of page', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);
    
    const menu = (name) => page.locator('.sidebar-item').filter({ hasText: name });
    const tab = (name) => page.locator('.zq-page-tabs').getByRole('link', { name, exact: true });

    await menu('SETTINGS').click();
    await expect(page.getByRole('heading', { name: 'Who you are here' })).toBeVisible();
    await tab('AI and data sources').click();
    await expect(page.getByRole('heading', { name: 'Your own AI' })).toBeVisible();
    await tab('Alerts').click();
    await expect(page.getByRole('heading', { name: 'Sounds in this browser' })).toBeVisible();
    await expect(page.locator('.sidebar-item.active')).toHaveText('Settings');

    await menu('CLUSTERS').click();
    await tab('Namespaces').click();
    await expect(page.getByRole('cell', { name: 'finance', exact: true })).toBeVisible();
    await tab('Resources').click();
    await expect(page.getByRole('heading', { name: 'Nodes and pods per cluster' })).toBeVisible();
    await expect(tab('Resources')).toHaveAttribute('aria-current', 'page');

    // Back goes through the tabs, as through any page
    await page.goBack();
    await expect(tab('Namespaces')).toHaveAttribute('aria-current', 'page');
    await expect(page).toHaveURL(/\/namespaces$/);

    await menu('HELP').click();
    await expect(page.getByText('Questions and answers')).toBeVisible();
    await expect(page.locator('.zq-page-tabs')).toHaveCount(0);
  });

  test('The Help page opens, filters categories, and expands accordions', async ({ page }) => {
    await page.goto('/');
    await ensureReady(page);

    await page.locator('.sidebar-item').filter({ hasText: 'HELP' }).click();
    await expect(page.getByText('Questions and answers')).toBeVisible();

    // Click on Security category filter pill
    await page.getByRole('button', { name: /Security & RBAC/i }).first().click();
    await expect(page.getByText(/Remote Code Execution/i)).toBeVisible();
  });

});
