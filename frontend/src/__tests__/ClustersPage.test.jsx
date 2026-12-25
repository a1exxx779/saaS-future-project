// UI item 4: the button that removes every cluster names all of them, also while a search shows only a few.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import ClustersPage from '../pages/ClustersPage';

vi.mock('../components/ClusterCard', () => ({ default: ({ cluster }) => <div>{cluster.name}</div> }));

const show = (props) => render(
  <ClustersPage
    filteredClusters={[]} clusterCount={0} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()}
    handleDeleteCluster={vi.fn()} setShowAddModal={vi.fn()} {...props}
  />,
);
const EAST = { cluster_id: 'c-1', name: 'east', overall_status: 'Healthy' };

describe('ClustersPage', () => {
  afterEach(() => vi.restoreAllMocks());

  it('says how many clusters are removed, not how many the search shows', () => {
    const removeAll = vi.fn();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    show({ filteredClusters: [EAST], clusterCount: 3, searchQuery: 'east', handleDeleteAllClusters: removeAll });
    expect(screen.getByRole('heading', { name: 'Clusters (1 of 3)' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Remove All \(3\)/ }));
    expect(confirm.mock.calls[0][0]).toMatch(/all 3 clusters.*This includes the clusters your search hides\./s);
    expect(removeAll).not.toHaveBeenCalled();
  });

  it('tells an empty fleet from a search that matches nothing', () => {
    const setSearchQuery = vi.fn();
    const { rerender } = show();
    expect(screen.getByText('No cluster is connected yet.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Remove All/ })).toBeNull();
    rerender(
      <ClustersPage filteredClusters={[]} clusterCount={3} searchQuery="nope" setSearchQuery={setSearchQuery} setSelectedCluster={vi.fn()}
        handleDeleteCluster={vi.fn()} setShowAddModal={vi.fn()} />,
    );
    expect(screen.getByText(/No cluster matches “nope”/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear the search' }));
    expect(setSearchQuery).toHaveBeenCalledWith('');
  });
});
