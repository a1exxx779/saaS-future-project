import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import '@testing-library/jest-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';
import { ClusterDetailBanners } from '../components/cluster-detail/ClusterDetailBanners';
import ClusterQuickFix from '../components/ClusterQuickFix';
import { classifyRemediationAction } from '../utils/remediationClassifier';
import { describeAction, describeRemediationStatus, isRemediationInFlight } from '../utils/remediationStatus';

const plan = (over) => ({
  kind: 'oom_killed',
  problem: "Container 'app' used more memory than its limit and was killed (OOMKilled, exit code 137).",
  action: 'scale_memory',
  automatic: true,
  fix: "Raise the memory limit of container 'app' by 50% of its current value.",
  command: 'kubectl set resources deployment/api -n prod -c app --limits=memory=<current limit x 1.5>',
  needs_approval: false,
  may_not_help: false,
  ...over,
});

const PENDING_PLAN = plan({
  kind: 'unschedulable',
  problem: 'Pod worker-1 is waiting for a node to run on: 0/3 nodes are available: 3 Insufficient memory.',
  action: null,
  automatic: false,
  fix: 'Add node capacity, or lower the pod\'s CPU/memory requests.',
  command: 'kubectl describe pod worker-1 -n prod',
});

const issue = (fixPlan, over = {}) => ({
  pod_name: 'api-7b89f5d69-x92kl',
  namespace: 'prod',
  status: 'OOMKilled',
  restart_count: 2,
  fix_plan: fixPlan,
  restart_impact: { level: 'no_interruption_expected', summary: '3 of 3 copies are ready.' },
  ...over,
});

const tabProps = {
  workloadView: 'failing',
  setWorkloadView: vi.fn(),
  workloadSearch: '',
  setWorkloadSearch: vi.fn(),
};

afterEach(() => {
  vi.restoreAllMocks();
  apiFetch.mockReset();
});

describe('self-heal button follows the backend plan', () => {
  it('runs the planned action and says what it does', () => {
    const handleSelfHeal = vi.fn();
    render(<ClusterIssuesTab {...tabProps} handleSelfHeal={handleSelfHeal} cluster={{ cluster_id: 'c1', issues: [issue(plan())] }} />);
    expect(screen.getByRole('note', { name: 'Self-heal plan' })).toHaveTextContent('OOMKilled');
    expect(screen.getByRole('note', { name: 'Self-heal plan' })).toHaveTextContent('What the fix does:');
    fireEvent.click(screen.getByRole('button', { name: /Raise the memory limit/i }));
    expect(handleSelfHeal).toHaveBeenCalledWith('api-7b89f5d69-x92kl', 'prod', 'scale_memory');
  });

  it('offers no button action when no automatic fix would help, and says what to do', () => {
    const handleSelfHeal = vi.fn();
    render(
      <ClusterIssuesTab
        {...tabProps}
        handleSelfHeal={handleSelfHeal}
        cluster={{ cluster_id: 'c1', issues: [issue(PENDING_PLAN, { pod_name: 'worker-1', status: 'Pending', restart_impact: null })] }}
      />,
    );
    const button = screen.getByRole('button', { name: /No automatic fix/i });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(handleSelfHeal).not.toHaveBeenCalled();
    const note = screen.getByRole('note', { name: 'Self-heal plan' });
    expect(note).toHaveTextContent('No safe automatic fix:');
    expect(note).toHaveTextContent('Insufficient memory');
    expect(screen.queryByRole('note', { name: /Restart impact/ })).not.toBeInTheDocument();
    expect(screen.getByText('kubectl describe pod worker-1 -n prod')).toBeInTheDocument();
  });

  it('asks before clearing finalizers and does nothing when cancelled', () => {
    const handleSelfHeal = vi.fn();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const stuck = plan({ kind: 'stuck_terminating', action: 'clear_finalizers', needs_approval: true, problem: 'Pod is stuck deleting.' });
    render(<ClusterIssuesTab {...tabProps} handleSelfHeal={handleSelfHeal} cluster={{ cluster_id: 'c1', issues: [issue(stuck)] }} />);
    fireEvent.click(screen.getByRole('button', { name: /Clear finalizers \(asks first\)/i }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('Pod is stuck deleting.'));
    expect(handleSelfHeal).not.toHaveBeenCalled();
  });

  it.each([[false, 'btn-primary', 'What the fix does:'], [true, 'btn-secondary', 'What to do:']])('has a main button for a job only until running it again failed (%s)', (already_tried, look, label) => {
    const held = plan({ kind: 'job_failed', action: 'rerun_job', needs_approval: true, already_tried });
    render(<ClusterIssuesTab {...tabProps} handleSelfHeal={vi.fn()} cluster={{ cluster_id: 'c1', issues: [issue(held, { pod_name: 'migrate' })] }} />);
    expect(screen.getByRole('button', { name: 'Run the job again (needs approval)' })).toHaveClass(look);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it.each([
    ['rerun_job', 'Run the job again', 'Run a job again'],
    ['grow_volume', 'Make the volume bigger', 'Make a volume bigger'],
  ])('sends %s without a question of its own: the server holds it for approval', (action, label, past) => {
    const handleSelfHeal = vi.fn();
    const confirm = vi.spyOn(window, 'confirm');
    const held = plan({ kind: 'job_failed', action, needs_approval: true });
    render(<ClusterIssuesTab {...tabProps} handleSelfHeal={handleSelfHeal} cluster={{ cluster_id: 'c1', issues: [issue(held, { pod_name: 'migrate' })] }} />);
    fireEvent.click(screen.getByRole('button', { name: `${label} (needs approval)` }));
    expect(confirm).not.toHaveBeenCalled();
    expect(handleSelfHeal).toHaveBeenCalledWith('migrate', 'prod', action);
    expect(describeAction(action)).toBe(past);
  });

  it('asks before it lowers a request, with what it is lowered to', () => {
    const handleSelfHeal = vi.fn();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const lower = plan({ kind: 'unschedulable', action: 'lower_requests', needs_approval: true, fix: "Lower what container 'app' of big asks for to 100m CPU." });
    render(<ClusterIssuesTab {...tabProps} handleSelfHeal={handleSelfHeal} cluster={{ cluster_id: 'c1', issues: [issue(lower, { pod_name: 'big-1' })] }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Lower the request (asks first)' }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('to 100m CPU'));
    expect(handleSelfHeal).toHaveBeenCalledWith('big-1', 'prod', 'lower_requests');
    expect(describeAction('lower_requests')).toBe('Lower a CPU or memory request');
  });

  it('says that it is still measuring, with a button that does nothing yet', () => {
    const measuring = plan({ kind: 'unschedulable', automatic: false, action: null, measuring: true, fix: 'ZELQORA is measuring.' });
    render(<ClusterIssuesTab {...tabProps} handleSelfHeal={vi.fn()} cluster={{ cluster_id: 'c1', issues: [issue(measuring, { pod_name: 'big-1' })] }} />);
    expect(screen.getByRole('button', { name: 'Still measuring' })).toBeDisabled();
    expect(screen.getByRole('note', { name: 'Self-heal plan' })).toHaveTextContent('No fix yet: ZELQORA is measuring.');
  });

  it('never guesses a fix without a plan', () => {
    expect(classifyRemediationAction(issue(null)).action).toBeNull();
  });
});

describe('results say what really happened', () => {
  it('labels each final state plainly and polls only while the agent works', () => {
    expect(describeRemediationStatus('COMPLETED').label).toMatch(/Fixed and verified/);
    expect(describeRemediationStatus('UNVERIFIED').label).toMatch(/not confirmed/);
    expect(describeRemediationStatus('SIMULATED').label).toMatch(/Simulated/);
    expect(describeRemediationStatus('REGRESSED')).toMatchObject({ tone: 'bad', final: true });
    expect(describeRemediationStatus('REGRESSED').label).toMatch(/error came back/);
    expect(isRemediationInFlight('DISPATCHED')).toBe(true);
    expect(isRemediationInFlight('PENDING_APPROVAL')).toBe(false);
    expect(isRemediationInFlight('UNVERIFIED')).toBe(false);
  });

  const bannerProps = {
    cluster: { name: 'prod', overall_status: 'Warning', issues: [] },
    healingLoading: false,
    aiScanResult: null,
    setAiScanResult: vi.fn(),
    fetchRemediationStatus: vi.fn(),
    setHealingResult: vi.fn(),
  };

  it('shows an unconfirmed fix as unconfirmed, with the reason', () => {
    render(
      <ClusterDetailBanners
        {...bannerProps}
        healingResult={null}
        remediationHistory={[{
          namespace: 'prod', pod_name: 'api-1', action_type: 'rollback', status: 'UNVERIFIED',
          verification_details: 'The rollback could not run, so the agent deleted the pod instead.',
        }]}
      />,
    );
    expect(screen.getByText(/Ran, but not confirmed/)).toBeInTheDocument();
    expect(screen.getByText(/deleted the pod instead/)).toBeInTheDocument();
    expect(screen.queryByText(/VERIFIED HEALTHY/i)).not.toBeInTheDocument();
  });

  it('gives the command to run on a cluster without the agent', () => {
    render(
      <ClusterDetailBanners
        {...bannerProps}
        remediationHistory={[]}
        healingResult={{
          status: 'MANUAL_REQUIRED',
          message: "This cluster is connected with a kubeconfig, not the in-cluster agent, so ZELQORA can't run fixes on it.",
          suggested_fix: 'kubectl rollout restart deployment/api -n prod',
        }}
      />,
    );
    expect(screen.getByText('Run this fix yourself')).toBeInTheDocument();
    expect(screen.getByText('kubectl rollout restart deployment/api -n prod')).toBeInTheDocument();
  });

  it('the button in the table of clusters says when the fix waits for approval', async () => {
    apiFetch.mockResolvedValueOnce({ ok: true, status: 200, json: () => Promise.resolve({ status: 'PENDING_APPROVAL', action_id: 'a1' }) });
    const toast = vi.fn();
    render(<ClusterQuickFix cluster={{ cluster_id: 'c1', name: 'Prod' }} issue={issue(plan())} triggerToast={toast} />);
    fireEvent.click(screen.getByRole('button', { name: 'Raise the memory limit' }));
    expect(await screen.findByRole('button', { name: 'Waiting for approval' })).toBeInTheDocument();
    expect(toast).toHaveBeenCalledWith('The fix for Prod waits for approval on the Approvals page.', 'warning');
  });

  it('the button in the table of clusters says a fix was sent, never that the cluster is healthy', async () => {
    apiFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ status: 'QUEUED', verification_state: 'QUEUED_FOR_AGENT', action_id: 'a1' }),
    });
    const toast = vi.fn();
    render(
      <ClusterQuickFix cluster={{ cluster_id: 'c1', name: 'Prod', overall_status: 'Critical' }} issue={issue(plan())} triggerToast={toast} />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Raise the memory limit/i }));
    await waitFor(() => expect(screen.getByText('Fix sent')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Fix sent' })).toBeDisabled();
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('sent to the agent'), 'success');
    expect(apiFetch.mock.calls[0][0]).toContain('action=scale_memory');
  });
});
