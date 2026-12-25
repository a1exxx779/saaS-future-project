import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import DriftList from '../components/DriftList';
import RepositoryForm from '../components/RepositoryForm';
import { driftSummary, manifestSource } from '../utils/gitopsDrift';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const READ = {
  git_status: 'READ', git_manifest_source: 'HELM_RENDERED', git_repo_url: 'https://github.com/acme/fleet', target_branch: 'prod',
  available_branches: ['prod'], manifest_path: 'k8s', declared_workloads_count: 3, total_workloads_audited: 2, drifted_workloads_count: 1,
};
const drift = (type, command) => ({
  cluster_name: 'eks', namespace: 'shop', resource_name: 'web', resource_type: 'Deployment', drift_type: `${type} (prod)`,
  git_declared: 'x', live_cluster_state: 'y', gitops_sync_command: command,
});
const answer = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body) });

describe('driftSummary', () => {
  it('says "no differences" only when workloads were compared', () => {
    expect(driftSummary({ ...READ, drifted_workloads_count: 0 }).tone).toBe('ok');
    expect(driftSummary(READ)).toMatchObject({ tone: 'different', title: '1 workload differs from Git' });
    expect(driftSummary({ ...READ, total_workloads_audited: 0 })).toMatchObject({ tone: 'unknown', title: 'Nothing to compare' });
    expect(driftSummary({ ...READ, git_status: 'NOT_READ' }).tone).toBe('unknown');
    expect(driftSummary({ git_status: 'NOT_CONNECTED' }).tone).toBe('unknown');
    expect(driftSummary(null).tone).toBe('unknown');
  });

  it('names where the manifests came from', () => {
    expect(manifestSource(READ)).toBe('Helm chart');
    expect(manifestSource({ git_status: 'NOT_CONNECTED' })).toBe('Not connected');
    expect(manifestSource({ git_status: 'NOT_READ' })).toBe("Couldn't be read");
  });
});

describe('DriftList', () => {
  const writeText = vi.fn();
  beforeEach(() => {
    vi.clearAllMocks();
    writeText.mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  });

  it('reports a failed comparison as unknown, not as in sync', () => {
    const { container } = render(<DriftList drift={null} loading={false} />);
    expect(screen.getByText("The comparison couldn't be loaded")).toBeTruthy();
    expect(container.textContent).not.toMatch(/in sync|No differences/i);
  });

  it('copies commands without calling the workload synced', async () => {
    const drifts = [drift('GIT_IMAGE_MISMATCH', 'cmd-image'), drift('GIT_REPLICA_DRIFT', 'cmd-scale')];
    render(<DriftList drift={{ ...READ, drifts }} loading={false} />);
    const [image, scale] = screen.getAllByRole('button', { name: /^Copy the command for web: / });
    fireEvent.click(image);
    await waitFor(() => expect(image).toHaveTextContent('Copied'));
    expect(writeText).toHaveBeenLastCalledWith('cmd-image');
    // The workload's other difference isn't marked, and it still differs.
    expect(scale).not.toHaveTextContent('Copied');
    expect(screen.getByText('1 workload differs from Git')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Copy all commands' }));
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith('cmd-image\ncmd-scale'));
  });

  it('says when the browser refuses to copy', async () => {
    writeText.mockRejectedValue(new Error('denied'));
    const toast = vi.fn();
    render(<DriftList drift={{ ...READ, drifts: [drift('GIT_IMAGE_MISMATCH', 'cmd-image')] }} loading={false} triggerToast={toast} />);
    fireEvent.click(screen.getByRole('button', { name: /^Copy the command/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringMatching(/didn't allow copying/), 'error'));
    expect(screen.queryByText('Copied')).toBeNull();
  });
});

describe('RepositoryForm', () => {
  const show = () => {
    const onConnected = vi.fn();
    render(<RepositoryForm repoUrl="" manifestPath="k8s" onConnected={onConnected} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Repository address'), { target: { value: ' https://github.com/acme/fleet ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
    return onConnected;
  };
  beforeEach(() => vi.clearAllMocks());

  it('connects the repository and saves its folder', async () => {
    apiFetch.mockImplementation(() => answer({ ok: true, default_branch: 'prod', message: 'Connected.' }));
    const onConnected = show();
    await waitFor(() => expect(onConnected).toHaveBeenCalledWith('prod', 'Connected.', ''));
    expect(apiFetch.mock.calls.map(([url, { body }]) => [url, JSON.parse(body)])).toEqual([
      ['/api/v1/gitops/repository/connect', { repo_url: 'https://github.com/acme/fleet' }],
      ['/api/v1/gitops/config', { manifest_path: 'k8s' }],
    ]);
  });

  it('says why a repository was refused', async () => {
    apiFetch.mockImplementation(() => answer({ detail: 'The repository was not found.' }, false));
    const onConnected = show();
    expect(await screen.findByRole('alert')).toHaveTextContent('The repository was not found.');
    expect(onConnected).not.toHaveBeenCalled();
  });

  it('says when the repository was connected but its folder was not saved', async () => {
    apiFetch.mockImplementation((url) => (url.endsWith('/connect') ? answer({ ok: true }) : answer({ detail: 'Not a folder.' }, false)));
    const onConnected = show();
    await waitFor(() => expect(onConnected).toHaveBeenCalledWith('main', expect.any(String), expect.stringMatching(/path wasn’t saved: Not a folder\./)));
  });
});
