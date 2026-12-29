import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import DriftList from '../components/DriftList';
import RepositoryForm from '../components/RepositoryForm';
import { placeNames, repositoryName } from '../utils/gitRepositories';
import GitOpsPage from '../pages/GitOpsPage';
import { controllerState, differingPart, driftSummary, manifestSource } from '../utils/gitopsDrift';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const READ = {
  git_status: 'READ', git_manifest_source: 'HELM_RENDERED', git_repo_url: 'https://github.com/acme/fleet', target_branch: 'prod',
  available_branches: ['prod'], manifest_path: 'k8s', declared_workloads_count: 3, total_workloads_audited: 2, drifted_workloads_count: 1,
};
const drift = (type, command) => ({
  cluster_id: 'c-1', cluster_name: 'eks', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: `${type} (prod)`,
  git_value: 'x', live_value: 'y', gitops_sync_command: command,
});
const answer = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body) });

describe('driftSummary', () => {
  it('says "no differences" only when workloads were compared', () => {
    expect(driftSummary({ ...READ, drifted_workloads_count: 0 }).tone).toBe('ok');
    expect(driftSummary(READ)).toMatchObject({ tone: 'different', title: '1 workload differs from Git' });
    expect(driftSummary({ ...READ, total_workloads_audited: 0 })).toMatchObject({ tone: 'unknown', title: 'Nothing to compare' });
    expect(driftSummary({ ...READ, git_status: 'NOT_READ' }).tone).toBe('unknown');
    expect(driftSummary({ ...READ, git_status: 'NOT_READ', git_problem: 'There is no folder "k8s".' }).detail).toBe('There is no folder "k8s". Nothing was compared.');
    expect(driftSummary({ ...READ, drifted_workloads_count: 0, git_unread_count: 1 })).toMatchObject({ tone: 'unknown', title: 'No differences in what could be read' });
    expect(driftSummary({ ...READ, git_unread_count: 1 }).tone).toBe('different');
    expect(driftSummary({ git_status: 'NOT_CONNECTED' }).tone).toBe('unknown');
    expect(driftSummary(null).tone).toBe('unknown');
    const nothing = { ...READ, total_workloads_audited: 0 };
    expect(driftSummary(nothing).detail).toContain('none runs in your clusters');
    expect(driftSummary(nothing, true).detail).toContain('none runs in the clusters it is compared with');
  });

  it('names where the manifests came from', () => {
    expect(manifestSource(READ)).toBe('Helm chart');
    expect(manifestSource({ git_status: 'NOT_CONNECTED' })).toBe('Not connected');
    expect(manifestSource({ git_status: 'NOT_READ' })).toBe("Couldn't be read");
  });
});

describe('differingPart', () => {
  it('splits an image where its name, tag or registry starts to differ, never inside a word', () => {
    expect(differingPart('reg.io/shop/web:2.14', 'reg.io/shop/web:2.13')).toEqual(['reg.io/shop/web:', '2.14']);
    expect(differingPart('reg.io/shop/web', 'reg.io/shop/worker')).toEqual(['reg.io/shop/', 'web']);
    expect(differingPart('12', '10')).toEqual(['', '12']);
  });
});

describe('controllerState', () => {
  it('calls only one that was never set up "Not connected"', () => {
    expect(controllerState(null, undefined, 'found')).toBe("Couldn't be loaded");
    expect(controllerState({}, { enabled: true, connected: false }, 'found')).toBe("Doesn't answer");
    expect(controllerState({}, { connected: true }, 'found')).toBe('found');
    expect(controllerState({}, undefined, 'found')).toBe('Not connected');
  });
});

describe('DriftList', () => {
  const writeText = vi.fn();
  beforeEach(() => {
    vi.clearAllMocks();
    writeText.mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  });

  const PROPS = { clusters: [], setSelectedCluster: () => {} };

  it('reports a failed comparison as unknown, not as in sync', async () => {
    apiFetch.mockImplementation(() => answer({}, false));
    const { container } = render(<GitOpsPage {...PROPS} />);
    expect(await screen.findByText("The comparison couldn't be loaded")).toBeTruthy();
    expect(container.textContent).not.toMatch(/in sync|No differences/i);
  });

  it('shows both sides, and since when an offline cluster has not reported', () => {
    const cluster = { id: 'c-1', cluster_id: 'c-1', name: 'eks', cluster_name: 'eks', overall_status: 'Offline', last_checked_at: '2026-12-01 10:00:00 UTC' };
    render(<DriftList {...PROPS} clusters={[cluster]} drifts={[{ ...drift('GIT_REPLICA_DRIFT', 'cmd-scale'), git_value: '4', live_value: '2' }]} />);
    const cells = within(screen.getByText('Different number of copies').closest('tr')).getAllByRole('cell').map((c) => c.textContent);
    expect(cells[1]).toMatch(/last report/i);
    expect(cells.slice(3, 5)).toEqual(['4', '2']);
  });

  it('copies commands without calling the workload synced', async () => {
    const drifts = [drift('GIT_IMAGE_MISMATCH', 'cmd-image'), drift('GIT_REPLICA_DRIFT', 'cmd-scale')];
    render(<DriftList {...PROPS} drifts={drifts} />);
    const [image, scale] = screen.getAllByRole('button', { name: /^Copy the command for web: / });
    fireEvent.click(image);
    await waitFor(() => expect(image).toHaveTextContent('Copied'));
    expect(writeText).toHaveBeenLastCalledWith('cmd-image');
    // The workload's other difference isn't marked, and both are still listed.
    expect(scale).not.toHaveTextContent('Copied');
    expect(screen.getAllByText('web')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'Copy all commands' }));
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith('cmd-image\ncmd-scale'));
  });

  it('says when the browser refuses to copy', async () => {
    writeText.mockRejectedValue(new Error('denied'));
    const toast = vi.fn();
    render(<DriftList {...PROPS} drifts={[drift('GIT_IMAGE_MISMATCH', 'cmd-image')]} triggerToast={toast} />);
    fireEvent.click(screen.getByRole('button', { name: /^Copy the command/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringMatching(/didn't allow copying/), 'error'));
    expect(screen.queryByText('Copied')).toBeNull();
  });
});

describe('the names of repositories', () => {
  it('leaves out the host, and what every address of a host has', () => {
    expect(repositoryName('https://github.com/acme/fleet.git')).toBe('acme/fleet');
    expect(repositoryName('gitlab.com/acme/shop/web/')).toBe('acme/shop/web');
    expect(repositoryName('https://dev.azure.com/acme/shop/_git/fleet')).toBe('acme/shop/fleet');
    expect(repositoryName('https://git.acme.dev')).toBe('https://git.acme.dev');
  });

  it('tells those apart that would be called the same', () => {
    const at = (id, repo_url, manifest_path, target_branch = 'main') => ({ id, repo_url, manifest_path, target_branch });
    expect(placeNames([
      at('a', 'https://github.com/acme/fleet', 'k8s'), at('b', 'https://github.com/acme/fleet', 'k8s', 'prod'),
      at('c', 'https://github.com/acme/fleet', ''), at('d', 'https://gitlab.com/acme/fleet', 'k8s'),
    ])).toEqual({
      a: 'github.com/acme/fleet, folder k8s, branch main', b: 'github.com/acme/fleet, folder k8s, branch prod', c: 'acme/fleet, top folder',
      d: 'gitlab.com/acme/fleet, folder k8s, branch main',
    });
  });
});

describe('RepositoryForm', () => {
  const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'prod-us' }];
  const show = (props = {}) => {
    const onSaved = vi.fn();
    render(<RepositoryForm original={null} clusters={CLUSTERS} onSaved={onSaved} onCancel={vi.fn()} {...props} />);
    fireEvent.change(screen.getByLabelText('Repository address'), { target: { value: ' https://github.com/acme/fleet ' } });
    return onSaved;
  };
  const connect = () => fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
  const sent = () => apiFetch.mock.calls.map(([url, { method, body }]) => [method, url, JSON.parse(body)]);
  beforeEach(() => vi.clearAllMocks());

  it('connects a repository with its folder and token for the chosen clusters', async () => {
    const repository = { id: 'r1' };
    apiFetch.mockImplementation(() => answer({ repository, message: 'Connected.' }));
    const onSaved = show({ another: true });
    expect(screen.getByText(/enter its address again: its saved access token is used/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Folder with the manifests'), { target: { value: ' k8s ' } });
    fireEvent.change(screen.getByLabelText(/^Access token/), { target: { value: 'ghp_x' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /^All clusters/ }));
    connect();
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at least one cluster');
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('checkbox', { name: 'prod-us' }));
    connect();
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(repository, 'Connected.', true));
    expect(sent()).toEqual([['POST', '/api/v1/gitops/repositories', {
      repo_url: 'https://github.com/acme/fleet', auth_token: 'ghp_x', manifest_path: 'k8s', all_clusters: false, cluster_ids: ['c2'],
    }]]);
  });

  it('leaves the folder to the address when none was typed, and says nothing about pull requests yet', async () => {
    apiFetch.mockImplementation(() => answer({ repository: {}, message: '' }));
    const onSaved = show();
    expect(screen.queryByRole('checkbox', { name: 'Fixes as pull requests' })).toBeNull();
    connect();
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(sent()[0][2]).toEqual({ repo_url: 'https://github.com/acme/fleet', all_clusters: true, cluster_ids: [] });
  });

  it('says why a repository was refused, and when the server could not be reached', async () => {
    apiFetch.mockImplementation(() => answer({ detail: 'The repository was not found.' }, false));
    const onSaved = show();
    connect();
    expect(await screen.findByRole('alert')).toHaveTextContent('The repository was not found.');
    apiFetch.mockImplementation(() => Promise.reject(new Error('offline')));
    connect();
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent("The repository couldn't be connected. Try again."));
    expect(onSaved).not.toHaveBeenCalled();
  });
});
