import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import Sidebar from '../components/Sidebar';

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
