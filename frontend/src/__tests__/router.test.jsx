import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { resolveTabFromLocation, VALID_TABS } from '../hooks/useUrlRouter';

describe('URL router helpers and React Router integration', () => {
  it('resolves valid path segments and ?tab= query parameters', () => {
    expect(resolveTabFromLocation('/clusters', new URLSearchParams())).toBe('clusters');
    expect(resolveTabFromLocation('/', new URLSearchParams('tab=alerts'))).toBe('alerts');
    expect(resolveTabFromLocation('/unknown-route', new URLSearchParams())).toBe('overview');
    expect(VALID_TABS.has('settings')).toBe(true);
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
});
