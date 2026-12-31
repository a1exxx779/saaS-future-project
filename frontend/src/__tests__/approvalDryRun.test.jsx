// v4 item 19, part A: a fix waiting for approval shows what it changes and the agent's dry run, which can be run again.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, renderHook, waitFor, act, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import ApprovalReview, { ApprovalBrief, formatAge } from '../components/ApprovalReview';
import { useClusters } from '../hooks/useClusters';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: { playSuccess: vi.fn(), playOrbitPing: vi.fn() } }));

import { apiFetch } from '../api/client';

const reply = (status, body) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });

const PREVIEW = {
  action: 'restart',
  workload: 'web',
  namespace: 'shop',
  change: 'Restarts every pod of web in shop: each is replaced by a new copy of the same version.',
  pods_replaced: 3,
  replicas: 3,
  ready_replicas: 3,
  strategy: 'RollingUpdate',
  image: 'shop/web:1.4.2',
  revision: '7',
  cluster_wide: false,
  impact: { level: 'no_interruption_expected', summary: '3 of 3 copies are ready, so the others keep serving.' },
  data_age_seconds: 42,
};

const dryRun = (state, extra = {}) => ({
  state,
  requested_at: null,
  completed_at: null,
  unavailable_reason: null,
  workload: null,
  container: null,
  memory_limit: null,
  commands: null,
  details: null,
  stderr: null,
  ...extra,
});

const pending = (dry) => ({
  action_id: 'act-1',
  cluster_id: 'c-1',
  cluster_name: 'prod-eu',
  namespace: 'shop',
  pod_name: 'web-7d9f8b6c5d-abcde',
  action_type: 'restart',
  status: 'PENDING_APPROVAL',
  preview: PREVIEW,
  dry_run: dry,
});

describe('ApprovalReview', () => {
  it('shows what the fix changes and who would notice', () => {
    render(<><ApprovalBrief preview={PREVIEW} /><ApprovalReview preview={PREVIEW} /></>);
    expect(screen.getByText(/^Restarts every pod of web/)).toBeInTheDocument(); // once
    expect(screen.getByText('3 pods replaced')).toBeInTheDocument();
    expect(screen.getByText('3 of 3 ready now')).toBeInTheDocument();
    expect(screen.getByText('Revision 7')).toBeInTheDocument();
    expect(screen.getByText('shop/web:1.4.2')).toHaveClass('approval-review-mono');
    expect(screen.getByText(/so the others keep serving/)).toHaveClass('approval-tone-ok');
    expect(screen.getByText("From the agent's report 42 s ago.")).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Dry run' })).toBeNull();
  });

  it('words pods and cluster-wide changes', () => {
    const both = (preview) => <><ApprovalBrief preview={preview} /><ApprovalReview preview={preview} /></>;
    const { rerender } = render(both({ ...PREVIEW, pods_replaced: 1, cluster_wide: true, impact: { level: 'interruption_expected', summary: 'Down briefly.' } }));
    expect(screen.getByText('1 pod replaced')).toBeInTheDocument();
    expect(screen.getByText('Affects the whole cluster.')).toBeInTheDocument();
    expect(screen.getByText('Down briefly.')).toHaveClass('approval-tone-danger');
    rerender(both({ ...PREVIEW, pods_replaced: 0, impact: { level: 'unknown', summary: 'No data.' }, data_age_seconds: null }));
    expect(screen.getByText('No pod replaced')).toBeInTheDocument();
    expect(screen.getByText('No data.')).toHaveClass('approval-tone-muted');
    expect(screen.queryByText(/From the agent's report/)).toBeNull();
  });

  it('renders nothing without a preview or a dry run', () => {
    const { container } = render(<ApprovalReview />);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows a passed dry run with its commands and the memory limit it would set', () => {
    render(
      <ApprovalReview
        dryRun={dryRun('PASSED', {
          details: 'Kubernetes accepted the change in a server-side dry run. Nothing was changed.',
          commands: ['kubectl set resources deployment/web -n shop -c app --limits=memory=512Mi --dry-run=server'],
          memory_limit: '512Mi',
          container: 'app',
        })}
        onRunDryRun={vi.fn()}
      />,
    );
    expect(screen.getByText('Passed')).toHaveClass('approval-tone-ok');
    expect(screen.getByText(/Nothing was changed/)).toBeInTheDocument();
    expect(screen.getByText('512Mi')).toBeInTheDocument();
    expect(screen.getByText(/container app/)).toBeInTheDocument();
    expect(screen.getByText(/--dry-run=server/)).toHaveClass('approval-review-code');
    expect(screen.getByRole('button', { name: 'Run the dry run again' })).toBeEnabled();
  });

  it('shows why a dry run failed', () => {
    render(<ApprovalReview dryRun={dryRun('FAILED', { details: 'Allow it with rbac.profile=remediation.', stderr: 'Error from server (Forbidden)' })} />);
    expect(screen.getByText('Failed')).toHaveClass('approval-tone-danger');
    expect(screen.getByText('Error from server (Forbidden)')).toHaveClass('approval-review-error');
    expect(screen.getByText(/rbac.profile=remediation/)).toBeInTheDocument();
    // No handler: no button.
    expect(screen.queryByRole('button')).toBeNull();
  });

  it.each([
    ['REQUESTED', 'Waiting for the agent', /with its next report/, false],
    ['SENT', 'Waiting for the agent', /with its next report/, false],
    ['NO_ANSWER', 'No answer', /didn't answer/, true],
    ['NOT_RUN', 'Not run', /Not checked yet/, true],
  ])('explains the %s state', (state, label, text, rerunnable) => {
    render(<ApprovalReview dryRun={dryRun(state)} onRunDryRun={vi.fn()} />);
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByRole('button') !== null).toBe(rerunnable);
  });

  it('says why no dry run can be made, without offering one', () => {
    render(<ApprovalReview dryRun={dryRun('UNAVAILABLE', { unavailable_reason: 'Update the agent to 1.10.0 or later.' })} onRunDryRun={vi.fn()} />);
    expect(screen.getByText('Not available')).toBeInTheDocument();
    expect(screen.getByText('Update the agent to 1.10.0 or later.')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('disables the button while asking', () => {
    render(<ApprovalReview dryRun={dryRun('NOT_RUN')} onRunDryRun={vi.fn()} running />);
    expect(screen.getByRole('button', { name: 'Asking the agent…' })).toBeDisabled();
  });

  it('formats the age of the report', () => {
    expect(formatAge(5)).toBe('5 s');
    expect(formatAge(-3)).toBe('0 s');
    expect(formatAge(150)).toBe('3 min');
    expect(formatAge(7200)).toBe('2 h');
  });
});

describe('The Approvals page', () => {
  beforeEach(() => apiFetch.mockReset());

  it('shows each pending fix with its preview and dry run, and asks for a new dry run', async () => {
    let dry = dryRun('NO_ANSWER');
    apiFetch.mockImplementation((url, opts) => {
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [pending(dry)] });
      if (url === '/api/v1/remediations/act-1/dry-run' && opts?.method === 'POST') {
        dry = dryRun('REQUESTED');
        return reply(200, { action_id: 'act-1', dry_run: dry });
      }
      return reply(200, {});
    });
    const toast = vi.fn();
    render(<ApprovalsPage clusters={[]} triggerToast={toast} />, { wrapper: MemoryRouter });
    expect(await screen.findByText('3 pods replaced')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Run the dry run again' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Dry run requested: the agent checks the fix with its next report.', 'info'));
    expect(await screen.findAllByText('Waiting for the agent')).toHaveLength(2); // before the decision, and in the details
    expect(screen.queryByRole('button', { name: /dry run/i })).toBeNull();
  });

  it('reports why a dry run could not be requested', async () => {
    apiFetch.mockImplementation((url, opts) => {
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [pending(dryRun('NOT_RUN'))] });
      if (opts?.method === 'POST') return reply(409, { detail: 'A dry run of this fix is already waiting for the agent.' });
      return reply(200, {});
    });
    const toast = vi.fn();
    render(<ApprovalsPage clusters={[]} triggerToast={toast} />, { wrapper: MemoryRouter });
    fireEvent.click(await screen.findByRole('button', { name: 'Run a dry run' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('A dry run of this fix is already waiting for the agent.', 'error'));
  });

  it('reports a network failure', async () => {
    apiFetch.mockImplementation((url, opts) => {
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [pending(dryRun('NOT_RUN'))] });
      if (opts?.method === 'POST') return Promise.reject(new TypeError('Failed to fetch'));
      return reply(200, {});
    });
    const toast = vi.fn();
    render(<ApprovalsPage clusters={[]} triggerToast={toast} />, { wrapper: MemoryRouter });
    fireEvent.click(await screen.findByRole('button', { name: 'Run a dry run' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Could not request a dry run.', 'error'));
    expect(screen.getByRole('button', { name: 'Run a dry run' })).toBeEnabled();
  });
});

describe('The live stream', () => {
  let streams;
  beforeEach(() => {
    apiFetch.mockReset();
    apiFetch.mockImplementation(() => reply(200, []));
    streams = [];
    vi.stubGlobal(
      'EventSource',
      class {
        constructor() {
          streams.push(this);
        }
        close() {}
      },
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it('tells the Approvals page to refresh when a dry run is answered, without a toast', async () => {
    const toast = vi.fn();
    const updates = [];
    const onUpdate = (e) => updates.push(e.detail);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    try {
      renderHook(() => useClusters('session-token', toast));
      await waitFor(() => expect(streams).toHaveLength(1));
      act(() => {
        streams[0].onmessage({ data: JSON.stringify({ event: 'REMEDIATION_DRY_RUN', cluster_id: 'c-1', action_id: 'act-1', status: 'PASSED' }) });
      });
      expect(updates).toEqual([{ cluster_id: 'c-1' }]);
      expect(toast).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    }
  });
});
