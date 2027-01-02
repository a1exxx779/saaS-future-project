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
    expect(part.getByText(/Now: ran out of memory \(OOMKilled\), 7 restarts\./)).toHaveTextContent('From the cluster’s report 2 min ago.');
    expect(part.getByText(/New image: web:1 -> web:2/)).toBeVisible();
    // What an engineer reads next is one press away, and the press says what comes.
    expect(part.getByText('Container was killed')).not.toBeVisible();
    fireEvent.click(part.getByText('Show the evidence: error message, last log lines, 1 Kubernetes event and container'));
    expect(part.getByText('Container was killed')).toBeVisible();
    expect(part.getByText('Back-off restarting')).toBeVisible();
    expect(part.getByText('web:2')).toBeInTheDocument();
    expect(part.getByRole('region', { name: 'Last log lines' })).toHaveTextContent('allocating killed');
  });

  it('is the message itself when the last report has nothing about the pod', () => {
    show(resolved());
    expect(step('What happened').getByText('Container was killed')).toBeVisible();
    expect(screen.queryByText(/Show the evidence/)).toBeNull();
  });

  it('stays unfolded when a newer report arrives', () => {
    const { rerender } = show(incident());
    fireEvent.click(screen.getByText(/^Show the evidence/));
    rerender(<IncidentStory incident={incident({ pod_report: { reported_at: ago(0), is_demo: false, out_of_date: false, issue: issue({ restart_count: 8 }) } })} canAct onChanged={onChanged} />);
    expect(screen.getByText(/8 restarts/)).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Last log lines' })).toBeVisible();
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
    expect(screen.getByRole('button', { name: 'Raise the memory limit' })).toHaveAccessibleDescription(
      'The button sends it to prod. If that cluster’s rules ask for an approval, it waits for one first.');
    const command = screen.getByText('kubectl set resources deployment/web -n shop --limits=memory=384Mi');
    expect(command).not.toBeVisible();
    fireEvent.click(screen.getByText('Show the command'));
    expect(command).toBeVisible();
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

  it('for a demo cluster says that it is only simulated', () => {
    const demo = { reported_at: null, is_demo: true, out_of_date: false, issue: issue() };
    const { unmount } = show(incident({ pod_report: demo }));
    expect(screen.getByRole('button', { name: 'Raise the memory limit' })).toHaveAccessibleDescription(/only simulates it/);
    unmount();
    show(incident({ pod_report: demo, fixes: [fix()] }));
    expect(screen.getByRole('button', { name: 'Approve' })).toHaveAccessibleDescription(/^Approve only simulates it/);
    expect(screen.queryByText(/Approve runs it/)).toBeNull();
  });

  it('that waits says before the buttons what they do, what users notice, and whether it can be undone', () => {
    const preview = {
      action: 'scale_memory', change: 'Raises the limit of web.', pods_replaced: 2, replicas: 2, ready_replicas: 1, cluster_wide: true,
      runbook: { id: 'r', name: 'Memory', version: 3, steps: [], step_texts: ['Raise the limit'] }, impact: { level: 'interruption_possible', summary: 'Requests can fail.' }, data_age_seconds: 5,
    };
    const rollback_plan = { reversible: 'no', on_failure: 'Nothing is undone.', watch: 'It is watched.', undo: 'By hand.', undo_commands: ['kubectl rollout undo'], caveats: [] };
    show(incident({ fixes: [fix({ preview, rollback_plan, dry_run: { state: 'FAILED', commands: [], details: 'The quota is used up.' } })] }));
    const part = step('The fix');
    for (const text of ['Raises the limit of web.', 'Raise the limit', 'Affects the whole cluster.', 'Requests can fail.', 'Failed', 'Can\'t be undone', 'The quota is used up.']) {
      expect(part.getAllByText(text)[0]).toBeVisible();
    }
    for (const button of ['Approve', 'Reject']) {
      expect(part.getByRole('button', { name: button })).toHaveAccessibleDescription(/^Nothing has run yet\. Approve runs it in prod\. Reject runs nothing\./);
    }
    expect(part.getAllByText('Raises the limit of web.')).toHaveLength(1); // not said again in the details
    const folded = [part.getByText('kubectl set resources deployment/web'), part.getByText('Out of memory'), part.getByText('2 pods replaced'), part.getByText('kubectl rollout undo')];
    folded.forEach((el) => expect(el).not.toBeVisible());
    fireEvent.click(part.getByText('Show the details: command, dry run, how to undo it'));
    folded.forEach((el) => expect(el).toBeVisible());
  });

  it('that waits has no empty box in its details when nothing is known about the app', () => {
    const preview = { action: 'restart', change: 'Restarts web.', pods_replaced: null, replicas: null, ready_replicas: null, cluster_wide: true, impact: null, data_age_seconds: 5 };
    show(incident({ fixes: [fix({ preview })] }));
    expect(screen.getByText('Affects the whole cluster.')).toBeVisible();
    expect(screen.queryByText('The app now')).toBeNull();
  });

  it('that waits without a preview still says why it was proposed', () => {
    show(incident({ fixes: [fix()] }));
    expect(step('The fix').getByText('Out of memory')).toBeVisible();
    expect(step('The fix').getByText('Show the details: command')).toBeVisible();
  });

  it('that ran keeps its command one press away', () => {
    show(resolved({ fixes: [fix({ status: 'COMPLETED', completed_at: ago(6) })] }));
    expect(screen.getByText('kubectl set resources deployment/web')).not.toBeVisible();
    fireEvent.click(screen.getByText('Show the command'));
    expect(screen.getByText('kubectl set resources deployment/web')).toBeVisible();
  });

  it('that is not safe to automate has no button', () => {
    show(incident({ pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ fix_plan: { ...issue().fix_plan, automatic: false, action: null, fix: 'Create the missing secret.' } }) } }));
    expect(step('The fix').getByText('No safe automatic fix. What to do')).toBeInTheDocument();
    expect(step('The fix').getByText(/^kubectl set resources/)).toBeVisible(); // it is what to do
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
    expect(step('The result').getByText('Still open. The last fix failed.')).toBeInTheDocument();
    expect(step('The result').getByText('The pod still crashed.')).toBeInTheDocument();
  });

  it('that was tried in vain says what to do first, and its button is no longer the main one', () => {
    const report = (already_tried) => ({ reported_at: ago(1), is_demo: false, out_of_date: false, issue: issue({ fix_plan: {
      ...issue().fix_plan, kind: 'job_failed', action: 'rerun_job', needs_approval: true, already_tried,
      fix: already_tried ? 'It was run again and failed too. Remove the cause first: its log shows it.' : 'Run it again.',
    } }) });
    const button = () => step('The fix').getByRole('button', { name: 'Run the job again (needs approval)' });
    const { unmount } = show(incident({ pod_report: report(false) }));
    expect(button()).toHaveClass('btn-primary');
    unmount();
    show(incident({ pod_report: report(true), fixes: [fix({ action_type: 'rerun_job', status: 'FAILED', completed_at: ago(5) })] }));
    expect(step('The fix').getByText('What to do next')).toBeInTheDocument();
    expect(step('The fix').getByText(/^It was run again and failed too\. Remove the cause first/)).toBeVisible();
    expect(step('The fix').queryByText(/What ZELQORA would do/)).toBeNull();
    expect(button()).toBeEnabled(); // the cause may be gone by now
    expect(button()).toHaveClass('btn-secondary');
    expect(button()).not.toHaveClass('btn-primary');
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
  it.each([
    ['COMPLETED', 'Still open. The last fix ran, and ZELQORA checked that it helped.'],
    ['UNVERIFIED', 'Still open. The last fix ran, but it isn’t confirmed that it helped.'],
    ['REGRESSED', 'Still open. The last fix helped at first, but the error came back.'],
    ['REJECTED', 'Still open. The last fix was rejected.'],
    ['EXPIRED', 'Still open. The last fix expired and never ran.'],
    ['DISPATCHED', 'Still open. The agent is running a fix now.'],
    ['PENDING', 'Still open. The fix waits for the agent’s next report.'],
    ['PULL_REQUEST', 'Still open. The fix waits in Git until somebody merges its pull request.'],
    ['NEW_STATUS', 'Still open. The last fix: new_status.'],
  ])('of an open incident whose last fix is %s is a sentence', (status, says) => {
    show(incident({ fixes: [fix({ status })] }));
    expect(step('The result').getByText(says)).toBeInTheDocument();
  });

  it('says that the change came through Git', () => {
    show(incident({ fixes: [fix({ status: 'PULL_REQUEST', pull_request: { url: 'https://github.com/a/b/pull/1', opened: true, arrived_at: ago(1) } })] }));
    expect(step('The result').getByText('Still open. The fix came through Git, and ZELQORA checks whether the error is gone.')).toBeInTheDocument();
  });

  it('of an incident that ended says how', () => {
    const { unmount } = show(resolved({ fixes: [fix({ status: 'COMPLETED', completed_at: ago(6), verification_details: 'All pods are ready.' })] }));
    expect(step('The result').getByText('Resolved after 55 min.')).toBeInTheDocument();
    expect(step('The result').getByText('The last fix ran, and ZELQORA checked that it helped.')).toBeInTheDocument();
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
    fireEvent.click(await screen.findByRole('button', { name: 'Send the fix' }));
    expect(await screen.findByText('Approved. The fix was sent.')).toBeInTheDocument();
    expect(calls().filter((c) => c.startsWith('POST') && !c.includes('chat'))).toEqual([
      `POST /api/v1/clusters/c-1/self-heal?pod_name=${POD}&namespace=shop&action=scale_memory`,
    ]);
    expect(onChanged).toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Send the fix' })).toBeNull();
  });

  it('does not send a fix for another workload to this cluster', async () => {
    serve('```bash\nkubectl rollout restart deployment/db -n shop\n```');
    mount();
    fireEvent.click(screen.getByRole('button', { name: 'Why is it failing?' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Send the fix' }));
    expect(await screen.findByText(/Couldn't tell which cluster runs db/)).toBeInTheDocument();
    expect(calls().some((c) => c.includes('/self-heal'))).toBe(false);
  });

  it('offers a viewer no button, and says when it cannot be reached', async () => {
    serve('```bash\nkubectl rollout restart deployment/web -n shop\n```');
    mount({}, false);
    fireEvent.click(screen.getByRole('button', { name: 'Why is it failing?' }));
    expect(await screen.findByText('An operator or an admin can send it.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Send the fix' })).toBeNull();

    apiFetch.mockResolvedValue(answer({}, 503));
    fireEvent.change(screen.getByRole('textbox', { name: 'Ask about this incident' }), { target: { value: 'And now?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText(/couldn’t be reached \(the server answered 503\)/)).toBeInTheDocument();
  });
});
