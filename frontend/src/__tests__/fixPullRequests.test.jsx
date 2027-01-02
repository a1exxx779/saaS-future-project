// v5 item 11: a fix goes to the connected repository as a pull request, once its exact change was shown.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import IncidentStory from '../components/IncidentStory';
import ApprovalsPage from '../pages/ApprovalsPage';

const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });
const ago = (min) => new Date(Date.now() - min * 60_000).toISOString();
const REPO = 'https://github.com/acme/fleet';
const PULL = { url: `${REPO}/pull/7`, opened: true, arrived_at: null };
const fix = (over = {}) => ({
  action_id: 'act-1', cluster_id: 'c1', cluster_name: 'prod-eu', namespace: 'shop', pod_name: 'web-0', action_type: 'scale_memory', status: 'PENDING_APPROVAL',
  reason: 'OOMKilled 4 times', proposed_command: 'kubectl set resources deployment/web', queued_at: ago(90), approved_at: null, approved_by: null,
  pull_request: null, can_open_pull_request: true, ...over,
});
const inGit = (over = {}) => fix({ status: 'PULL_REQUEST', approved_at: ago(12), approved_by: 'op@acme.test', pull_request: PULL, can_open_pull_request: false, ...over });
const PREVIEW = {
  action_id: 'act-1', repository_id: 'r1', repository: REPO, folder: 'k8s', base: 'main', branch: 'zelqora/web-1a2b', title: 'Raise the memory limit of web to 512Mi', body: '**Why:** it was killed',
  files: [
    { path: 'k8s/web.yaml', created: false, lines: [
      { kind: 'place', text: 'Line 12' }, { kind: 'same', text: '  limits:' }, { kind: 'removed', text: '    memory: 256Mi' }, { kind: 'added', text: '    memory: 512Mi' }] },
    { path: 'k8s/patch.yaml', created: true, lines: [{ kind: 'added', text: 'kind: Deployment' }] },
  ],
  opened_by_hand: false, check_cluster: null, digest: 'd1', elsewhere: [], not_read: [],
};

let fixes;
let preview;
let opened;
const toast = vi.fn();
const sent = () => apiFetch.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url, init]) => [url, init.body && JSON.parse(init.body)]);
const show = (role = 'operator') => render(<MemoryRouter><ApprovalsPage clusters={[]} user={{ role }} triggerToast={toast} /></MemoryRouter>);
const dialog = () => within(screen.getByRole('dialog', { name: 'Send this fix to Git' }));
const openDialog = async (name = 'Send to Git instead') => {
  fireEvent.click(await screen.findByRole('button', { name }));
  return dialog();
};

beforeEach(() => {
  fixes = [fix()];
  preview = answer(PREVIEW);
  opened = () => answer({ status: 'PULL_REQUEST', pull_request: PULL });
  toast.mockReset();
  apiFetch.mockReset();
  apiFetch.mockImplementation(async (url, init) => {
    if (url.endsWith('/remediations/approvals')) return answer({ approvals: fixes });
    if (url.endsWith('/pull-request')) return init?.method === 'POST' ? opened(init) : preview;
    return answer({});
  });
});

describe('sending a fix to Git', () => {
  it('shows the exact change first, in words for a screen reader too, and sends nothing', async () => {
    show();
    const box = await openDialog();
    expect(await box.findByRole('heading', { name: PREVIEW.title })).toBeInTheDocument();
    const change = box.getByRole('region', { name: 'The change in k8s/web.yaml' });
    expect(change).toHaveTextContent('Line 12 limits: −Removed: memory: 256Mi +Added: memory: 512Mi');
    expect(change).toHaveAttribute('tabindex', '0');
    expect(within(box.getByRole('region', { name: 'k8s/patch.yaml' })).getByText('New file')).toBeInTheDocument();
    expect(box.getByText('**Why:** it was killed')).toBeInTheDocument();
    expect(box.queryByText(/may have other clusters/)).toBeNull();
    expect(box.queryByRole('radio')).toBeNull();
    fireEvent.click(box.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(sent()).toEqual([]);
  });

  it('opens what was shown, once, and the fix then waits in Git', async () => {
    let finish;
    opened = () => new Promise((resolve) => { finish = () => resolve(answer({ pull_request: PULL })); });
    show();
    const box = await openDialog();
    const button = await box.findByRole('button', { name: 'Open the pull request' });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(await box.findByRole('button', { name: 'Sending…' })).toBeDisabled();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.getByRole('dialog')).toBeInTheDocument(); // it is on its way: closing would hide the answer
    fixes = [inGit()];
    await act(async () => finish());
    expect(sent()).toEqual([['/api/v1/remediations/act-1/pull-request', { digest: 'd1', repository_id: 'r1' }]]);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(toast).toHaveBeenCalledWith('The pull request is open. Somebody reviews and merges it in Git.', 'success');
    expect(await screen.findByRole('region', { name: /^Waiting in Git/ })).toBeInTheDocument();
  });

  it('gives the page to open it on where only the branch could be pushed', async () => {
    preview = answer({ ...PREVIEW, opened_by_hand: true });
    opened = () => answer({ pull_request: { url: 'https://bitbucket.org/acme/fleet/pull-requests/new?source=x', opened: false } });
    show();
    const box = await openDialog();
    fireEvent.click(await box.findByRole('button', { name: 'Push the branch' }));
    const link = await box.findByRole('link', { name: 'Open it on bitbucket.org' });
    expect(link).toHaveAttribute('href', 'https://bitbucket.org/acme/fleet/pull-requests/new?source=x');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(toast).not.toHaveBeenCalled();
    const loads = apiFetch.mock.calls.length;
    fireEvent.click(box.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(apiFetch.mock.calls.length).toBeGreaterThan(loads)); // the list shows the fix's new state
  });

  it('says why it can’t, before and after', async () => {
    preview = answer({ detail: 'The folder "k8s" doesn’t declare Deployment web.' }, 409);
    show();
    let box = await openDialog();
    expect(await box.findByRole('alert')).toHaveTextContent('doesn’t declare Deployment web');
    expect(box.queryByRole('button', { name: 'Open the pull request' })).toBeNull();
    fireEvent.click(box.getByRole('button', { name: 'Cancel' }));

    preview = answer(PREVIEW);
    opened = () => answer({ detail: 'The repository or the fix changed since this was shown.' }, 409);
    box = await openDialog();
    fireEvent.click(await box.findByRole('button', { name: 'Open the pull request' }));
    expect(await box.findByRole('alert')).toHaveTextContent('changed since this was shown');
    opened = () => { throw new Error('offline'); };
    fireEvent.click(box.getByRole('button', { name: 'Open the pull request' }));
    await waitFor(() => expect(box.getByRole('alert')).toHaveTextContent('can’t be reached'));
  });

  it('asks which cluster the repository is for where there are several', async () => {
    preview = answer({ ...PREVIEW, check_cluster: 'prod-eu' });
    show();
    expect(await (await openDialog()).findByText(/Check that this repository is the one for/)).toHaveTextContent('prod-eu');
  });

  describe('where the app is in several places', () => {
    const [change] = PREVIEW.files;
    const SHOP = {
      ...PREVIEW, repository_id: 'r2', repository: 'https://bitbucket.org/acme/shop', folder: '', base: 'prod', digest: 'd2', opened_by_hand: true, check_cluster: 'prod-eu',
      files: [{ ...change, path: 'web/deploy.yaml' }],
    };

    it('lets somebody choose, shows the change there, and sends the one that is shown', async () => {
      preview = answer({ ...PREVIEW, elsewhere: [SHOP] });
      show();
      const box = await openDialog();
      const places = within(await box.findByRole('group', { name: '2 places in Git have this app. Where should the fix go?' }));
      expect(places.getByRole('radio', { name: 'acme/fleet, folder k8s, branch main' })).toBeChecked();
      expect(box.queryByText(/may have other clusters/)).toBeNull();
      fireEvent.click(places.getByRole('radio', { name: 'acme/shop, top folder, branch prod' }));
      expect(box.getByRole('region', { name: 'web/deploy.yaml' })).toBeInTheDocument();
      expect(box.queryByRole('region', { name: 'k8s/web.yaml' })).toBeNull();
      expect(box.getByText(/Check that this repository is the one for/)).toBeInTheDocument();
      expect(sent()).toEqual([]);
      opened = () => answer({ detail: 'Refused.' }, 409);
      fireEvent.click(box.getByRole('button', { name: 'Push the branch' }));
      expect(await box.findByRole('alert')).toHaveTextContent('Refused.');
      expect(sent()).toEqual([['/api/v1/remediations/act-1/pull-request', { digest: 'd2', repository_id: 'r2' }]]);
      // The refusal was about that place.
      fireEvent.click(places.getByRole('radio', { name: /^acme\/fleet/ }));
      expect(box.queryByRole('alert')).toBeNull();
      expect(box.getByRole('button', { name: 'Open the pull request' })).toBeEnabled();
    });

    it('names those that can’t get the fix, and those that couldn’t be read', async () => {
      preview = answer({
        ...PREVIEW,
        elsewhere: [{ repository_id: 'r2', repository: SHOP.repository, folder: '', base: 'prod', problem: 'Git already sets more.' }],
        not_read: [{ repository: 'gitlab.com/acme/charts, folder x', problem: 'The Git server didn’t answer.' }],
      });
      show();
      const box = await openDialog();
      expect(await box.findByText('acme/shop, top folder has this app too, but can’t get this fix: Git already sets more.')).toBeInTheDocument();
      expect(box.getByText('It isn’t known whether gitlab.com/acme/charts, folder x has this app too: The Git server didn’t answer.')).toBeInTheDocument();
      expect(box.queryByRole('radio')).toBeNull();
      expect(box.getByRole('button', { name: 'Open the pull request' })).toBeEnabled();
    });
  });

  it('is offered only where it is possible, and to those who may approve', async () => {
    fixes = [fix({ can_open_pull_request: false })];
    const { unmount } = show();
    await screen.findByRole('button', { name: 'Approve' });
    expect(screen.queryByRole('button', { name: /Send to Git/ })).toBeNull();
    unmount();
    fixes = [fix(), fix({ action_id: 'act-2', status: 'COMPLETED' })];
    show('viewer');
    await screen.findByText('An operator or an admin can approve or reject it.');
    expect(screen.queryByRole('button', { name: /Send to Git/ })).toBeNull();
  });

  it('is also for a fix that ran, so that it stays', async () => {
    fixes = [fix({ status: 'COMPLETED' }), fix({ action_id: 'act-2', status: 'COMPLETED', can_open_pull_request: false, pull_request: PULL })];
    show();
    const table = within(await screen.findByRole('table'));
    expect(table.getByRole('button', { name: 'Send to Git too' })).toHaveAccessibleDescription('Raise the memory limit In Git too, Argo CD or Flux can’t undo the fix. You see the change before anything is sent.');
    expect(table.getByRole('link', { name: 'See the pull request on github.com' })).toHaveAttribute('href', PULL.url);
  });

  it('says why Git helps where the error came back', async () => {
    fixes = [fix({ status: 'REGRESSED' })];
    show();
    const table = within(await screen.findByRole('table'));
    expect(table.getByText('If Argo CD or Flux undid it, the fix only stays once it is in Git.')).toBeVisible();
    expect(table.getByRole('button', { name: 'Send to Git too' })).toHaveAccessibleDescription(/only stays once it is in Git/);
  });
});

describe('a fix that waits in Git', () => {
  it('has its own section with its link, and isn’t counted as waiting for approval', async () => {
    fixes = [inGit()];
    show();
    const part = within(await screen.findByRole('region', { name: /^Waiting in Git/ }));
    expect(part.getByText('In Git for 12 min')).toBeInTheDocument();
    expect(part.getByText(/Nothing ran in the cluster yet/)).toBeInTheDocument();
    expect(part.getByRole('link', { name: 'See the pull request on github.com' })).toHaveAttribute('href', PULL.url);
    expect(screen.getByRole('region', { name: /^Waiting for approval/ })).toHaveTextContent('Waiting for approval0');
    expect(screen.queryByRole('heading', { name: 'Recent fixes' })).toBeNull();
  });

  it('shows its command only as what “Run it now too” would run', async () => {
    const arrived = { pull_request: { ...PULL, arrived_at: ago(1) } };
    fixes = [inGit(), inGit({ action_id: 'act-2', pod_name: 'api-0', ...arrived })];
    const page = show();
    const [waits, came] = await screen.findAllByRole('article');
    const command = within(waits).getByText(fixes[0].proposed_command);
    expect(command).not.toBeVisible();
    fireEvent.click(within(waits).getByText('What “Run it now too” runs in the cluster'));
    expect(command).toBeVisible();
    expect(within(came).queryByText(fixes[0].proposed_command)).toBeNull();
    expect(within(came).queryByText(/Run it now too/)).toBeNull();
    page.unmount();
    show('viewer'); // who can't run it
    expect((await screen.findAllByRole('article'))[0]).toHaveTextContent('Nothing ran in the cluster yet');
    expect(screen.queryByText(fixes[0].proposed_command)).toBeNull();
  });

  it('can be run in the cluster as well, or given up', async () => {
    fixes = [inGit()];
    show();
    expect(await screen.findByRole('button', { name: 'Run it now too' })).toHaveAccessibleDescription(/“Run it now too” runs the fix in .+ without waiting for Git\./);
    expect(screen.getByRole('button', { name: 'Stop waiting' })).toHaveAccessibleDescription(/“Stop waiting” leaves the pull request open in Git/);
    fireEvent.click(screen.getByRole('button', { name: 'Run it now too' }));
    await waitFor(() => expect(sent().at(-1)).toEqual(['/api/v1/remediations/act-1/approve', undefined]));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Stop waiting' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Stop waiting' }));
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith(expect.stringContaining('The pull request itself stays open in Git.'), 'info'));
    expect(sent().at(-1)[0]).toBe('/api/v1/remediations/act-1/reject');
  });

  it('says when its change arrived, or that somebody still has to open the request', async () => {
    fixes = [inGit({ pull_request: { ...PULL, arrived_at: ago(1) } }), inGit({ action_id: 'act-2', pull_request: { ...PULL, opened: false } })];
    show('viewer');
    expect(await screen.findByText(/^The app changed in the cluster/)).toHaveTextContent('now checks whether the error is gone');
    expect(screen.getByRole('link', { name: 'Open the pull request on github.com' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Run it now too' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Stop waiting' })).toBeNull();
  });

  it('is told in its incident, which plans nothing else meanwhile', () => {
    const issue = { pod_name: 'web-0', namespace: 'shop', status: 'OOMKilled', fix_plan: { kind: 'oom_killed', problem: 'p', action: 'scale_memory', automatic: true, fix: 'f', command: 'c' } };
    render(
      <IncidentStory
        canAct onChanged={() => {}}
        incident={{
          id: 'i', cluster_id: 'c1', cluster_name: 'prod-eu', issue_type: 'OOMKilled', namespace: 'shop', pod_name: 'web-0', severity: 'CRITICAL', message: 'm', status: 'ACTIVE',
          created_at: ago(60), resolved_at: null, timeline: [], changes_before: [], fixes: [inGit()], pod_report: { reported_at: ago(1), is_demo: false, out_of_date: false, issue },
        }}
      />,
    );
    const step = within(screen.getByRole('region', { name: 'The fix' }));
    expect(step.getByText('Waiting in Git')).toHaveClass('badge-decision');
    expect(step.getByText(/^Sent to Git by op@acme.test/)).toBeInTheDocument();
    expect(step.queryByText(/What ZELQORA would do/)).toBeNull();
    expect(step.getByText('kubectl set resources deployment/web')).not.toBeVisible();
    expect(screen.getByText('Still open. The fix waits in Git until somebody merges its pull request.')).toBeInTheDocument();
  });
});
