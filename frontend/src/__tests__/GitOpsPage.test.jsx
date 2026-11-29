import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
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
          json: () => Promise.resolve({ git_manifest_source: 'KUSTOMIZE_RENDERED', drifts: [] }),
        });
      }
      return Promise.resolve({ ok: false, json: () => Promise.resolve({}) });
    });

    render(<GitOpsPage clusters={[]} setShowGitOpsModal={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('KUSTOMIZE_RENDERED')).toBeTruthy();
      expect(screen.getByText('checkout-prod')).toBeTruthy();
      expect(screen.getByText('infra-core')).toBeTruthy();
    });
  });
});
