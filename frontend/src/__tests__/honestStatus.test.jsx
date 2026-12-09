import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import Sidebar from '../components/Sidebar';
import ScorecardModal from '../components/ScorecardModal';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

const ok = (body) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });

describe('Sidebar reads status and version from the backend', () => {
  beforeEach(() => {
    apiFetch.mockReset();
  });

  it('shows the version and ready state the API reports', async () => {
    apiFetch.mockImplementation((url) =>
      url === '/api/v1/system/status' ? ok({ version: '9.8.7', ready: true }) : ok({}),
    );
    render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} />);
    expect(await screen.findByText('Backend ready')).toBeInTheDocument();
    expect(screen.getByText('ZELQORA v9.8.7')).toBeInTheDocument();
    expect(screen.queryByText(/All Systems Operational/i)).not.toBeInTheDocument();
  });

  it('says the backend is not ready when the status call fails', async () => {
    apiFetch.mockImplementation(() => Promise.reject(new Error('down')));
    render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} />);
    expect(await screen.findByText('Backend not ready')).toBeInTheDocument();
  });

  it('says the backend is not ready when the database check fails', async () => {
    apiFetch.mockImplementation(() => ok({ version: '9.8.7', ready: false }));
    render(<Sidebar activeTab="overview" setActiveTab={vi.fn()} />);
    expect(await screen.findByText('Backend not ready')).toBeInTheDocument();
  });
});

describe('ScorecardModal shows measured values only', () => {
  beforeEach(() => {
    apiFetch.mockReset();
  });

  it('shows N/A for MTTR when nothing was measured and makes no SLA claim', async () => {
    apiFetch.mockImplementation(() =>
      ok({
        cluster_id: 'c-1',
        cluster_name: 'c-1',
        incident_free_percentage: 'N/A',
        incident_status: 'OPEN_INCIDENTS',
        incidents_detected: 2,
        incidents_resolved: 0,
        incidents_unmeasured: 1,
        mean_time_to_recover_minutes: null,
        shareable_url: null,
      }),
    );
    render(<ScorecardModal clusterId="c-1" onClose={vi.fn()} />);
    expect(await screen.findByText(/OPEN INCIDENTS/)).toBeInTheDocument();
    expect(screen.getAllByText('N/A').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/SLA VERIFIED/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/nullm/)).not.toBeInTheDocument();
  });
});
