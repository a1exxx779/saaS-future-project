// UI item 7: an incident as one story (evidence, diagnosis, fix, result), with the copilot next to it.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import IncidentCopilot from '../components/IncidentCopilot';
import IncidentStory from '../components/IncidentStory';

// All from one moment: with a millisecond between two of them, 55 minutes would be shown as 54.
const NOW = Date.now();
const ago = (minutes) => new Date(NOW - minutes * 60_000).toISOString();
const POD = 'web-6d9f7c8b5-q2w4e';
const issue = (over = {}) => ({
  pod_name: POD, namespace: 'shop', status: 'OOMKilled', restart_count: 7, container_name: 'web', image: 'web:2', log_tail: 'allocating\nkilled',
  recent_events: ['Back-off restarting'], root_cause: 'The cache never frees memory', ai_provider: 'Claude (test)',
  fix_plan: {
    kind: 'oom_killed', problem: 'It uses more memory than its limit.', action: 'scale_memory', automatic: true, fix: 'Raise the limit to 384Mi.',
    command: 'kubectl set resources deployment/web -n shop --limits=memory=384Mi', needs_approval: false, may_not_help: false,
  },
  restart_impact: { level: 'interruption_expected', summary: 'The only pod restarts.' }, ...over,
});
const fix = (over = {}) => ({
  action_id: 'act-1', cluster_id: 'c-1', cluster_name: 'prod', action_type: 'scale_memory', pod_name: POD, namespace: 'shop', status: 'PENDING_APPROVAL',
  proposed_command: 'kubectl set resources deployment/web', reason: 'Out of memory', approved_by: null, approved_at: null, rolled_back: false,
  verification_details: null, queued_at: ago(10), completed_at: null, preview: null, dry_run: null, rollback_plan: null, ...over,
});
const incident = (over = {}) => ({
  id: 'inc-1', cluster_id: 'c-1', cluster_name: 'prod', issue_type: 'OOMKilled', namespace: 'shop', pod_name: POD, severity: 'CRITICAL',
  message: 'Container was killed [AI Root Cause: Out of memory]', status: 'ACTIVE', assigned_to: 'unassigned', created_at: ago(60), resolved_at: null,
  timeline: [], changes_before: [], fixes: [], pod_report: { reported_at: ago(2), is_demo: false, out_of_date: false, issue: issue() }, postmortem_markdown: '', ...over,
});
const resolved = (over = {}) => incident({ status: 'RESOLVED', resolved_at: ago(5), pod_report: null, ...over });

const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });
const step = (name) => within(screen.getByRole('region', { name }));
let onChanged;
let toast;
const show = (inc, canAct = true) => render(<IncidentStory incident={inc} canAct={canAct} onChanged={onChanged} triggerToast={toast} />);
const calls = () => apiFetch.mock.calls.map(([url, init]) => `${init?.method || 'GET'} ${url}`);

beforeEach(() => {
  onChanged = vi.fn();
  toast = vi.fn();
  apiFetch.mockReset();
  apiFetch.mockResolvedValue(answer({}));
});

describe('the evidence', () => {
  it('is the error, the pod as last reported and how old that is, its log, and what changed before', () => {
    show(incident({ changes_before: [{ id: 'e1', event_type: 'CHANGE_TRACKED', details: 'image_update: web:1 -> web:2', ts: ago(65) }] }));
    const part = step('What happened');
    expect(part.getByText('Container was killed')).toBeInTheDocument();
    expect(part.getByText(/Now: OOMKilled, 7 restarts\./)).toHaveTextContent('From the cluster’s report 2 min ago.');
    expect(part.getByText('web:2')).toBeInTheDocument();
    expect(part.getByRole('region', { name: 'Last log lines' })).toHaveTextContent('allocating killed');
    expect(part.getByText(/New image: web:1 -> web:2/)).toBeInTheDocument();
  });

  it('says when the pod is no longer listed, and never that it is fine', () => {
    show(incident({ pod_report: { reported_at: ago(3), is_demo: false, out_of_date: false, issue: null } }));
    expect(step('What happened').getByText(/last report, 3 min ago, lists no failing pod with this name/)).toBeInTheDocument();
    expect(step('The result').getByText('Still open. No fix has run.')).toBeInTheDocument();
    expect(step('The fix').getByText(/no fix to propose/)).toBeInTheDocument();
  });

  it('says that nothing arrives from the cluster, instead of that the pod recovered or fails now', () => {
    const { unmount } = show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: true, issue: null } }));
    expect(step('What happened').getByText(/can’t tell whether the pod still fails/)).toBeInTheDocument();
    expect(step('What happened').queryByText(/recovered/)).toBeNull();
    unmount();
    show(incident({ pod_report: { reported_at: ago(600), is_demo: false, out_of_date: true, issue: issue() } }));
    expect(step('What happened').getByText(/^Last seen:/)).toBeInTheDocument();
    expect(step('What happened').getByText(/can’t tell whether the pod still fails/)).toBeInTheDocument();
    expect(step('What happened').queryByText(/^Now:/)).toBeNull();
  });

  it('calls demo data demo data', () => {
    show(incident({ pod_report: { reported_at: null, is_demo: true, out_of_date: false, issue: issue() } }));
    expect(step('What happened').getByText('Demo data.')).toBeInTheDocument();
  });
});

describe('the diagnosis', () => {
  it('names who made it, and what the rules say when that differs', () => {
    show(incident());
    const part = step('Why');
    expect(part.getByText('The cache never frees memory')).toBeInTheDocument();
    expect(part.getByText(/own rules say: It uses more memory than its limit/)).toBeInTheDocument();
    expect(part.getByText(/Diagnosed by Claude \(test\)/)).toBeInTheDocument();
  });

  it('without an AI model comes from the built-in rules', () => {
    show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ ai_provider: 'Built-in diagnosis' }) } }));
    expect(step('Why').getByText(/From ZELQORA’s built-in rules/)).toBeInTheDocument();
  });

  it('is the recorded one after the incident ended, or none', () => {
    const { unmount } = show(resolved());
    expect(step('Why').getByText('Out of memory')).toBeInTheDocument();
    unmount();
    show(resolved({ message: 'Container was killed' }));
    expect(step('Why').getByText('No diagnosis was recorded.')).toBeInTheDocument();
  });
});

describe('the fix', () => {
  it('that is planned can be sent, to this pod in this cluster', async () => {
    apiFetch.mockResolvedValue(answer({ status: 'PENDING_APPROVAL' }));
    show(incident());
    expect(step('The fix').getByText('Raise the limit to 384Mi.')).toBeInTheDocument();
    expect(step('The fix').getByRole('note')).toHaveTextContent('The only pod restarts.');
    fireEvent.click(screen.getByRole('button', { name: 'Raise the memory limit' }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(calls()).toEqual([`POST /api/v1/clusters/c-1/self-heal?pod_name=${POD}&namespace=shop&action=scale_memory`]);
    expect(toast).toHaveBeenCalledWith('Sent for approval. It waits on the Approvals page.', 'success');
  });

  it.each([
    [answer({ status: 'BLOCKED_BY_POLICY', policy_reason: 'Fixes are off for this cluster.' }), 'Fixes are off for this cluster.'],
    [answer({ status: 'MANUAL_REQUIRED', message: 'Run the command yourself.' }), 'Run the command yourself.'],
    [answer({ detail: 'Not allowed' }, 403), 'Not allowed'],
  ])('that is refused says why', async (response, text) => {
    apiFetch.mockResolvedValue(response);
    show(incident());
    fireEvent.click(screen.getByRole('button', { name: 'Raise the memory limit' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(text);
    expect(onChanged).not.toHaveBeenCalled();
  });

  it('asks first when the plan says a person should confirm it', () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ fix_plan: { ...issue().fix_plan, needs_approval: true } }) } }));
    fireEvent.click(screen.getByRole('button', { name: 'Raise the memory limit (asks first)' }));
    expect(confirm).toHaveBeenCalled();
    expect(apiFetch).not.toHaveBeenCalled();
    confirm.mockRestore();
  });

  it('that is not safe to automate has no button', () => {
    show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ fix_plan: { ...issue().fix_plan, automatic: false, action: null, fix: 'Create the missing secret.' } }) } }));
    expect(step('The fix').getByText('No safe automatic fix. What to do')).toBeInTheDocument();
    expect(step('The fix').queryByRole('button')).toBeNull();
  });

  it('that is still being measured is not called impossible', () => {
    show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ fix_plan: { ...issue().fix_plan, automatic: false, action: null, measuring: true } }) } }));
    expect(step('The fix').getByText('No fix yet. ZELQORA is still measuring')).toBeInTheDocument();
    expect(step('The fix').queryByText(/No safe automatic fix/)).toBeNull();
    expect(step('The fix').queryByRole('button')).toBeNull();
  });

  it('a container the agent did not name is left out', () => {
    show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ container_name: null }) } }));
    expect(screen.queryByText('Container')).toBeNull();
  });

  it.each([['Approve', 'approve'], ['Reject', 'reject']])('that waits is decided here with "%s", once', async (button, path) => {
    show(incident({ fixes: [fix({ preview: { action: 'scale_memory', change: 'Raises the limit of web.', pods_replaced: 1 } })] }));
    expect(step('The fix').getByText('Raises the limit of web.')).toBeInTheDocument();
    expect(screen.queryByText('Raise the limit to 384Mi.')).toBeNull(); // not a second one next to it
    expect(step('The result').getByText(/runs only once somebody approves it/)).toBeInTheDocument();
    const control = screen.getByRole('button', { name: button });
    fireEvent.click(control);
    fireEvent.click(control);
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
    expect(calls()).toEqual([`POST /api/v1/remediations/act-1/${path}`]);
  });

  it('is only read by a viewer', () => {
    const { unmount } = show(incident({ fixes: [fix({ dry_run: { state: 'PASSED', commands: [] } })] }), false);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByText('An operator or an admin can approve or reject it.')).toBeInTheDocument();
    unmount();
    show(incident(), false);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('that failed is followed by the next plan, with the earlier ones kept', () => {
    show(incident({ fixes: [
      fix({ status: 'FAILED', completed_at: ago(5), approved_by: 'bo@example.com', approved_at: ago(9), verification_details: 'The pod still crashed.' }),
      fix({ action_id: 'act-0', action_type: 'restart', status: 'EXPIRED', completed_at: ago(30), verification_details: 'Nobody approved it.' }),
    ] }));
    const part = step('The fix');
    expect(part.getByText('What ZELQORA would do next')).toBeInTheDocument();
    expect(part.getByText(/Approved by bo@example.com/)).toBeInTheDocument();
    expect(part.getByText('Earlier fixes (1)')).toBeInTheDocument();
    expect(step('The result').getByText('Still open. The last fix: fix failed.')).toBeInTheDocument();
    expect(step('The result').getByText('The pod still crashed.')).toBeInTheDocument();
  });

  it.each([
    ['scale_memory', 'ZELQORA won’t propose it again for this version of the app while this incident is open.', 'You can still send it'],
    ['restart', 'ZELQORA won’t propose it again for this version of the app while this incident is open.', 'What ZELQORA would do next'],
    ['rerun_job', 'ZELQORA won’t propose it again while this incident is open.', 'What ZELQORA would do next'],
  ])('that somebody rejected (%s) says that it stays away, and can still be sent', (action_type, note, title) => {
    show(incident({ fixes: [fix({ action_type, status: 'REJECTED', completed_at: ago(5), approved_by: 'bo@example.com', approved_at: ago(5) })] }));
    const part = step('The fix');
    expect(part.getByText(/^Rejected by bo@example.com/)).toHaveTextContent(note);
    expect(part.getByText(title)).toBeInTheDocument();
    expect(part.getByRole('button', { name: 'Raise the memory limit' })).toBeEnabled();
  });

  it('that somebody rejected makes no promise once the incident is over, and offers a viewer nothing to send', () => {
    const rejected = fix({ status: 'REJECTED', completed_at: ago(5), approved_by: 'bo@example.com', approved_at: ago(5) });
    const { unmount } = show(resolved({ fixes: [rejected] }));
    expect(step('The fix').getByText(/^Rejected by bo@example.com/)).not.toHaveTextContent('propose it again');
    unmount();
    show(incident({ fixes: [rejected] }), false);
    expect(step('The fix').queryByText('You can still send it')).toBeNull();
    expect(step('The fix').queryByRole('button')).toBeNull();
  });

  it('is not proposed again from a report older than the fix, or while one runs', () => {
    const { unmount } = show(incident({ fixes: [fix({ status: 'COMPLETED', completed_at: ago(1) })] }));
    expect(screen.queryByText(/What ZELQORA would do/)).toBeNull();
    unmount();
    show(incident({ fixes: [fix({ status: 'DISPATCHED' })] }));
    expect(screen.queryByText(/What ZELQORA would do/)).toBeNull();
  });
});

describe('the result', () => {
  it('of an incident that ended says how', () => {
    const { unmount } = show(resolved({ fixes: [fix({ status: 'COMPLETED', completed_at: ago(6), verification_details: 'All pods are ready.' })] }));
    expect(step('The result').getByText('Resolved after 55 min.')).toBeInTheDocument();
    expect(step('The result').getByText('The last fix: fixed and verified.')).toBeInTheDocument();
    expect(step('The result').getByText('All pods are ready.')).toBeInTheDocument();
    unmount();
    show(resolved());
    expect(step('The result').getByText('It ended without a fix from ZELQORA.')).toBeInTheDocument();
  });
});

describe('the copilot in an incident', () => {
  const mount = (over, canAct = true) => render(
    <IncidentCopilot incident={incident(over)} clusters={[{ cluster_id: 'c-1', name: 'prod' }, { cluster_id: 'c-2', name: 'other' }]} canAct={canAct} onChanged={onChanged} triggerToast={toast} />,
  );
  const serve = (content) => apiFetch.mockImplementation(async (url) => {
    if (url.includes('/copilot/chat')) return answer({ content, provider: 'Built-in answers' });
    if (url.includes('/self-heal')) return answer({ status: 'QUEUED' });
    if (url.includes('ai-config')) return answer({ enabled: false });
    return answer({ total: 0, items: [] });
  });

  it('asks about this incident, and shows who answers', async () => {
    serve('**Out of memory.** See **`web`**.');
    mount();
    expect(await screen.findByText('Built-in answers')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Why is it failing?' }));
    expect(await screen.findByText('Out of memory.')).toBeInTheDocument();
    expect(screen.getByText('web').tagName).toBe('CODE');
    const [, init] = apiFetch.mock.calls.find(([url]) => url.includes('/copilot/chat'));
    const body = JSON.parse(init.body);
    expect(body.incident_id).toBe('inc-1');
    expect(body.messages.at(-1)).toEqual({ role: 'user', content: 'Why is it failing?' });
    expect(screen.queryByRole('button', { name: 'Why is it failing?' })).toBeNull();
  });

  it('sends an approved fix to the incident’s own cluster and pod', async () => {
    serve('Do this:\n```bash\nkubectl set resources deployment/web -n shop --limits=memory=384Mi\n```');
    mount();
    fireEvent.click(screen.getByRole('button', { name: 'Why is it failing?' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Approve and send the fix' }));
    expect(await screen.findByText('Approved. The fix was sent.')).toBeInTheDocument();
    expect(calls().filter((c) => c.startsWith('POST') && !c.includes('chat'))).toEqual([
      `POST /api/v1/clusters/c-1/self-heal?pod_name=${POD}&namespace=shop&action=scale_memory`,
    ]);
    expect(onChanged).toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Approve and send the fix' })).toBeNull();
  });

  it('does not send a fix for another workload to this cluster', async () => {
    serve('```bash\nkubectl rollout restart deployment/db -n shop\n```');
    mount();
    fireEvent.click(screen.getByRole('button', { name: 'Why is it failing?' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Approve and send the fix' }));
    expect(await screen.findByText(/Couldn't tell which cluster runs db/)).toBeInTheDocument();
    expect(calls().some((c) => c.includes('/self-heal'))).toBe(false);
  });

  it('offers a viewer no button, and says when it cannot be reached', async () => {
    serve('```bash\nkubectl rollout restart deployment/web -n shop\n```');
    mount({}, false);
    fireEvent.click(screen.getByRole('button', { name: 'Why is it failing?' }));
    expect(await screen.findByText('An operator or an admin can send it.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve and send the fix' })).toBeNull();

    apiFetch.mockResolvedValue(answer({}, 503));
    fireEvent.change(screen.getByRole('textbox', { name: 'Ask about this incident' }), { target: { value: 'And now?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText(/couldn’t be reached \(the server answered 503\)/)).toBeInTheDocument();
  });
});
