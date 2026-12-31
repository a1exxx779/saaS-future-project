// Simple item 8: a button that changes something says what it does and what happens next, on the page.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import ts from 'typescript';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

vi.mock('../api/client', async (original) => ({ ...(await original()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import ClusterDetailModal from '../components/ClusterDetailModal';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';
import ConfirmButton from '../components/ConfirmButton';
import CopilotFixCard from '../components/CopilotFixCard';
import IncidentOwner from '../components/IncidentOwner';
import MembersCard from '../components/MembersCard';
import CostsPage from '../pages/CostsPage';

const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body, headers: { get: () => null } });
const RESTART = { kind: 'crash', problem: 'It keeps crashing.', action: 'restart', automatic: true, fix: 'Restarts the pods one at a time.', command: 'kubectl rollout restart deployment/web' };
const issue = (more = {}) => ({ pod_name: 'web-1', namespace: 'shop', status: 'CrashLoopBackOff', restart_count: 4, fix_plan: RESTART, ...more });

beforeEach(() => {
  vi.clearAllMocks();
  apiFetch.mockResolvedValue(json({}));
});

const sources = Object.entries(import.meta.glob('../**/*.tsx', { query: '?raw', import: 'default', eager: true })).filter(([path]) => !path.includes('__tests__'));

/** Every element of these names in the app's source, with the names of its attributes. */
function elements(...names) {
  return sources.flatMap(([path, text]) => {
    const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const found = [];
    const visit = (node) => {
      if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) && names.includes(node.tagName.getText())) {
        const attributes = node.attributes.properties.filter(ts.isJsxAttribute).map((a) => a.name.getText());
        const named = attributes.includes('aria-label') || (ts.isJsxOpeningElement(node) && node.parent.getText().includes('zq-visually-hidden'));
        found.push({ named, where: `${path}:${file.getLineAndCharacterOfPosition(node.getStart()).line + 1}`, attributes });
      }
      ts.forEachChild(node, visit);
    };
    visit(file);
    return found;
  });
}

describe('in the whole app', () => {
  it('no button keeps something only in a tooltip', () => {
    const buttons = elements('button');
    expect(buttons.length).toBeGreaterThan(150);
    // A tooltip may repeat the name of a button that is only an icon; phones and keyboards never show it.
    expect(buttons.filter(({ attributes, named }) => attributes.includes('title') && !named)).toEqual([]);
  });

  it('every button that asks first says what happens', () => {
    const buttons = elements('ConfirmButton');
    expect(buttons.length).toBeGreaterThan(10);
    expect(buttons.filter(({ attributes }) => !attributes.includes('what'))).toEqual([]);
  });

  it('the way out of a question has one name', () => {
    const text = sources.map(([, source]) => source).join('\n');
    expect(text.match(/>(Keep|Leave it|Never mind|No)<\/button>/g)).toBeNull();
  });
});

describe('a button that asks first', () => {
  it('shows what happens, reads it out with both answers, and starts at the way out', () => {
    const done = vi.fn();
    render(<ConfirmButton action="Delete" name="Ops" what="Alerts stop." onConfirm={done} />);
    expect(screen.queryByText('Alerts stop.')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Delete Ops' }));
    expect(screen.getByText('Alerts stop.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveAccessibleDescription('Alerts stop.');
    expect(screen.getByRole('button', { name: 'Confirm delete Ops' })).toHaveAccessibleDescription('Alerts stop.');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Delete Ops' })).toHaveFocus();
    expect(done).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Delete Ops' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete Ops' }));
    expect(done).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Alerts stop.')).toBeNull();
  });
});

describe('a fix in the cluster window', () => {
  const show = (view, props = {}, cluster = {}) => render(
    <ClusterIssuesTab
      cluster={{ cluster_id: 'c1', issues: [issue()], workloads: [], ...cluster }} workloadView={view} setWorkloadView={() => {}} workloadSearch="" setWorkloadSearch={() => {}}
      handleSelfHeal={() => {}} {...props}
    />,
  );

  it.each(['failing', 'all'])('says what it does and where it goes, among the %s pods', (view) => {
    show(view);
    expect(screen.getByText(/Restarts the pods one at a time\./)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Try a restart' })).toHaveAccessibleDescription(
      /Restarts the pods one at a time\. A pod’s own button sends only that fix\. It waits for an approval too, if the rules ask for one\./,
    );
  });

  it('only simulates it in a demo cluster, and says so', () => {
    show('failing', {}, { is_mock: true });
    expect(screen.getByRole('button', { name: 'Try a restart' })).toHaveAccessibleDescription(/only simulates the fix, because this is a demo cluster/);
  });

  it('explains no button where there is none', () => {
    const { unmount } = show('failing', { handleSelfHeal: null });
    expect(screen.queryByText(/A pod’s own button/)).toBeNull();
    unmount();
    show('failing', {}, { issues: [issue({ fix_plan: { ...RESTART, action: null, automatic: false, fix: 'Add the missing secret.' } })] });
    expect(screen.queryByText(/A pod’s own button/)).toBeNull();
    expect(screen.getByRole('button', { name: /Manual|fix/i })).toHaveAccessibleDescription(/Add the missing secret\./);
  });

  it('is explained for the whole cluster too', async () => {
    const cluster = { cluster_id: 'c1', id: 'c1', name: 'prod', overall_status: 'Critical', connection_mode: 'agent-push', last_checked_at: new Date().toISOString(), issues: [], nodes: [], namespaces: [] };
    const open = (role) => render(<MemoryRouter><ClusterDetailModal cluster={cluster} detailLoaded onClose={() => {}} user={{ role }} /></MemoryRouter>);
    const { unmount } = open('operator');
    expect(await screen.findByRole('button', { name: 'Diagnose and fix' })).toHaveAccessibleDescription(/looks at every failing pod again and sends the safe fixes\. If this cluster’s rules ask for an approval/);
    unmount();
    open('viewer');
    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument());
    expect(screen.queryByText(/“Diagnose and fix”/)).toBeNull();
  });
});

describe('other buttons that change something', () => {
  it('the copilot’s fix may still wait for an approval', () => {
    render(<CopilotFixCard code="kubectl rollout restart deployment/web -n shop" onDecide={() => {}} clusters={[]} canSend />);
    expect(screen.getByRole('button', { name: 'Send the fix' })).toHaveAccessibleDescription(
      'Proposed fix: nothing happens until you send it. If the cluster’s rules ask for an approval, it waits for one first.',
    );
  });

  it('claiming an incident is tied to the text that explains it', () => {
    render(<><IncidentOwner incident={{ id: 'i', assigned_to: null, pod_name: 'web-1' }} user={{ email: 'a@b.c', role: 'operator' }} onChanged={() => {}} says="x" /><p id="x">Only who looks into it.</p></>);
    expect(screen.getByRole('button', { name: /^Claim/ })).toHaveAccessibleDescription('Only who looks into it.');
  });

  it('refreshing prices touches no cluster, and only those who may do it read about it', async () => {
    apiFetch.mockResolvedValue(json({ total_monthly_waste_usd: 0, total_leaks_found: 0, pricing_source: 'CLOUD_LIST_RATES', measured_namespaces: 3, leaks: [] }));
    const { unmount } = render(<MemoryRouter><CostsPage clusters={[]} user={{ role: 'operator' }} setSelectedCluster={() => {}} /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Refresh prices' })).toHaveAccessibleDescription(/changes nothing in your clusters/);
    unmount();
    render(<MemoryRouter><CostsPage clusters={[]} user={{ role: 'viewer' }} setSelectedCluster={() => {}} /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Idle costs' })).toBeInTheDocument();
    expect(screen.queryByText(/“Refresh prices”/)).toBeNull();
  });

  it('suspending and removing a member are told apart before either is pressed', async () => {
    const members = { data: { members: [{ id: 'm1', email: 'bob@acme.io', full_name: 'Bob', role: 'viewer', is_active: true, mfa_enabled: true }] }, error: '', reload: vi.fn() };
    render(<MemoryRouter><MembersCard userId="me" members={members} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Bob' }));
    expect(screen.getByText(/Suspend keeps somebody out until you let them back in; Remove deletes their account\./)).toBeInTheDocument();
    const row = within(screen.getByRole('button', { name: 'Confirm remove Bob' }).closest('tr'));
    expect(row.getByText(/Deletes their account at once.*The clusters they connected stay\./)).toBeVisible();
    fireEvent.click(row.getByRole('button', { name: 'Reset two-factor authentication of Bob' }));
    expect(row.getByText(/They sign in with their password and can set it up again\./)).toBeVisible();
  });
});
