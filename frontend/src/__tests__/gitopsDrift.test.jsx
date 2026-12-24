import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import GitOpsDriftModal from '../components/GitOpsDriftModal';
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

describe('GitOpsDriftModal', () => {
  const writeText = vi.fn();
  beforeEach(() => {
    vi.clearAllMocks();
    writeText.mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  });

  it('offers to connect a repository when there is none', async () => {
    apiFetch.mockImplementation(() => answer({ git_status: 'NOT_CONNECTED', git_repo_url: '', available_branches: [], drifts: [] }));
    render(<GitOpsDriftModal onClose={vi.fn()} />);
    expect(await screen.findByText('No Git repository is connected')).toBeTruthy();
    expect(screen.getByText('Not connected')).toBeTruthy();
    expect(screen.getByPlaceholderText('e.g. https://github.com/my-org/k8s-manifests')).toHaveProperty('value', '');
    expect(apiFetch).toHaveBeenCalledWith('/api/v1/gitops/drift');
  });

  it('opens with the form for another repository when asked to change it', async () => {
    apiFetch.mockImplementation(() => answer(READ));
    render(<GitOpsDriftModal onClose={vi.fn()} changeRepository />);
    expect(screen.getByPlaceholderText('e.g. https://github.com/my-org/k8s-manifests')).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Close Form' })).toBeTruthy();
  });

  it('reports a failed comparison as unknown, not as in sync', async () => {
    apiFetch.mockImplementation(() => answer({}, false));
    const { container } = render(<GitOpsDriftModal onClose={vi.fn()} />);
    expect(await screen.findByText("The comparison couldn't be loaded")).toBeTruthy();
    expect(container.ownerDocument.body.textContent).not.toMatch(/in sync|No differences/i);
  });

  it('copies commands without calling the workload synced', async () => {
    apiFetch.mockImplementation(() => answer({ ...READ, drifts: [drift('GIT_IMAGE_MISMATCH', 'cmd-image'), drift('GIT_REPLICA_DRIFT', 'cmd-scale')] }));
    render(<GitOpsDriftModal onClose={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole('button', { name: 'Copy command' }))[0]);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Copied' })).toBeTruthy());
    expect(writeText).toHaveBeenLastCalledWith('cmd-image');
    // The workload's other difference isn't marked, and it still differs.
    expect(screen.getAllByRole('button', { name: 'Copy command' })).toHaveLength(1);
    expect(screen.getByText('1 workload differs from Git')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Copy all commands' }));
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith('cmd-image\ncmd-scale'));
  });
});
