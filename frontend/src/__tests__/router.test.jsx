import React, { useState } from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { resolveTabFromLocation, VALID_TABS, useUrlRouter } from '../hooks/useUrlRouter';

describe('URL router helpers and React Router integration', () => {
  it('resolves valid path segments and ?tab= query parameters', () => {
    expect(resolveTabFromLocation('/clusters', new URLSearchParams())).toBe('clusters');
    expect(resolveTabFromLocation('/showcase', new URLSearchParams())).toBe('showcase');
    expect(resolveTabFromLocation('/', new URLSearchParams('tab=alerts'))).toBe('alerts');
    expect(resolveTabFromLocation('/unknown-route', new URLSearchParams())).toBe('overview');
    expect(VALID_TABS.has('settings')).toBe(true);
    expect(VALID_TABS.has('showcase')).toBe(true);
  });

  it('renders the matching route inside MemoryRouter', () => {
    render(
      <MemoryRouter initialEntries={['/clusters']}>
        <Routes>
          <Route path="/" element={<div>Overview Route</div>} />
          <Route path="/clusters" element={<div>Clusters Route</div>} />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText('Clusters Route')).toBeInTheDocument();
  });

  it('preserves ?cluster= deep-link while clusters are loading and hydrates once loaded', () => {
    function RouterHarness({ clusters }) {
      const [activeTab, setActiveTab] = useState('overview');
      const [selectedCluster, setSelectedCluster] = useState(null);
      const location = useLocation();
      useUrlRouter({ activeTab, setActiveTab, selectedCluster, setSelectedCluster, clusters });
      return (
        <div>
          <span data-testid="search">{location.search}</span>
          <span data-testid="selected">{selectedCluster?.cluster_id || 'none'}</span>
        </div>
      );
    }

    const { rerender } = render(
      <MemoryRouter initialEntries={['/?cluster=cluster-01']}>
        <RouterHarness clusters={[]} />
      </MemoryRouter>
    );

    expect(screen.getByTestId('search')).toHaveTextContent('?cluster=cluster-01');
    expect(screen.getByTestId('selected')).toHaveTextContent('none');

    rerender(
      <MemoryRouter initialEntries={['/?cluster=cluster-01']}>
        <RouterHarness clusters={[{ cluster_id: 'cluster-01', name: 'Prod' }]} />
      </MemoryRouter>
    );

    expect(screen.getByTestId('selected')).toHaveTextContent('cluster-01');
    expect(screen.getByTestId('search')).toHaveTextContent('?cluster=cluster-01');
  });
});
