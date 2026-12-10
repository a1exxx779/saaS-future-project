// Audit v4 item 11, part B: the on-call pages' own controls stay usable on a phone.
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import ClustersPage from '../pages/ClustersPage';
import AiChatWindow from '../components/AiChatWindow';

const CLUSTER = {
  cluster_id: 'c-1',
  name: 'Production US-East Primary',
  provider: 'Azure AKS',
  overall_status: 'Warning',
  total_nodes: 3,
  ready_nodes: 3,
  total_pods: 12,
  problematic_pods_count: 1,
  issues: [],
  namespaces: [],
  last_checked_at: '2026-12-10 00:55:48 UTC',
};

const renderClusters = () =>
  render(
    <ClustersPage
      filteredClusters={[CLUSTER]}
      searchQuery=""
      setSearchQuery={vi.fn()}
      setSelectedCluster={vi.fn()}
      setShowAddModal={vi.fn()}
      handleDeleteCluster={vi.fn()}
      handleDeleteAllClusters={vi.fn()}
    />
  );

describe('Clusters page', () => {
  beforeEach(() => localStorage.clear());

  it('has a named view switch that says which view is shown', () => {
    renderClusters();
    const views = within(screen.getByRole('group', { name: 'Cluster view' }));
    expect(views.getByRole('button', { name: 'Cards' })).toHaveAttribute('aria-pressed', 'true');
    expect(views.getByRole('button', { name: 'Table' })).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(views.getByRole('button', { name: 'Table' }));
    expect(views.getByRole('button', { name: 'Table' })).toHaveAttribute('aria-pressed', 'true');
    expect(views.getByRole('button', { name: 'Cards' })).toHaveAttribute('aria-pressed', 'false');
    expect(localStorage.getItem('zelqora_fleet_view_mode')).toBe('table');
  });

  it('puts the table in a focusable region that can scroll sideways', () => {
    localStorage.setItem('zelqora_fleet_view_mode', 'table');
    renderClusters();
    const region = screen.getByRole('region', { name: 'Clusters table' });
    expect(region).toHaveClass('table-scroll');
    expect(region).toHaveAttribute('tabindex', '0');
    expect(within(region).getByRole('table')).toBeInTheDocument();
  });

  it('keeps the card actions together in their own row', () => {
    const { container } = renderClusters();
    const actions = container.querySelector('.cluster-card-footer .cluster-card-actions');
    expect(actions).not.toBeNull();
    expect(within(actions).getByRole('button', { name: /Inspect/ })).toBeInTheDocument();
  });
});

describe('Copilot button', () => {
  it('keeps its name when only its icon shows', () => {
    render(<AiChatWindow clusters={[]} triggerToast={vi.fn()} />);
    const fab = screen.getByRole('button', { name: 'AI SRE Copilot' });
    expect(fab).toHaveClass('copilot-fab');
    expect(fab.querySelector('.copilot-fab-label')).toHaveTextContent('AI SRE Copilot');
  });
});
