import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import CostRadarModal from '../components/CostRadarModal';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

describe('CostRadarModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('displays live cloud pricing source, provider rate catalog, and detected leaks', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/cost-radar') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              total_monthly_waste_usd: 215.4,
              total_leaks_found: 1,
              pricing_source: 'LIVE_CLOUD_PRICING_API',
              rate_catalog: {
                aws: { label: 'AWS EKS', cpu_core_usd: 26.28, mem_gb_usd: 2.19, source: 'LIVE_API' },
                aks: { label: 'Azure AKS', cpu_core_usd: 26.28, mem_gb_usd: 2.19, source: 'LIVE_API' },
                gke: { label: 'Google GKE', cpu_core_usd: 23.08, mem_gb_usd: 3.09, source: 'LIVE_API' },
              },
              leaks: [
                {
                  id: 'leak-1',
                  resource_name: 'analytics-workload-pool',
                  resource_type: 'Over-Provisioned CPU Allocation',
                  cluster_name: 'aks-analytics',
                  monthly_waste_usd: 215.4,
                  recommendation: 'Right-size CPU',
                  kubectl_cleanup_cmd: 'kubectl set resources deployment -n analytics --requests=cpu=1.2',
                },
              ],
            }),
        });
      }
      if (url === '/api/v1/cost-radar/pricing/config') {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ live_pricing_enabled: true }) });
      }
      return Promise.resolve({ ok: false, json: () => Promise.resolve({}) });
    });

    render(<CostRadarModal onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('LIVE_CLOUD_PRICING_API')).toBeTruthy();
      expect(screen.getByText('analytics-workload-pool')).toBeTruthy();
      expect(screen.getAllByText('LIVE API').length).toBe(3);
    });
  });

  it('says which namespaces it could not check because their usage was not measured', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/cost-radar') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              total_monthly_waste_usd: 0,
              total_leaks_found: 0,
              pricing_source: 'CLOUD_LIST_RATES',
              unmeasured_namespaces: [
                { cluster_name: 'c1', namespace: 'shop' },
                { cluster_name: 'c1', namespace: 'batch' },
              ],
              leaks: [],
            }),
        });
      }
      return Promise.resolve({ ok: false, json: () => Promise.resolve({}) });
    });

    render(<CostRadarModal onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByTestId('cost-unmeasured').textContent).toMatch(/2 namespaces not checked/);
    });
  });
});
