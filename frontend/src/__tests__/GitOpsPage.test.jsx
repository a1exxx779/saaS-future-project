import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import GitOpsPage from '../pages/GitOpsPage';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

const FLEET = 'https://github.com/acme/fleet';
const LIST = '/api/v1/gitops/repositories';
const repository = (over = {}) => ({
  id: 'r1', repo_url: FLEET, target_branch: 'main', available_branches: ['main', 'prod'], manifest_path: 'k8s', auth_token_configured: true,
  pull_requests: false, all_clusters: true, cluster_ids: [], ...over,
});
const json = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body) });
const deferred = () => {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
};

describe('GitOpsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders live Argo CD apps, Flux resources, and Kustomize rendered drift source', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === LIST) return json({ repositories: [repository()], limit: 10 });
      if (url === '/api/v1/gitops/controllers/config') {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ argocd_enabled: true, flux_enabled: true }) });
      }
      if (url === '/api/v1/gitops/controllers/live') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              argocd_live: {
                connected: true,
                out_of_sync_count: 1,
                applications: [{ name: 'checkout-prod', sync_status: 'OutOfSync', health_status: 'Degraded', target_revision: 'abc1234' }],
              },
              flux_live: {
                connected: true,
                failed_count: 0,
                resources: [{ kind: 'Kustomization', name: 'infra-core', ready: true, revision: 'main@sha1:9988' }],
              },
            }),
        });
      }
      if (url === '/api/v1/gitops/drift?repository_id=r1') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              git_status: 'READ', git_manifest_source: 'KUSTOMIZE_RENDERED', git_repo_url: 'https://github.com/acme/fleet',
              target_branch: 'main', available_branches: ['main'], manifest_path: 'k8s', total_workloads_audited: 2,
              declared_workloads_count: 2, drifted_workloads_count: 0, drifts: [],
            }),
        });
      }
      return Promise.resolve({ ok: false, json: () => Promise.resolve({}) });
    });

    render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} />);

    await waitFor(() => {
      expect(screen.getByText('Kustomize')).toBeTruthy();
      expect(screen.getByText('No differences found')).toBeTruthy();
      expect(screen.getByText('checkout-prod')).toBeTruthy();
      expect(screen.getByText('infra-core')).toBeTruthy();
    });
    const row = screen.getByText('checkout-prod').closest('tr');
    expect(within(row).getByText('Differs from Git')).toBeTruthy();
    expect(within(row).getByText('Degraded')).toBeTruthy();
    expect(screen.getByText('1 application, 1 not matching Git')).toBeTruthy();
    expect(screen.getByText('1 resource, 0 not ready')).toBeTruthy();
  });

  it('claims nothing about Git until a repository is connected, and compares one that is', async () => {
    const sent = [];
    apiFetch.mockImplementation((url, options = {}) => {
      if (options.method) {
        sent.push([options.method, url, JSON.parse(options.body)]);
        return json({ repository: repository({ target_branch: 'prod' }), message: 'Connected.' });
      }
      if (url === LIST) return json({ repositories: [], limit: 10 });
      if (!url.startsWith('/api/v1/gitops/drift')) return json({});
      return json({
        git_status: 'READ', git_manifest_source: 'LIVE_GIT_FETCH', git_repo_url: FLEET, target_branch: 'prod', declared_workloads_count: 1,
        total_workloads_audited: 1, drifted_workloads_count: 1,
        drifts: [{
          cluster_id: 'c-1', cluster_name: 'eks', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: 'GIT_IMAGE_MISMATCH (prod)',
          git_value: 'acme/web:2', live_value: 'acme/web:1', gitops_sync_command: 'kubectl set image deployment/web web=web:2 -n shop',
        }],
      });
    });
    const toast = vi.fn();
    const { container } = render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role: 'Admin' }} triggerToast={toast} />);

    expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
    expect(container.textContent).not.toMatch(/sync(ed|hronized)|github\.com|develop|staging|100%/i);
    expect(screen.queryByText('Branch')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Connect a repository' }));
    const address = screen.getByLabelText('Repository address');
    expect(address).toHaveValue('');
    expect(address).toHaveFocus();
    expect(screen.getByLabelText(/^Folder with the manifests/)).toHaveValue('');
    expect(screen.queryByText(/another folder of a connected repository/)).toBeNull();

    fireEvent.change(address, { target: { value: ` ${FLEET} ` } });
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(await screen.findByText('Different image')).toBeTruthy();
    expect(sent).toEqual([['POST', LIST, { repo_url: FLEET, all_clusters: true, cluster_ids: [] }]]);
    expect(toast).toHaveBeenCalledWith('Connected.', 'success');
    expect(screen.getByRole('heading', { name: 'acme/fleet k8s' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'prod' })).toBeTruthy();
    const [, , , inGit, running] = screen.getByText('Different image').closest('tr').querySelectorAll('td');
    expect(inGit).toHaveTextContent('acme/web:2');
    expect(running).toHaveTextContent('acme/web:1');
    expect(running.querySelector('mark')).toHaveTextContent(/^1$/);
    expect(screen.queryByRole('columnheader', { name: /Repository/ })).toBeNull(); // there is only one
    expect(screen.queryByRole('form', { name: 'Git repository' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Connect another repository' })).toHaveFocus();
  });

  describe('Argo CD and Flux', () => {
    const CONFIG = '/api/v1/gitops/controllers/config';
    const show = async (answers, role = 'Admin') => {
      apiFetch.mockImplementation((url, options = {}) => {
        const body = answers[`${options.method || 'GET'} ${url.split('?')[0]}`];
        return Promise.resolve({ ok: body !== undefined, json: () => Promise.resolve(typeof body === 'function' ? body(JSON.parse(options.body)) : body || {}) });
      });
      render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role }} />);
      await waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled());
    };
    const tile = (title) => screen.getByText(title, { selector: '.zq-tile-title' }).closest('.zq-tile');

    it('tells apart one that was never set up, one that does not answer, and an answer that never came', async () => {
      await show({ 'GET /api/v1/gitops/controllers/live': { argocd_live: { enabled: true, connected: false, error: 'Connection refused' }, flux_live: { enabled: false, connected: false } } });
      expect(tile('Argo CD')).toHaveTextContent("Doesn't answerConnection refused");
      expect(tile('Flux')).toHaveTextContent('Not connected');
      apiFetch.mockImplementation(() => Promise.reject(new Error('offline')));
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
      await waitFor(() => expect(tile('Flux')).toHaveTextContent("Couldn't be loaded"));
      expect(tile('Argo CD')).toHaveTextContent("Couldn't be loaded");
    });

    it('saves the settings, keeps a masked token and tests the connection', async () => {
      const sent = [];
      await show({
        [`GET ${CONFIG}`]: { argocd_enabled: true, argocd_url: 'https://argo.acme.dev', masked_argocd_token: 'abc...xyz' },
        [`PUT ${CONFIG}`]: (body) => { sent.push(body); return { masked_flux_token: 'new...tok' }; },
        'POST /api/v1/gitops/controllers/verify': () => ({ success: false, flux: { error: 'Flux refused the token.' } }),
      });
      fireEvent.click(screen.getByRole('button', { name: 'Argo CD and Flux' }));
      expect(await screen.findByLabelText('Argo CD address')).toHaveValue('https://argo.acme.dev');
      fireEvent.click(screen.getByLabelText('Read from Flux'));
      fireEvent.change(screen.getByLabelText('Flux token'), { target: { value: 'secret' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save these settings' }));
      expect(await screen.findByText('Argo CD and Flux settings saved.')).toBeTruthy();
      expect(sent).toEqual([{
        argocd_enabled: true, argocd_url: 'https://argo.acme.dev', argocd_token: null, flux_enabled: true, flux_url: '', flux_token: 'secret', flux_namespace: 'flux-system',
      }]);
      expect(screen.getByLabelText('Flux token')).toHaveValue('new...tok');
      fireEvent.click(screen.getByRole('button', { name: 'Test the connection' }));
      expect(await screen.findByText('Flux refused the token.')).toBeTruthy();
    });

    it('has no form to save when the saved settings could not be loaded, and none for others', async () => {
      await show({});
      fireEvent.click(screen.getByRole('button', { name: 'Argo CD and Flux' }));
      expect(await screen.findByText(/Couldn’t load the Argo CD and Flux settings/)).toBeTruthy();
      expect(screen.queryByRole('button', { name: 'Save these settings' })).toBeNull();
    });

    it('offers the settings to admins only: the server refuses everybody else', async () => {
      await show({}, 'Operator');
      expect(screen.queryByRole('button', { name: 'Argo CD and Flux' })).toBeNull();
    });
  });

  describe('with a repository connected', () => {
    let connected, saved, refusal;

    beforeEach(() => {
      connected = [repository()];
      saved = [];
      refusal = null;
      apiFetch.mockImplementation((url, options = {}) => {
        if (options.method) {
          const body = options.body ? JSON.parse(options.body) : null;
          saved.push([options.method, url, body]);
          if (refusal) return json(refusal, false);
          if (options.method === 'DELETE') connected = connected.filter((r) => !url.endsWith(`/${r.id}`));
          if (options.method === 'PATCH') {
            connected = connected.map((r) => (url.endsWith(`/${r.id}`) ? { ...r, ...body } : r));
            return json(connected.find((r) => url.endsWith(`/${r.id}`)));
          }
          return json({ repositories: connected, limit: 10 });
        }
        if (url === LIST) return json({ repositories: connected, limit: 10 });
        return json(url.startsWith('/api/v1/gitops/drift') ? { git_status: 'NOT_READ', git_repo_url: FLEET, drifts: [] } : {});
      });
    });
    afterEach(() => vi.restoreAllMocks());

    const idle = () => waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled());
    const show = async (role = 'Admin', props = {}) => {
      const page = render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role }} {...props} />);
      await screen.findAllByText(FLEET);
      await idle();
      return page;
    };
    const card = (name = /^acme\/fleet/) => within(screen.getByRole('region', { name }));
    const pickBranch = (name) => {
      fireEvent.click(screen.getByRole('button', { name: 'main' }));
      const search = screen.getByLabelText('Search branches');
      fireEvent.change(search, { target: { value: name } });
      fireEvent.keyDown(search, { key: 'Enter' });
    };
    const compared = () => apiFetch.mock.calls.map(([url]) => url).filter((url) => url.startsWith('/api/v1/gitops/drift'));
    const openSettings = (place = 'acme/fleet, folder k8s') => {
      fireEvent.click(screen.getByRole('button', { name: `Settings of ${place}` }));
      return within(screen.getByRole('form', { name: 'Repository settings' }));
    };

    it('says what it is compared with, and whether it gets pull requests', async () => {
      connected = [repository({ all_clusters: false, cluster_ids: ['c1', 'c2'], pull_requests: true, manifest_path: '' })];
      await show('viewer', { clusters: [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'prod-us' }] });
      const facts = Object.fromEntries([...document.querySelectorAll('.zq-repo-facts > div')].map((d) => [d.querySelector('dt').textContent, d.querySelector('dd').textContent]));
      expect(facts).toEqual({ Branch: 'main', 'Compared with': 'prod-eu, prod-us', Manifests: "Couldn't be read", 'Fixes as pull requests': 'On' });
      expect(screen.getByRole('heading', { name: 'acme/fleet top folder' })).toBeTruthy();
    });

    it('removes it only after a confirmation, and then shows none', async () => {
      await show();
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
      const button = screen.getByRole('button', { name: 'Remove acme/fleet, folder k8s' });
      fireEvent.click(button);
      expect(confirm.mock.calls[0][0]).toMatch(/^Remove acme\/fleet, folder k8s from ZELQORA\?[^]*access token is deleted too/);
      expect(saved).toEqual([]);

      confirm.mockReturnValue(true);
      fireEvent.click(button);
      expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
      expect(saved).toEqual([['DELETE', `${LIST}/r1`, null]]);
      expect(screen.queryByText(FLEET)).toBeNull();
      expect(screen.getByRole('button', { name: 'Connect a repository' })).toHaveFocus();
    });

    it('does not bring it back when what was asked for earlier is answered after the removal', async () => {
      await show();
      const usual = apiFetch.getMockImplementation();
      const list = deferred();
      const comparison = deferred();
      apiFetch.mockImplementation((url, options) => {
        if (url === LIST && !options?.method) return connected.length ? list.promise : usual(url, options);
        return url.startsWith('/api/v1/gitops/drift') ? comparison.promise : usual(url, options);
      });
      const old = { repositories: connected, limit: 10 };
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      fireEvent.click(screen.getByRole('button', { name: /^Remove/ }));
      expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
      await act(async () => list.resolve({ ok: true, json: () => Promise.resolve(old) }));
      await act(async () => comparison.resolve({ ok: true, json: () => Promise.resolve({ git_status: 'NOT_READ', drifts: [] }) }));
      expect(screen.queryByText(FLEET)).toBeNull();
      expect(screen.getByText('No Git repository is connected')).toBeTruthy();
      await idle();
    });

    it('keeps it and says why when it could not be removed', async () => {
      await show();
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      refusal = { detail: 'Not now.' };
      fireEvent.click(screen.getByRole('button', { name: /^Remove/ }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Not now.');
      expect(screen.getByText(FLEET)).toBeTruthy();
      expect(screen.getByRole('button', { name: /^Remove/ })).toBeEnabled();
    });

    it('names the parts that could not be read, and how many more there are', async () => {
      const usual = apiFetch.getMockImplementation();
      const unread = Array.from({ length: 10 }, (_, n) => `k8s/kustomization.yaml: https://x.example/${n} is outside this repository`);
      apiFetch.mockImplementation((url, options) => (url.startsWith('/api/v1/gitops/drift')
        ? json({
          git_status: 'READ', git_repo_url: FLEET, target_branch: 'main', declared_workloads_count: 1, total_workloads_audited: 1,
          drifted_workloads_count: 0, drifts: [], git_unread: unread, git_unread_count: 12,
        })
        : usual(url, options)));
      await show();
      expect(screen.getByText('No differences in what could be read')).toBeTruthy();
      const parts = screen.getByText('12 parts of the repository couldn’t be read').closest('details');
      expect([...parts.querySelectorAll('li')].map((li) => li.textContent)).toEqual([...unread, 'and 2 more']);
    });

    it('says why a branch was refused and goes back to the one before', async () => {
      await show();
      refusal = { detail: "The repository has no branch named 'nope'." };
      const before = compared().length;
      pickBranch('nope');
      expect(await screen.findByRole('alert')).toHaveTextContent("The repository has no branch named 'nope'.");
      expect(screen.getByRole('button', { name: 'main' })).toBeTruthy();
      expect(compared()).toHaveLength(before);

      refusal = null;
      pickBranch('prod');
      expect(await screen.findByRole('button', { name: 'prod' })).toBeTruthy();
      expect(screen.queryByRole('alert')).toBeNull();
      expect(saved.at(-1)).toEqual(['PATCH', `${LIST}/r1`, { target_branch: 'prod' }]);
      await waitFor(() => expect(compared()).toHaveLength(before + 1)); // on its own branch, which is that one now
    });

    it('lets others compare with another branch without saving anything, also after a refresh', async () => {
      await show('Viewer');
      for (const name of [/^Settings of/, /^Remove/, /^Connect/]) expect(screen.queryByRole('button', { name })).toBeNull();
      pickBranch('prod');
      await waitFor(() => expect(compared().at(-1)).toBe('/api/v1/gitops/drift?repository_id=r1&branch=prod'));
      await idle();
      const before = compared().length;
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
      await waitFor(() => expect(compared()).toHaveLength(before + 1));
      expect(compared().at(-1)).toMatch(/branch=prod$/);
      expect(screen.getByRole('button', { name: 'prod' })).toBeTruthy();
      expect(saved).toEqual([]);
      await idle();
    });

    it('saves only what was changed in its settings, and compares again only when that matters', async () => {
      const clusters = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'prod-us' }];
      await show('admin', { clusters });
      let form = openSettings();
      expect(form.getByLabelText('Folder with the manifests')).toHaveValue('k8s');
      expect(form.getByLabelText('Folder with the manifests')).toHaveFocus();
      expect(form.getByLabelText('New access token')).toHaveAttribute('placeholder', 'Leave empty to keep the saved one');
      fireEvent.click(form.getByRole('button', { name: 'Save changes' })); // nothing to save
      expect(screen.queryByRole('form', { name: 'Repository settings' })).toBeNull();
      expect(saved).toEqual([]);
      expect(screen.getByRole('button', { name: /^Settings of/ })).toHaveFocus();

      form = openSettings();
      const pulls = form.getByRole('checkbox', { name: 'Fixes as pull requests' });
      expect(pulls).toHaveAccessibleDescription(/never merges.*must be allowed to write/s);
      fireEvent.click(pulls);
      const before = compared().length;
      fireEvent.click(form.getByRole('button', { name: 'Save changes' }));
      expect(await screen.findByText('On')).toBeTruthy();
      expect(saved).toEqual([['PATCH', `${LIST}/r1`, { pull_requests: true }]]);
      expect(compared()).toHaveLength(before);

      form = openSettings();
      fireEvent.change(form.getByLabelText('Folder with the manifests'), { target: { value: ' charts/web ' } });
      fireEvent.change(form.getByLabelText('New access token'), { target: { value: 'ghp_new' } });
      fireEvent.click(form.getByRole('checkbox', { name: /^All clusters/ }));
      fireEvent.click(form.getByRole('button', { name: 'Save changes' }));
      expect(form.getByRole('alert')).toHaveTextContent('Choose at least one cluster');
      fireEvent.click(form.getByRole('checkbox', { name: 'prod-us' }));
      fireEvent.click(form.getByRole('button', { name: 'Save changes' }));
      expect(await screen.findByRole('heading', { name: 'acme/fleet charts/web' })).toBeTruthy();
      expect(saved.at(-1)[2]).toEqual({ manifest_path: 'charts/web', auth_token: 'ghp_new', all_clusters: false, cluster_ids: ['c2'] });
      await waitFor(() => expect(compared()).toHaveLength(before + 1));
      expect(card().getByText('prod-us')).toBeTruthy();
      await idle();
    });

    it('keeps its settings open and says why they were not saved', async () => {
      await show();
      refusal = { detail: 'The access token must be allowed to write to this repository.' };
      const form = openSettings();
      fireEvent.click(form.getByRole('checkbox', { name: 'Fixes as pull requests' }));
      fireEvent.click(form.getByRole('button', { name: 'Save changes' }));
      expect(await form.findByRole('alert')).toHaveTextContent('must be allowed to write');
      expect(form.getByRole('button', { name: 'Save changes' })).toBeEnabled();
      expect(screen.getByText('Off')).toBeTruthy();
    });

    it('says that there is nothing to compare with once its clusters are gone, without reading it', async () => {
      connected = [repository({ all_clusters: false, cluster_ids: [] })];
      await show();
      expect(screen.getByText('No cluster to compare with')).toBeTruthy();
      expect(card().getByText('None any more')).toBeTruthy();
      expect(compared()).toEqual([]);
    });
  });

  describe('with several repositories', () => {
    const FIRST = repository();
    const SECOND = repository({ id: 'r2', manifest_path: 'charts/web' });
    const THIRD = repository({ id: 'r3', repo_url: 'https://gitlab.com/acme/shop.git', manifest_path: '' });
    const difference = (over = {}) => ({
      cluster_id: 'c-1', cluster_name: 'eks', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: 'GIT_REPLICA_DRIFT (main)',
      git_value: '3', live_value: '1', gitops_sync_command: 'cmd', ...over,
    });
    const found = (drifts = []) => ({
      git_status: 'READ', git_manifest_source: 'HELM_RENDERED', declared_workloads_count: 1, total_workloads_audited: 1, drifted_workloads_count: drifts.length, drifts,
    });
    let answers, asked, limit;
    const show = async (list) => {
      asked = [];
      apiFetch.mockImplementation((url) => {
        if (url === LIST) return json({ repositories: list, limit });
        const id = new URLSearchParams(url.split('?')[1]).get('repository_id');
        if (!id) return json({});
        asked.push(id);
        return answers[id];
      });
      render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role: 'admin' }} />);
      await screen.findAllByRole('heading', { name: /^acme/ });
    };
    beforeEach(() => { limit = 10; });

    it('reads two at a time and shows each result as it comes', async () => {
      const wait = { r1: deferred(), r2: deferred(), r3: deferred() };
      answers = Object.fromEntries(Object.entries(wait).map(([id, d]) => [id, d.promise]));
      await show([FIRST, SECOND, THIRD]);
      expect(asked).toEqual(['r1', 'r2']);
      const status = (name) => within(screen.getByRole('region', { name })).getByRole('status');
      expect(status('acme/fleet k8s')).toHaveTextContent('acme/fleet, folder k8s: Comparing with Git…');
      await act(async () => wait.r2.resolve({ ok: true, json: () => Promise.resolve(found()) }));
      expect(asked).toEqual(['r1', 'r2', 'r3']);
      expect(status('acme/fleet charts/web')).toHaveTextContent('No differences found');
      expect(status('acme/fleet k8s')).toHaveTextContent('Comparing with Git…');
      expect(screen.getAllByRole('button', { name: 'Comparing…' })[0]).toBeDisabled();
      await act(async () => {
        wait.r1.resolve({ ok: false, json: () => Promise.resolve({}) });
        wait.r3.resolve({ ok: true, json: () => Promise.resolve(found([difference()])) });
      });
      expect(status('acme/fleet k8s')).toHaveTextContent("The comparison couldn't be loaded");
      expect(status('acme/shop top folder')).toHaveTextContent('1 workload differs from Git');
      expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled();
    });

    it('lists all differences together, each with its repository', async () => {
      answers = { r1: json(found([difference()])), r2: json(found([difference({ git_value: '5' })])), r3: json(found()) };
      await show([FIRST, SECOND, THIRD]);
      const rows = await waitFor(() => {
        const all = screen.getAllByRole('row').slice(1);
        expect(all).toHaveLength(2);
        return all.map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent));
      });
      expect(rows.map((cells) => [cells[2], cells[4]])).toEqual([['acme/fleet, folder k8s', '3'], ['acme/fleet, folder charts/web', '5']]);
    });

    it('offers no other one at the limit', async () => {
      answers = { r1: json(found()), r2: json(found()) };
      limit = 2;
      await show([FIRST, SECOND]);
      expect(screen.getByText('2 repositories are connected, which is the most there can be.')).toBeTruthy();
      expect(screen.queryByRole('button', { name: /^Connect/ })).toBeNull();
      await waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled());
    });
  });
});
