// UI item 7: what the copilot's window and an incident's page share: the conversation, its commands, and deciding on a fix.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, renderHook, render, screen, fireEvent, waitFor } from '@testing-library/react';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import AiChatWindow from '../components/AiChatWindow';
import CopilotFixCard from '../components/CopilotFixCard';
import { useCopilotChat, useCopilotProvider } from '../hooks/useCopilotChat';
import { useFixDecisions } from '../hooks/useFixDecisions';
import { parseProposedCommand, splitAnswer } from '../utils/copilotCommand';
import { describeAction } from '../utils/remediationStatus';
import { sendFix } from '../utils/selfHeal';

const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });
const noBody = (status) => ({ ok: status < 400, status, json: () => Promise.reject(new Error('no JSON')) });

beforeEach(() => {
  apiFetch.mockReset();
  apiFetch.mockResolvedValue(answer({}));
});

describe('a command in an answer', () => {
  it.each([
    ['kubectl set resources deployment/web -n shop --limits=memory=1Gi', { namespace: 'shop', target: 'web', action: 'scale_memory' }],
    ['kubectl set resources deployment/web -n shop --limits=cpu=1,memory=1Gi', { namespace: 'shop', target: 'web', action: 'scale_memory' }],
    ['kubectl set resources deployment/web -n shop -c app --requests=cpu=100m,memory=256Mi', { namespace: 'shop', target: 'web', action: null }],
    ['kubectl rollout undo deployment/web', { namespace: 'default', target: 'web', action: 'rollback' }],
    ['kubectl patch pod/job-1 -n ci -p \'{"metadata":{"finalizers":null}}\'', { namespace: 'ci', target: 'job-1', action: 'clear_finalizers' }],
    ['kubectl delete pod web-0 -n shop', { namespace: 'shop', target: 'web-0', action: 'delete' }],
    ['kubectl rollout restart deployment/web -n shop', { namespace: 'shop', target: 'web', action: 'restart' }],
    ['kubectl rollout undo statefulset/db -n shop --to-revision=3', { namespace: 'shop', target: 'db', action: 'rollback' }],
    ['kubectl set resources daemonset/log-agent -n ops -c main --limits=memory=512Mi', { namespace: 'ops', target: 'log-agent', action: 'scale_memory' }],
    ['kubectl rollout restart deployment/coredns -n kube-system', { namespace: 'kube-system', target: 'coredns', action: 'coredns_reload' }],
    ['kubectl logs web-0 -n shop', { namespace: 'shop', target: null, action: null }],
    ['echo rollout restart deployment/web', { namespace: 'default', target: 'web', action: null }],
  ])('%s', (command, expected) => expect(parseProposedCommand(command)).toEqual(expected));

  it('is separated from the text around it', () => {
    expect(splitAnswer('Do this:\n```bash\nkubectl get pods\n```\nThen wait.')).toEqual([
      { kind: 'text', text: 'Do this:' }, { kind: 'code', text: 'kubectl get pods' }, { kind: 'text', text: 'Then wait.' },
    ]);
  });

  it('that ZELQORA cannot run is only copied, and a refused copy is said', async () => {
    const toast = vi.fn();
    const writeText = vi.fn().mockResolvedValueOnce().mockRejectedValueOnce(new Error('denied'));
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    render(<CopilotFixCard code="kubectl get pods" onDecide={vi.fn()} clusters={[]} canSend triggerToast={toast} />);
    expect(screen.queryByRole('button', { name: /Approve/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Copied' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining("didn't allow copying"), 'error'));
    expect(writeText).toHaveBeenCalledWith('kubectl get pods');
    vi.unstubAllGlobals();
  });

  it('that names no workload is not sent, and one can be dismissed', async () => {
    const onDecide = vi.fn();
    render(<CopilotFixCard code="kubectl rollout restart -n shop" onDecide={onDecide} clusters={[]} canSend />);
    fireEvent.click(screen.getByRole('button', { name: 'Send the fix' }));
    await waitFor(() => expect(onDecide).toHaveBeenLastCalledWith({ state: 'refused', message: "Couldn't tell from the command which workload it changes." }));
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(onDecide).toHaveBeenLastCalledWith({ state: 'dismissed' });
  });
});

describe('the conversation', () => {
  it('sends the fleet it knows, ignores an empty question, and says when an answer is empty', async () => {
    apiFetch.mockResolvedValue(answer({ content: ' ' }));
    const clusters = [{ name: 'a', overall_status: 'Healthy', total_pods: 3 }, { name: 'b', overall_status: 'Critical' }];
    const { result } = renderHook(() => useCopilotChat({ greeting: 'Hello', clusters }));
    await act(() => result.current.send('  '));
    expect(apiFetch).not.toHaveBeenCalled();
    await act(() => result.current.send('Anything wrong?'));
    const body = JSON.parse(apiFetch.mock.calls[0][1].body);
    expect(body.fleet_context).toEqual({ total_clusters: 2, total_pods: 3, clusters_summary: 'a (Healthy), b (Critical)' });
    expect(body).not.toHaveProperty('incident_id');
    expect(result.current.messages.at(-1).content).toMatch(/empty answer/);
  });

  it('does not show a decision on a fix as one on a later conversation’s fix', async () => {
    const { result } = renderHook(() => useCopilotChat({ greeting: 'Hello' }));
    const first = result.current.messages[0].id;
    act(() => result.current.clear());
    expect(result.current.messages).toHaveLength(1);
    expect(result.current.messages[0].id).not.toBe(first);
  });

  it('names no provider when it cannot tell which one answers', async () => {
    apiFetch.mockResolvedValue(answer({}, 403));
    const { result } = renderHook(() => useCopilotProvider(true));
    await waitFor(() => expect(apiFetch).toHaveBeenCalled());
    await act(async () => {});
    expect(result.current).toBe('');
  });

  it('keeps a fix that was sent as sent when the window is minimized meanwhile', async () => {
    apiFetch.mockImplementation(async (url) => {
      if (url.includes('/copilot/chat')) return answer({ content: '```bash\nkubectl rollout restart deployment/web -n shop\n```' });
      if (url.includes('failing-pods')) return answer({ total: 0, items: [] });
      return answer({ status: 'QUEUED' });
    });
    const at = (view) => <AiChatWindow clusters={[{ cluster_id: 'c-1', name: 'only' }]} user={{ role: 'admin' }} view={view} onViewChange={vi.fn()} />;
    const { rerender } = render(at('open'));
    fireEvent.click(screen.getByRole('button', { name: 'Are any pods failing?' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Send the fix' }));
    expect(await screen.findByText('Approved. The fix was sent.')).toBeInTheDocument();
    rerender(at('minimized'));
    expect(screen.queryByRole('log')).toBeNull();
    rerender(at('open'));
    expect(screen.getByText('Approved. The fix was sent.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Send the fix' })).toBeNull();
  });
});

describe('sending a fix', () => {
  it('says why when it fails, even without words from the server', async () => {
    apiFetch.mockRejectedValueOnce(new TypeError('network'));
    await expect(sendFix('c-1', 'web', 'shop', 'restart')).rejects.toThrow("Nothing was sent: the server can't be reached.");
    apiFetch.mockResolvedValueOnce(noBody(502));
    await expect(sendFix('c-1', 'web', 'shop', 'restart')).rejects.toThrow('The fix was refused (the server answered 502).');
  });

  it('is named in words', () => {
    expect([describeAction('scale_memory'), describeAction('new_kind')]).toEqual(['Raise the memory limit', 'new kind']);
  });
});

describe('deciding on a waiting fix', () => {
  const setup = () => {
    const onChanged = vi.fn();
    const toast = vi.fn();
    const { result } = renderHook(() => useFixDecisions(onChanged, toast));
    return { onChanged, toast, result };
  };

  it.each([
    ['approve', {}, 'Fix approved. The agent runs it with its next report.', 'success'],
    ['approve', { next_status: 'SIMULATED' }, 'Fix approved. This is a demo cluster, so it was simulated.', 'success'],
    ['reject', {}, 'Fix rejected. Nothing was changed, and ZELQORA won’t propose it again for now.', 'info'],
  ])('%s: %o', async (decision, body, message, type) => {
    apiFetch.mockResolvedValue(answer(body));
    const { result, onChanged, toast } = setup();
    await act(() => result.current.decide('act-1', decision));
    expect(toast).toHaveBeenCalledWith(message, type);
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(result.current.deciding.size).toBe(0);
  });

  it('that somebody else decided loads the list again; another refusal only says why', async () => {
    const { result, onChanged, toast } = setup();
    apiFetch.mockResolvedValueOnce(answer({ detail: 'Decided by someone else.' }, 409));
    await act(() => result.current.decide('act-1', 'approve'));
    expect(onChanged).toHaveBeenCalledTimes(1);
    apiFetch.mockResolvedValueOnce(noBody(500));
    await act(() => result.current.decide('act-1', 'approve'));
    apiFetch.mockRejectedValueOnce(new TypeError('network'));
    await act(() => result.current.decide('act-1', 'reject'));
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(toast.mock.calls).toEqual([['Decided by someone else.', 'error'], ['Couldn’t approve the fix: the server answered 500.', 'error'],
      ['Couldn’t reject the fix: the server can’t be reached.', 'error']]);
  });

  it('can ask for another dry run', async () => {
    const { result, onChanged, toast } = setup();
    await act(() => result.current.requestDryRun('act-1'));
    expect(apiFetch).toHaveBeenCalledWith('/api/v1/remediations/act-1/dry-run', { method: 'POST' });
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(result.current.dryRunning.size).toBe(0);
    apiFetch.mockResolvedValueOnce(answer({ detail: 'The agent is too old.' }, 409));
    await act(() => result.current.requestDryRun('act-1'));
    expect(toast).toHaveBeenLastCalledWith('The agent is too old.', 'error');
  });
});
