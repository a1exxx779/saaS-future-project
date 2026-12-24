import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import GitOpsPage from '../pages/GitOpsPage';
import { GITOPS_CONNECTED_EVENT } from '../utils/gitopsDrift';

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

    render(<GitOpsPage setShowGitOpsModal={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('Kustomize')).toBeTruthy();
      expect(screen.getByText('No differences found.')).toBeTruthy();
      expect(screen.getByText('checkout-prod')).toBeTruthy();
      expect(screen.getByText('infra-core')).toBeTruthy();
    });
  });

  it('claims nothing about Git until a repository is connected, and reloads when one is', async () => {
    let drift = { git_status: 'NOT_CONNECTED', git_repo_url: '', target_branch: 'main', available_branches: [], drifts: [] };
    apiFetch.mockImplementation((url) => {
      const body = url.startsWith('/api/v1/gitops/drift') ? drift : url === '/api/v1/gitops/config' ? { repo_url: '', available_branches: [] } : {};
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
    });
    const open = vi.fn();
    const { container } = render(<GitOpsPage setShowGitOpsModal={open} />);

    expect(await screen.findByText('No Git repository is connected.')).toBeTruthy();
    expect(container.textContent).not.toMatch(/sync(ed|hronized)|github\.com|develop|staging|100%/i);
    expect(screen.queryByLabelText('GitOps manifest path')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Connect a repository' }));
    expect(open).toHaveBeenCalledWith(true);

    drift = {
      git_status: 'READ', git_manifest_source: 'LIVE_GIT_FETCH', git_repo_url: 'https://github.com/acme/fleet', target_branch: 'prod',
      available_branches: ['prod'], manifest_path: 'k8s', declared_workloads_count: 1, total_workloads_audited: 1, drifted_workloads_count: 1,
      drifts: [{
        cluster_name: 'eks', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: 'GIT_IMAGE_MISMATCH (prod)',
        git_declared: 'image: web:2', live_cluster_state: 'image: web:1', gitops_sync_command: 'kubectl set image deployment/web web=web:2 -n shop',
      }],
    };
    act(() => { window.dispatchEvent(new Event(GITOPS_CONNECTED_EVENT)); });
    expect(await screen.findByText('Different image')).toBeTruthy();
    expect(screen.getByText('https://github.com/acme/fleet')).toBeTruthy();
    expect(screen.getByText('Git: image: web:2. Running: image: web:1.')).toBeTruthy();
  });
});
