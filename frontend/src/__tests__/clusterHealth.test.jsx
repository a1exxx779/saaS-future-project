/* global process */
// Every view takes a cluster's health from one rule, so a cluster can't be amber in the table and red in the 3D view.
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { clusterHealth } from '../utils/clusterHealth';
import FleetMap from '../components/FleetMap';
import ClustersPage from '../pages/ClustersPage';

const cluster = (name, overall_status, problematic_pods_count) => ({
  cluster_id: name, name, provider: 'AWS EKS', overall_status, problematic_pods_count,
  ready_nodes: 2, total_nodes: 2, total_pods: 20, issues: [],
});

const Table = ({ clusters }) => <ClustersPage user={null} clusters={clusters} filteredClusters={clusters} loaded loadError="" searchQuery="" />;

describe('clusterHealth', () => {
  it.each([
    ['Healthy', 0, 'healthy'],
    ['Healthy', 3, 'warning'],
    ['Warning', 0, 'warning'],
    ['Warning', 3, 'warning'],
    ['Critical', 4, 'critical'],
    ['Critical', 0, 'critical'],
    ['Unreachable', 0, 'critical'],
    ['Offline', 5, 'offline'],
    [undefined, 0, 'healthy'],
    [null, 1, 'warning'],
  ])('%s with %s failing pods is %s', (status, failing, expected) => {
    expect(clusterHealth(cluster('c', status, failing))).toBe(expected);
  });
});

describe('a cluster with 3 failing pods', () => {
  const fleet = [cluster('three-failing', 'Warning', 3), cluster('five-failing', 'Critical', 5)];

  it.each([
    ['table', Table],
    ['3D view', FleetMap],
  ])('counts as a warning, not as critical, in the %s', (_, View) => {
    render(<View clusters={fleet} onSelectCluster={() => {}} />);
    if (View === Table) fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
    const text = document.body.textContent;
    expect(text).toMatch(/Critical[^0-9]*1(?!\d)/i);
    expect(text).toMatch(/Warning[^0-9]*1(?!\d)/i);
  });

  it('is under Warning, not Critical, in the table filters', () => {
    render(<Table clusters={fleet} />);
    fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
    fireEvent.click(screen.getByRole('button', { name: /critical/i }));
    expect(screen.queryByText('three-failing')).toBeNull();
    expect(screen.getByText('five-failing')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /warning/i }));
    expect(screen.getByText('three-failing')).toBeInTheDocument();
    expect(screen.queryByText('five-failing')).toBeNull();
  });

  it('no view has a failing-pod limit of its own', () => {
    const dir = resolve(process.cwd(), 'src/components');
    const files = readdirSync(dir, { recursive: true }).filter((f) => f.endsWith('.tsx'));
    expect(files.length).toBeGreaterThan(50); // a renamed folder or ending would otherwise check nothing
    for (const file of files) {
      expect(readFileSync(resolve(dir, file), 'utf8'), file).not.toMatch(/problematic_pods_count(?: \|\| 0\))? (?:>|>=|<=|<) [1-9]/);
    }
  });
});
