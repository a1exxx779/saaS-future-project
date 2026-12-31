// UX item 7, part B: while something loads there are its words and still shapes, and nothing of either stays when it is there or failed.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import process from 'node:process';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import AttentionPanel from '../components/AttentionPanel';
import ClusterDetailModal from '../components/ClusterDetailModal';
import FleetTable, { Count } from '../components/FleetTable';
import Placeholder, { AttentionShape, BoxShape, CardsShape, FormShape, IncidentShape, ListShape, PlanShape, TableShape, TilesShape } from '../components/Placeholder';
import ApprovalsPage from '../pages/ApprovalsPage';
import AuditPage from '../pages/AuditPage';
import GitOpsPage from '../pages/GitOpsPage';
import IncidentsPage from '../pages/IncidentsPage';
import AiPage from '../pages/AiPage';
import PeoplePage from '../pages/PeoplePage';
import PlanPage from '../pages/PlanPage';
import SignInPage from '../pages/SignInPage';
import CostsPage from '../pages/CostsPage';
import ReportsPage from '../pages/ReportsPage';
import RunbooksPage from '../pages/RunbooksPage';

const ADMIN = { id: 'u1', email: 'ana@example.com', role: 'admin', org_id: 'o1' };
const cluster = (name, over = {}) => ({
  cluster_id: `c-${name}`, name, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 3, ready_nodes: 3, total_pods: 10, problematic_pods_count: 0,
  last_checked_at: new Date().toISOString(), is_mock: false, connection_mode: 'agent-push', ...over,
});
const FLEET = [cluster('prod')];
const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body), text: () => Promise.resolve('') });
const settle = () => act(async () => { await new Promise((done) => { setTimeout(done, 0); }); });
const shapes = () => document.querySelectorAll('.zq-ph');
const show = (page) => render(<MemoryRouter>{page}</MemoryRouter>);

beforeEach(() => {
  apiFetch.mockReset();
  apiFetch.mockImplementation(() => new Promise(() => {}));
});

describe('a placeholder', () => {
  it('says once what loads, and its shapes say nothing', () => {
    render(
      <Placeholder text="Loading the nodes…">
        <TableShape className="data-table" columns={[{ key: 'a' }, { key: 'state', title: 'State' }]} />
        <AttentionShape rows={2} /><CardsShape /><TilesShape tiles={2} /><BoxShape /><FormShape fields={2} /><ListShape rows={2} /><PlanShape /><IncidentShape />
      </Placeholder>,
    );
    expect(screen.getByRole('status')).toHaveTextContent(/^Loading the nodes…$/);
    const drawn = document.querySelector('.zq-ph-shapes');
    expect(drawn).toHaveAttribute('aria-hidden', 'true');
    expect(drawn).toHaveTextContent(/^$/); // no figure and no name, which could be taken for real
    expect(drawn.querySelector('.badge, .pulse-dot, [class*="healthy"], [class*="critical"], [class*="warning"], button, a, input, svg')).toBeNull();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('is there at once when it takes the place of another, and waits a moment when it is the first', () => {
    const { rerender, unmount } = render(<Placeholder key="page" text="Loading…" />);
    expect(shapes()[0]).not.toHaveClass('zq-ph--follows');
    rerender(<Placeholder key="list" text="Loading the pods…" />);
    expect(shapes()).toHaveLength(1);
    expect(shapes()[0]).toHaveClass('zq-ph--follows');
    unmount();
    render(<Placeholder text="Loading the nodes…" />);
    expect(shapes()[0]).not.toHaveClass('zq-ph--follows');
  });

  it('stands still: its styles only make it appear', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/styles/placeholder.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    const frames = [...css.matchAll(/@keyframes [\w-]+ \{([\s\S]*?\n)\}/g)].map((m) => m[1]);
    expect(frames).toHaveLength(2);
    for (const frame of frames) expect(frame.match(/[\w-]+(?=:)/g).filter((name) => !['opacity', 'visibility'].includes(name))).toEqual([]);
    expect(css).not.toMatch(/infinite|gradient|transition|--status-|--color-(red|amber|emerald)/);
    for (const [, how] of css.matchAll(/animation: ([^;]+);/g)) expect(how).toMatch(/step-end|none/);
  });
});

describe('a table', () => {
  const columns = [{ key: 'name', title: 'Name', cell: (r) => r.name }, { key: 'state', title: 'State', cell: () => 'Ready' }, { key: 'size', title: 'Size', className: 'zq-cell-3', cell: () => 4 }];
  const table = (list, more) => (
    <FleetTable
      title="Nodes" name="nodes" clusters={FLEET} columns={columns} rowKey={(r) => r.name} sort={{ key: 'name', desc: false }} onSort={vi.fn()} empty="No nodes yet." short
      list={{ items: null, total: 0, page: 0, setPage: vi.fn(), pageSize: 50, error: '', reload: vi.fn(), ...list }} {...more}
    />
  );
  const rows = () => document.querySelectorAll('.zq-ph tbody tr');

  it('has the shape of its rows and columns, with its own layout', () => {
    const { rerender } = render(table());
    expect(rows()).toHaveLength(8);
    expect(document.querySelector('.zq-ph table')).toHaveClass('zq-stack-table', 'zq-table--short');
    const cells = rows()[0].querySelectorAll('td');
    expect([...cells].map((c) => c.getAttribute('data-label'))).toEqual([null, 'State', 'Size']);
    expect(cells[2]).toHaveClass('zq-cell-3');
    rerender(table({}, { expected: 2 }));
    expect(rows()).toHaveLength(2);
    rerender(table({ pageSize: 4 }));
    expect(rows()).toHaveLength(4);
  });

  it('shows no shape once it is there, is empty or failed, nor over rows it already has', () => {
    const { rerender } = render(table({ items: [{ name: 'node-1' }], total: 1 }));
    expect(shapes()).toHaveLength(0);
    expect(screen.getByRole('cell', { name: 'node-1' })).toBeInTheDocument();
    rerender(table({ items: [], total: 0 }));
    expect(shapes()).toHaveLength(0);
    expect(screen.getByText('No nodes yet.')).toBeInTheDocument();
    rerender(table({ error: 'the server answered 503.' }));
    expect(shapes()).toHaveLength(0);
    expect(screen.getByRole('alert')).toHaveTextContent('Couldn’t load the nodes');
    rerender(table({ items: [{ name: 'node-1' }], total: 1, error: 'the server answered 503.' }));
    expect(shapes()).toHaveLength(0);
    expect(screen.getByRole('alert')).toHaveTextContent('may be out of date');
  });

  it('keeps the place of a count until it is known, also of none', () => {
    const { container, rerender } = render(<Count of={undefined} />);
    expect(container.firstChild).toHaveAttribute('aria-hidden', 'true');
    expect(container.textContent).toMatch(/^\s\s$/);
    rerender(<Count of={0} />);
    expect(container.firstChild).not.toHaveAttribute('aria-hidden');
    expect(container).toHaveTextContent('0');
  });
});

describe('the overview', () => {
  const panel = (clusters, count = clusters.length) => (
    <MemoryRouter>
      <AttentionPanel clusters={clusters} clusterCount={count} searchQuery="" userEmail="ana@example.com" onOpenCluster={vi.fn()}>{() => <p>Below</p>}</AttentionPanel>
    </MemoryRouter>
  );
  const rows = () => document.querySelectorAll('.zq-ph .zq-attn-item').length;

  it('has its title from the start, and as many rows as the clusters report failing', () => {
    const { rerender } = render(panel([], null));
    expect(screen.getByRole('heading', { name: 'Checking your clusters' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(/^Loading the clusters…$/);
    expect(rows()).toBe(4);
    rerender(panel([cluster('a', { problematic_pods_count: 2 }), cluster('b', { overall_status: 'Offline', problematic_pods_count: 5 }), cluster('c')]));
    expect(screen.getByRole('status')).toHaveTextContent('Looking for failures');
    expect(rows()).toBe(3); // two pods, and one cluster that is silent
    expect(shapes()[0]).toHaveClass('zq-ph--follows');
    expect(screen.queryByText('Below')).toBeNull();
    expect(document.querySelector('.zq-ph-rows')).toBeNull(); // the panel holds back what is below: the styles mustn't do it again
    rerender(panel([cluster('a', { problematic_pods_count: 40 })]));
    expect(rows()).toBe(8);
    rerender(panel([cluster('a')]));
    expect(rows()).toBe(1);
  });
});

const PAGES = {
  Incidents: { page: <IncidentsPage clusters={FLEET} user={ADMIN} searchQuery="" />, words: /^Loading incidents…$/ },
  Approvals: { page: <ApprovalsPage clusters={FLEET} user={ADMIN} />, words: /^Loading the approvals…$/ },
  Costs: { page: <CostsPage clusters={FLEET} user={ADMIN} setSelectedCluster={vi.fn()} />, words: /^Loading the idle costs…$/ },
  Reports: { page: <ReportsPage clusters={FLEET} setSelectedCluster={vi.fn()} />, words: /^Loading the report…$/ },
  Runbooks: { page: <RunbooksPage clusters={FLEET} user={ADMIN} />, words: /^Loading the runbooks…$/ },
  'the audit log': { page: <AuditPage user={ADMIN} />, words: /^Loading the audit entries…$/ },
  People: { page: <PeoplePage user={ADMIN} />, words: /^Loading the members…$/ },
  'Sign-in': { page: <SignInPage user={ADMIN} />, words: /^Loading the OIDC settings…$/ },
  'AI and data sources': { page: <AiPage user={ADMIN} />, words: /^Loading the AI settings…$/ },
  Plan: { page: <PlanPage user={ADMIN} />, words: /^Loading the plan…$/ },
  'one cluster': { page: <ClusterDetailModal cluster={cluster('prod', { problematic_pods_count: 2 })} detailLoaded={false} detailError="" onReloadDetail={vi.fn()} user={ADMIN} onClose={vi.fn()} />, words: /^Loading this cluster's pods…$/ },
};

describe.each(Object.keys(PAGES))('%s', (name) => {
  const { page, words } = PAGES[name];
  it('shows shapes while it loads, without anything that turns', async () => {
    show(page);
    await settle();
    expect(screen.getAllByRole('status').some((el) => words.test(el.textContent))).toBe(true);
    expect(shapes().length).toBeGreaterThan(0);
    expect(document.querySelector('.spin')).toBeNull();
  });

  if (name === 'one cluster') return; // its answer comes from outside
  it('never still looks as if it loads when that failed', async () => {
    apiFetch.mockImplementation(() => Promise.resolve(answer({ detail: 'Busy' }, 503)));
    show(page);
    await waitFor(() => expect(shapes()).toHaveLength(0));
    expect(screen.getAllByRole('alert').length).toBeGreaterThan(0);
  });
});

describe('what comes with the answer', () => {
  it('has its place before: the button for a new runbook and the one for a repository can’t be pressed yet', async () => {
    const { unmount } = show(PAGES.Runbooks.page);
    await settle();
    expect(screen.getByRole('button', { name: 'New runbook' })).toBeDisabled();
    unmount();
    show(<GitOpsPage clusters={FLEET} user={ADMIN} />);
    await settle();
    expect(screen.getByRole('button', { name: 'Connect a repository' })).toBeDisabled();
  });

  it('is gone when the answer failed, as nothing can be added then', async () => {
    apiFetch.mockImplementation(() => Promise.resolve(answer({ detail: 'Busy' }, 503)));
    show(PAGES.Runbooks.page);
    await screen.findByRole('alert');
    expect(screen.queryByRole('button', { name: 'New runbook' })).toBeNull();
  });

  it('the window of a cluster stands at the top, and its nodes load as rows', async () => {
    const { page } = PAGES['one cluster'];
    show(page);
    const dialog = screen.getByRole('dialog');
    expect(dialog.parentElement).toHaveClass('modal-overlay', 'zq-overlay-top');
    expect(document.querySelectorAll('.zq-ph-card')).toHaveLength(2);
    act(() => within(dialog).getByRole('button', { name: /^Nodes/ }).click());
    await waitFor(() => expect(within(dialog).getByRole('status')).toHaveTextContent("Loading this cluster's nodes…"));
    expect(document.querySelectorAll('.zq-ph tbody tr')).toHaveLength(3);
  });
});
