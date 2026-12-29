import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import GitOpsPage from '../pages/GitOpsPage';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

describe('GitOpsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders live Argo CD apps, Flux resources, and Kustomize rendered drift source', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/gitops/config') {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ target_branch: 'main', repo_url: 'https://github.com/acme/fleet', available_branches: ['main'] }),
        });
      }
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
      if (url === '/api/v1/gitops/drift') {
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

  it('claims nothing about Git until a repository is connected, and reloads when one is', async () => {
    let drift = { git_status: 'NOT_CONNECTED', git_repo_url: '', target_branch: 'main', available_branches: [], drifts: [] };
    apiFetch.mockImplementation((url) => {
      const body = url.startsWith('/api/v1/gitops/drift') ? drift : url === '/api/v1/gitops/config' ? { repo_url: '', available_branches: [] } : url.endsWith('/connect') ? { ok: true, default_branch: 'prod' } : {};
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
    });
    const { container } = render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role: 'Admin' }} />);

    expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
    expect(container.textContent).not.toMatch(/sync(ed|hronized)|github\.com|develop|staging|100%/i);
    expect(screen.queryByLabelText('GitOps manifest path')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Connect a repository' }));
    expect(screen.getByLabelText('Repository address')).toHaveValue('');

    drift = {
      git_status: 'READ', git_manifest_source: 'LIVE_GIT_FETCH', git_repo_url: 'https://github.com/acme/fleet', target_branch: 'prod',
      available_branches: ['prod'], manifest_path: 'k8s', declared_workloads_count: 1, total_workloads_audited: 1, drifted_workloads_count: 1,
      drifts: [{
        cluster_id: 'c-1', cluster_name: 'eks', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: 'GIT_IMAGE_MISMATCH (prod)',
        git_value: 'acme/web:2', live_value: 'acme/web:1', gitops_sync_command: 'kubectl set image deployment/web web=web:2 -n shop',
      }],
    };
    fireEvent.change(screen.getByLabelText('Repository address'), { target: { value: 'https://github.com/acme/fleet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(await screen.findByText('Different image')).toBeTruthy();
    expect(screen.getByText('https://github.com/acme/fleet')).toBeTruthy();
    const [, , , inGit, running] = screen.getByText('Different image').closest('tr').querySelectorAll('td');
    expect(inGit).toHaveTextContent('acme/web:2');
    expect(running).toHaveTextContent('acme/web:1');
    expect(running.querySelector('mark')).toHaveTextContent(/^1$/);
    expect(screen.queryByRole('form', { name: 'Git repository' })).toBeNull();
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
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      expect(await screen.findByText('Argo CD and Flux settings saved.')).toBeTruthy();
      expect(sent).toEqual([{
        argocd_enabled: true, argocd_url: 'https://argo.acme.dev', argocd_token: null, flux_enabled: true, flux_url: '', flux_token: 'secret', flux_namespace: 'flux-system',
      }]);
      expect(screen.getByLabelText('Flux token')).toHaveValue('new...tok');
      fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
      expect(await screen.findByText('Flux refused the token.')).toBeTruthy();
    });

    it('has no form to save when the saved settings could not be loaded, and none for others', async () => {
      await show({});
      fireEvent.click(screen.getByRole('button', { name: 'Argo CD and Flux' }));
      expect(await screen.findByText(/Couldn’t load the Argo CD and Flux settings/)).toBeTruthy();
      expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
    });

    it('offers the settings to admins only: the server refuses everybody else', async () => {
      await show({}, 'Operator');
      expect(screen.queryByRole('button', { name: 'Argo CD and Flux' })).toBeNull();
    });
  });

  describe('with a repository connected', () => {
    const REPO = 'https://github.com/acme/fleet';
    let connected, saved, refusal;

    beforeEach(() => {
      connected = true;
      saved = [];
      refusal = null;
      const json = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body) });
      apiFetch.mockImplementation((url, options = {}) => {
        if (options.method) {
          saved.push([options.method, url, options.body ? JSON.parse(options.body) : null]);
          if (refusal) return json(refusal, false);
          if (options.method === 'DELETE') connected = false;
          return json({});
        }
        const repo = connected
          ? { target_branch: 'main', available_branches: ['main', 'prod'], manifest_path: 'k8s' }
          : { target_branch: 'main', available_branches: [], manifest_path: 'k8s/overlays/production' };
        if (url === '/api/v1/gitops/config') return json({ ...repo, repo_url: connected ? REPO : '' });
        if (url.startsWith('/api/v1/gitops/drift')) {
          const branch = new URLSearchParams(url.split('?')[1]).get('branch');
          return json({
            ...repo, target_branch: branch || 'main', git_repo_url: connected ? REPO : '', drifts: [],
            git_status: connected ? 'NOT_READ' : 'NOT_CONNECTED',
          });
        }
        return json({});
      });
    });
    afterEach(() => vi.restoreAllMocks());

    const show = async (role = 'Admin') => {
      render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role }} />);
      await screen.findByText(REPO);
      await waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled());
    };
    const pickBranch = (name) => {
      fireEvent.click(screen.getByRole('button', { name: 'main' }));
      const search = screen.getByLabelText('Search branches');
      fireEvent.change(search, { target: { value: name } });
      fireEvent.keyDown(search, { key: 'Enter' });
    };

    it('lets an admin change it', async () => {
      await show();
      fireEvent.click(screen.getByRole('button', { name: 'Change repository' }));
      expect(screen.getByLabelText('Repository address')).toHaveValue(REPO);
    });

    it('removes it only after a confirmation, and then shows none', async () => {
      await show();
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
      fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
      expect(confirm.mock.calls[0][0]).toMatch(/access token is deleted too/);
      expect(saved).toEqual([]);

      confirm.mockReturnValue(true);
      fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
      expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
      expect(saved).toEqual([['DELETE', '/api/v1/gitops/repository', null]]);
      expect(screen.queryByText(REPO)).toBeNull();
      expect(screen.getByRole('button', { name: 'Connect a repository' })).toBeTruthy();
    });

    it('does not bring it back when a comparison asked for earlier is answered after the removal', async () => {
      await show();
      const usual = apiFetch.getMockImplementation();
      let release;
      apiFetch.mockImplementation((url, options) => (url === '/api/v1/gitops/drift?branch=main'
        ? new Promise((resolve) => {
          release = () => resolve({
            ok: true, json: () => Promise.resolve({ git_status: 'NOT_READ', git_repo_url: REPO, target_branch: 'main', manifest_path: 'k8s', drifts: [] }),
          });
        })
        : usual(url, options)));
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
      expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
      await act(async () => release());
      expect(screen.queryByText(REPO)).toBeNull();
      expect(screen.getByText('No Git repository is connected')).toBeTruthy();
      expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled();
    });

    it('keeps it and says why when it could not be removed', async () => {
      await show();
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      refusal = { detail: 'Not now.' };
      fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Not now.');
      expect(screen.getByText(REPO)).toBeTruthy();
    });

    it('names the parts that could not be read, and how many more there are', async () => {
      const usual = apiFetch.getMockImplementation();
      const unread = Array.from({ length: 10 }, (_, n) => `k8s/kustomization.yaml: https://x.example/${n} is outside this repository`);
      apiFetch.mockImplementation((url, options) => (url.startsWith('/api/v1/gitops/drift')
        ? Promise.resolve({
          ok: true,
          json: () => Promise.resolve({
            git_status: 'READ', git_repo_url: REPO, target_branch: 'main', manifest_path: '', declared_workloads_count: 1, total_workloads_audited: 1,
            drifted_workloads_count: 0, drifts: [], git_unread: unread, git_unread_count: 12,
          }),
        })
        : usual(url, options)));
      await show();
      expect(screen.getByText('No differences in what could be read')).toBeTruthy();
      const parts = screen.getByText('12 parts of the repository couldn’t be read').closest('details');
      expect([...parts.querySelectorAll('li')].map((li) => li.textContent)).toEqual([...unread, 'and 2 more']);
      expect(screen.getByLabelText('GitOps manifest path')).toHaveValue('');
    });

    it('starts a first connection without a guessed folder', async () => {
      connected = false;
      render(<GitOpsPage clusters={[]} setSelectedCluster={() => {}} user={{ role: 'Admin' }} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Connect a repository' }));
      expect(screen.getByLabelText(/^Folder with the manifests/)).toHaveValue('');
    });

    it('says why a branch was refused and goes back to the one before', async () => {
      await show();
      refusal = { detail: "The repository has no branch named 'nope'." };
      pickBranch('nope');
      expect(await screen.findByRole('alert')).toHaveTextContent("The repository has no branch named 'nope'.");
      expect(screen.getByRole('button', { name: 'main' })).toBeTruthy();
      expect(apiFetch).not.toHaveBeenCalledWith('/api/v1/gitops/drift?branch=nope');

      refusal = null;
      pickBranch('prod');
      expect(await screen.findByRole('button', { name: 'prod' })).toBeTruthy();
      expect(screen.queryByRole('alert')).toBeNull();
      await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/gitops/drift?branch=prod'));
    });

    it('says when a manifest path was not saved', async () => {
      await show();
      refusal = {};
      fireEvent.click(screen.getByRole('button', { name: 'Save folder' }));
      expect(await screen.findByRole('alert')).toHaveTextContent("The change couldn't be saved. Try again.");
      expect(screen.getByRole('button', { name: 'Save folder' })).toBeEnabled();
    });

    it('lets others compare with another branch without saving anything', async () => {
      await show('Viewer');
      for (const name of ['Change repository', 'Remove', 'Save folder']) expect(screen.queryByRole('button', { name })).toBeNull();
      expect(screen.getByLabelText('GitOps manifest path')).toHaveAttribute('readonly');
      pickBranch('prod');
      await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/gitops/drift?branch=prod'));
      expect(saved).toEqual([]);
    });
  });
});
