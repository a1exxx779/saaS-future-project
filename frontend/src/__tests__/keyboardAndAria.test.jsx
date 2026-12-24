// v4 item 16, part C: keyboard and screen-reader behaviour added in part B, so it stays working: the cluster and
// FAQ search comboboxes, the branch picker, and the FAQ accordion.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import ClusterCombobox from '../components/ClusterCombobox';
import BranchCombobox from '../components/BranchCombobox';
import FaqPage from '../pages/FaqPage';

const CLUSTERS = [
  { cluster_id: 'c-1', name: 'prod-eu', provider: 'EKS', overall_status: 'Healthy' },
  { cluster_id: 'c-2', name: 'prod-us', provider: 'GKE', overall_status: 'Critical' },
  { cluster_id: 'c-3', name: 'staging', provider: 'AKS', overall_status: 'Offline' },
];

describe('ClusterCombobox', () => {
  const open = (onSelect = vi.fn(), selected = null) => {
    render(<ClusterCombobox clusters={CLUSTERS} selectedCluster={selected} onSelectCluster={onSelect} />);
    const trigger = screen.getByRole('button', { name: /Select Cluster \(3\)|prod/ });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    return { onSelect, input: screen.getByRole('combobox', { name: 'Search clusters' }) };
  };

  it('is a combobox that controls a listbox of clusters', () => {
    const { input } = open();
    const listbox = screen.getByRole('listbox', { name: 'Clusters' });
    expect(input).toHaveAttribute('aria-controls', listbox.id);
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(within(listbox).getAllByRole('option')).toHaveLength(3);
  });

  it('moves the active option with the arrow keys, wrapping, and selects it with Enter', () => {
    const { input, onSelect } = open();
    const options = screen.getAllByRole('option');
    expect(input).toHaveAttribute('aria-activedescendant', options[0].id);
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(input).toHaveAttribute('aria-activedescendant', options[1].id);
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    expect(input).toHaveAttribute('aria-activedescendant', options[2].id);
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onSelect).toHaveBeenCalledWith(CLUSTERS[2]);
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('filters by name, provider or status, and marks the selected cluster', () => {
    const { input } = open(vi.fn(), CLUSTERS[1]);
    expect(screen.getByRole('option', { name: /prod-us/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('option', { name: /prod-eu/ })).toHaveAttribute('aria-selected', 'false');
    fireEvent.change(input, { target: { value: 'offline' } });
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([expect.stringContaining('staging')]);
    fireEvent.change(input, { target: { value: 'nothing-matches' } });
    expect(screen.queryAllByRole('option')).toHaveLength(0);
    expect(input).not.toHaveAttribute('aria-activedescendant');
    fireEvent.click(screen.getByRole('button', { name: 'Clear search' }));
    expect(screen.getAllByRole('option')).toHaveLength(3);
  });

  it('closes with Escape and opens again with ArrowDown on the trigger', () => {
    const { input } = open();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
    fireEvent.keyDown(screen.getByRole('button', { name: /Select Cluster/ }), { key: 'ArrowDown' });
    expect(screen.getByRole('listbox')).toBeInTheDocument();
  });
});

describe('BranchCombobox', () => {
  const BRANCHES = ['main', 'develop', 'release/1.4', 'release/1.5'];
  const open = (onSelectBranch = vi.fn()) => {
    render(<BranchCombobox activeBranch="main" availableBranches={BRANCHES} onSelectBranch={onSelectBranch} />);
    const trigger = screen.getByRole('button', { name: /main/ });
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    return { onSelectBranch, input: screen.getByRole('textbox', { name: 'Search branches' }) };
  };

  it('picks the first matching branch with Enter', () => {
    const { input, onSelectBranch } = open();
    fireEvent.change(input, { target: { value: 'release' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onSelectBranch).toHaveBeenCalledWith('release/1.4');
  });

  it('targets a typed branch that does not exist yet with Enter', () => {
    const { input, onSelectBranch } = open();
    fireEvent.change(input, { target: { value: '  hotfix/login  ' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onSelectBranch).toHaveBeenCalledWith('hotfix/login');
  });

  it.each(['https://github.com/acme/other', 'git@github.com:acme/other.git', 'github.com/acme/other'])(
    'explains that %s is a repository, instead of targeting it as a branch', (address) => {
      const { input, onSelectBranch } = open();
      fireEvent.change(input, { target: { value: address } });
      expect(screen.getByText(/This is a repository address, not a branch/)).toBeTruthy();
      expect(screen.queryByText(/Target custom branch/)).toBeNull();
      fireEvent.keyDown(input, { key: 'Enter' });
      expect(onSelectBranch).not.toHaveBeenCalled();
    });

  it('does nothing on Enter with an empty search', () => {
    const { input, onSelectBranch } = open();
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onSelectBranch).not.toHaveBeenCalled();
  });

  it('lets every branch row be reached and picked from the keyboard', () => {
    const { onSelectBranch } = open();
    const row = screen.getByRole('button', { name: 'develop' });
    expect(row).toHaveAttribute('tabindex', '0');
    expect(screen.getByRole('button', { name: 'main', current: true })).toBeInTheDocument();
    fireEvent.keyDown(row, { key: ' ' });
    expect(onSelectBranch).toHaveBeenCalledWith('develop');
  });

  it('closes with Escape', () => {
    const { input } = open();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.queryByRole('textbox', { name: 'Search branches' })).toBeNull();
  });
});

describe('FaqPage', () => {
  beforeEach(() => {
    window.Element.prototype.scrollIntoView = vi.fn();
  });

  const question = (text) => screen.getByRole('button', { name: new RegExp(text) });

  it('opens and closes a question from the keyboard, saying whether it is expanded', () => {
    render(<FaqPage />);
    const header = question('connect my first Kubernetes cluster');
    expect(header).toHaveAttribute('aria-expanded', 'false');
    fireEvent.keyDown(header, { key: 'Enter' });
    expect(header).toHaveAttribute('aria-expanded', 'true');
    const answer = document.getElementById(header.getAttribute('aria-controls'));
    expect(answer).toBeInTheDocument();
    fireEvent.keyDown(header, { key: ' ' });
    expect(header).toHaveAttribute('aria-expanded', 'false');
    expect(document.getElementById(header.getAttribute('aria-controls'))).toBeNull();
  });

  it('suggests matching questions in a listbox and jumps to one with the arrow keys and Enter', () => {
    render(<FaqPage />);
    const search = screen.getByRole('combobox', { name: 'Search the FAQ' });
    fireEvent.focus(search);
    fireEvent.change(search, { target: { value: 'OOM' } });
    expect(search).toHaveAttribute('aria-expanded', 'true');
    const listbox = screen.getByRole('listbox', { name: 'Matching questions' });
    expect(search).toHaveAttribute('aria-controls', listbox.id);
    const options = within(listbox).getAllByRole('option');
    expect(options.length).toBeGreaterThan(0);
    expect(search).not.toHaveAttribute('aria-activedescendant');

    fireEvent.keyDown(search, { key: 'ArrowDown' });
    expect(search).toHaveAttribute('aria-activedescendant', options[0].id);
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    const picked = options[0].textContent;
    fireEvent.keyDown(search, { key: 'Enter' });

    expect(screen.queryByRole('listbox')).toBeNull();
    expect(search).toHaveValue('');
    const expanded = screen.getAllByRole('button', { expanded: true });
    expect(expanded).toHaveLength(1);
    expect(picked).toContain(expanded[0].querySelector('h3').textContent.slice(0, 30));
  });

  it('closes the suggestions with Escape', () => {
    render(<FaqPage />);
    const search = screen.getByRole('combobox', { name: 'Search the FAQ' });
    fireEvent.change(search, { target: { value: 'OOM' } });
    fireEvent.keyDown(search, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(search).toHaveAttribute('aria-expanded', 'false');
  });
});
