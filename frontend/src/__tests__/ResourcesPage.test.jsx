import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import ResourcesPage from '../pages/ResourcesPage';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

describe('ResourcesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders Deployment revision and ConfigMap hash changes for connected cluster', async () => {
    apiFetch.mockResolvedValue({
      ok: true,
      json: () =>
        Promise.resolve({
          cluster_id: 'cls-1',
          changes: [
            {
              id: 'ev-1',
              pod_name: 'checkout',
              namespace: 'payments',
              change_type: 'deployment_revision',
              previous_value: 'rev 4',
              new_value: 'rev 5',
              ts: '2026-11-29T12:00:00Z',
            },
            {
              id: 'ev-2',
              pod_name: 'checkout',
              namespace: 'payments',
              change_type: 'configmap_update',
              previous_value: 'configmap/checkout-config sha256:111122223333',
              new_value: 'sha256:ffffeeeedddd',
              ts: '2026-11-29T12:00:00Z',
            },
          ],
        }),
    });

    render(
      <ResourcesPage
        clusters={[{ cluster_id: 'cls-1', name: 'eks-prod', total_nodes: 3, total_pods: 18 }]}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Deployment Revision')).toBeTruthy();
      expect(screen.getByText('ConfigMap Hash')).toBeTruthy();
      expect(screen.getByText(/rev 4 → rev 5/)).toBeTruthy();
    });
  });
});
