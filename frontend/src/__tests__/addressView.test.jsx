// UX item 4: a link, a reload and Back keep how a page is shown. Through the whole app, as the router, the header's
// search, the lists and the open cluster all write the one address.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import process from 'node:process';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import App from '../App';
import { AUDIT_PAGE } from '../utils/auditLog';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const USER = { id: 'u1', email: 'ana@example.com', full_name: 'Ana', role: 'admin', org_id: 'org-1' };
const NOW = new Date().toISOString();
const cluster = (id, name, over = {}) => ({
  cluster_id: id, name, provider: 'EKS', overall_status: 'Healthy', connection_mode: 'agent', last_checked_at: NOW, ready_nodes: 3, total_nodes: 3,
  total_pods: 40, problematic_pods_count: 0, issues: [], ...over,
});
const CLUSTERS = [cluster('c-prod', 'prod-eu'), cluster('c-stage', 'staging-us', { overall_status: 'Critical', problematic_pods_count: 2 })];
const INCIDENT = {
  id: 'inc-1', cluster_id: 'c-prod', cluster_name: 'prod-eu', issue_type: 'CrashLoopBackOff', namespace: 'shop', pod_name: 'cart-0', severity: 'CRITICAL',
  message: 'Back-off', status: 'ACTIVE', assigned_to: 'unassigned', created_at: NOW, resolved_at: null,
};
const node = (n) => ({ cluster_id: 'c-prod', cluster_name: 'prod-eu', name: `node-${n}`, status: 'Ready', state: 'ready' });

let asked;
let nodes;
let clusters;
let go;
/** The questions asked of one address, as an object each. */
const questions = (path) => asked.filter((url) => url.split('?')[0] === `/api/v1/${path}`).map((url) => Object.fromEntries(new URLSearchParams(url.split('?')[1])));
const last = (path) => questions(path).at(-1);

function answer(url) {
  const [path, query = ''] = url.replace('/api/v1/', '').split('?');
  const params = new URLSearchParams(query);
  if (path === 'clusters') return clusters();
  if (path === 'auth/me') return json(USER);
  if (path === 'auth/stream-token') return json({ stream_token: 'st' });
  if (path === 'fleet/nodes') {
    const offset = Number(params.get('offset') || 0);
    return json({ items: nodes.slice(offset, offset + 50), total: nodes.length, counts: { ready: nodes.length, not_ready: 0, offline: 0 } });
  }
  if (path.startsWith('fleet/')) return json({ items: [], total: 0, counts: {} });
  if (path === 'incidents') return json(Number(params.get('offset')) ? [] : [INCIDENT]);
  if (path === 'incidents/summary') return json({ open: 1, resolved: 0, namespaces: ['shop'], clusters: [{ id: 'c-prod', name: 'prod-eu' }], owners: [] });
  if (path === 'incidents/inc-1') return json({ ...INCIDENT, timeline: [], changes_before: [], fixes: [], pod_report: null, postmortem_markdown: '' });
  if (path === 'audit-logs') return json({ logs: [], total: 0, actions: ['AUTH_LOGIN', 'CLUSTER_DELETE'] });
  if (/^clusters\/[^/]+$/.test(path)) return json({ ...CLUSTERS.find((c) => path.endsWith(c.cluster_id)), pods: [], nodes: [], namespaces: [] });
  return json([]);
}

function Address() {
  const { pathname, search } = useLocation();
  go = useNavigate();
  return <output data-testid="address">{pathname + search}</output>;
}
const address = () => screen.getByTestId('address').textContent;
const open = (...entries) => render(<MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}><App /><Address /></MemoryRouter>);
const back = () => act(async () => { go(-1); });
const at = (path) => waitFor(() => expect(address()).toBe(path));
const button = (name) => screen.findByRole('button', { name });
const dialog = () => screen.findByRole('dialog', {}, { timeout: 5000 });
const closed = () => waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

beforeEach(() => {
  localStorage.clear();
  for (const [key, value] of Object.entries({ hide_splash: 'true', tour_seen: 'true', token: 'session', user: JSON.stringify(USER) })) localStorage.setItem(`zelqora_${key}`, value);
  asked = [];
  nodes = Array.from({ length: 120 }, (_, i) => node(i));
  clusters = () => json(CLUSTERS);
  vi.stubGlobal('EventSource', class { close() {} });
  vi.stubGlobal('matchMedia', (media) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal('fetch', vi.fn(async (url) => { asked.push(String(url)); return answer(String(url)); }));
});
afterEach(() => vi.unstubAllGlobals());

describe('a list and its address', () => {
  it('shows what a link says, and asks the server for nothing else', async () => {
    open('/nodes?q=node&state=ready&sort=-memory&page=3');
    expect(await screen.findByText('node-100')).toBeInTheDocument();
    expect(questions('fleet/nodes')).toEqual([{ q: 'node', state: 'ready', sort: 'memory', order: 'desc', limit: '50', offset: '100' }]);
    expect(await button(/^Ready/)).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('textbox', { name: /^Search/ })).toHaveValue('node');
    expect(screen.getByRole('columnheader', { name: 'Memory' })).toHaveAttribute('aria-sort', 'descending');
    expect(screen.getByText(/101 to 120 of 120/)).toBeInTheDocument();
  });

  it('writes what is chosen, starts again at the first page, and says nothing about what is usual', async () => {
    open('/nodes?page=2');
    await screen.findByText('node-50');
    fireEvent.click(await button('Show all details'));
    fireEvent.click(await button(/^Ready/));
    fireEvent.click(await button('Show fewer details')); // what was chosen stays
    await at('/nodes?state=ready');
    expect(last('fleet/nodes')).toMatchObject({ state: 'ready' });
    expect(last('fleet/nodes').offset).toBeUndefined();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Sort by' }), { target: { value: 'memory' } });
    await at('/nodes?state=ready&sort=-memory');
    fireEvent.click(await button(/next|older/i));
    await at('/nodes?state=ready&sort=-memory&page=2');
    fireEvent.click(await button(/^All/));
    fireEvent.click(await button('State'));
    await at('/nodes');
  });

  it('leaves a list with one step back, however often it was filtered', async () => {
    open('/runbooks', '/nodes');
    fireEvent.click(await button('Show all details'));
    fireEvent.click(await button(/^Ready/));
    fireEvent.click(await button('Memory'));
    await at('/nodes?columns=all&state=ready&sort=-memory');
    await back();
    await at('/runbooks');
  });

  it('keeps the cluster whose rules are shown, and shows the first one for a name nobody has', async () => {
    open('/rules');
    const shown = () => screen.findByRole('combobox', { name: 'Cluster' });
    fireEvent.change(await shown(), { target: { value: CLUSTERS[1].cluster_id } });
    await at(`/rules?of=${CLUSTERS[1].cluster_id}`);
    expect(await shown()).toHaveValue(CLUSTERS[1].cluster_id);
    await waitFor(() => expect(questions(`clusters/${CLUSTERS[1].cluster_id}/policy`)).toHaveLength(1));
    act(() => go('/rules?of=nobody'));
    await waitFor(() => expect(questions(`clusters/${CLUSTERS[0].cluster_id}/policy`)).toHaveLength(2));
    expect(await shown()).toHaveValue(CLUSTERS[0].cluster_id);
    expect(questions('clusters/nobody/policy')).toHaveLength(0);
    act(() => go(`/rules?of=${CLUSTERS[1].cluster_id}`));
    fireEvent.click(await screen.findByRole('link', { name: 'Costs' }));
    await at('/costs'); // it says nothing about another page
  });

  it('keeps all details in the address, on the same page, and nothing else as their name', async () => {
    open('/nodes?page=2');
    await screen.findByText('node-50');
    fireEvent.click(await button('Show all details'));
    await at('/nodes?page=2&columns=all');
    expect(screen.getByRole('columnheader', { name: 'Memory' })).toBeInTheDocument();
    fireEvent.click(await button('Show fewer details'));
    await at('/nodes?page=2');
    fireEvent.click(await button('Show all details'));
    fireEvent.click(await screen.findByRole('link', { name: 'Pods' })); // another page starts with its own few
    await at('/pods');
    act(() => go('/nodes?columns=secret'));
    expect(await button('Show all details')).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Memory' })).toBeNull();
  });

  it.each(['state=broken&sort=password&page=-2', 'state=%3Cb%3E&sort=--node&page=1e9', 'page=0&sort='])('ignores what no list has (%s)', async (said) => {
    open(`/nodes?${said}`);
    await screen.findByText('node-0');
    expect(questions('fleet/nodes')).toEqual([{ sort: 'state', order: 'asc', limit: '50' }]);
  });

  it('shows the last page when a link names one after it, without asking for each between', async () => {
    open('/nodes?page=900');
    expect(await screen.findByText('node-119')).toBeInTheDocument();
    await at('/nodes?page=3');
    expect(questions('fleet/nodes')).toHaveLength(2);
  });

  it('writes the search once the typing pauses, and takes it along to another list', async () => {
    open('/nodes?page=2');
    const field = await screen.findByRole('textbox', { name: /^Search/ });
    fireEvent.change(field, { target: { value: 'pro' } });
    await act(() => new Promise((resolve) => { setTimeout(resolve, 100); })); // still typing
    expect(address()).toBe('/nodes?page=2');
    fireEvent.change(field, { target: { value: 'prod eu' } });
    expect(field).toHaveValue('prod eu');
    expect(address()).toBe('/nodes?page=2');
    await at('/nodes?q=prod+eu');
    await waitFor(() => expect(last('fleet/nodes')).toMatchObject({ q: 'prod eu' }));
    expect(questions('fleet/nodes').some((question) => question.q === 'pro')).toBe(false);

    fireEvent.change(field, { target: { value: 'prod-eu' } }); // left before the pause
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Clusters: pages' })).getByRole('link', { name: 'Clusters' }));
    await at('/clusters?q=prod-eu');
    expect(await button('Open prod-eu')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open staging-us' })).toBeNull();
    fireEvent.click(await button(/Clear the search/));
    await at('/clusters');
    await back();
    await at('/nodes?q=prod-eu');
    expect(screen.getByRole('textbox', { name: /^Search/ })).toHaveValue('prod-eu');
  });

  it('keeps a page’s filters off the next page, and the overview out of a page number', async () => {
    open('/clusters?state=critical&sort=-pods&q=staging');
    expect(await button('Open staging-us')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'Settings' }));
    await at('/settings');
    await back();
    await at('/clusters?state=critical&sort=-pods&q=staging');
    fireEvent.click(screen.getByRole('link', { name: 'Overview' }));
    await at('/?q=staging');
    act(() => go('/?page=4'));
    await waitFor(() => expect(last('fleet/failing-pods').q).toBeUndefined());
    expect(questions('fleet/failing-pods').every((question) => question.offset === undefined)).toBe(true);
  });

  it('keeps the two tables of Resources apart', async () => {
    open('/resources?in=c-stage&sort=cluster&changes_sort=workload');
    expect(await screen.findByRole('combobox', { name: 'Cluster' })).toHaveValue('c-stage');
    const table = await screen.findByRole('table', { name: 'Nodes and pods per cluster' });
    fireEvent.click(within(table).getByRole('button', { name: 'Pods' }));
    await at('/resources?in=c-stage&changes_sort=workload');
    fireEvent.change(screen.getByRole('combobox', { name: 'Cluster' }), { target: { value: 'c-prod' } });
    await at('/resources?in=c-prod&changes_sort=workload');
  });

  it('shows the filter of the audit log that a link names, also one that nothing was recorded for', async () => {
    open('/audit?action=ORG_DELETE&page=2');
    const filter = await screen.findByRole('combobox', { name: 'Filter by action' });
    expect(filter).toHaveValue('ORG_DELETE');
    expect(last('audit-logs')).toEqual({ limit: String(AUDIT_PAGE), offset: String(AUDIT_PAGE), action: 'ORG_DELETE' });
    expect(await screen.findByText('Nothing like this is recorded.')).toBeInTheDocument();
    fireEvent.change(filter, { target: { value: 'CLUSTER_DELETE' } });
    await at('/audit?action=CLUSTER_DELETE');
    fireEvent.change(filter, { target: { value: '' } });
    await at('/audit');
    expect(await screen.findByText('Nothing is recorded yet.')).toBeInTheDocument();
  });

  it('opens the answer a link names in the FAQ', async () => {
    open('/faq?question=what-changed');
    expect(await screen.findByRole('button', { expanded: true })).toBe(document.querySelector('#faq-card-what-changed button'));
    fireEvent.click(screen.getByRole('button', { expanded: true }));
    await at('/faq?question=none');
    fireEvent.change(screen.getByRole('combobox', { name: 'Search the FAQ' }), { target: { value: 'saml' } });
    await at('/faq?question=none&find=saml');
  });
});

describe('a list under an open cluster', () => {
  it.each([['/nodes', 'fleet/nodes'], ['/incidents', 'incidents']])('%s doesn’t load again when the cluster opens or shows another tab', async (path, list) => {
    // The History tab asks for the incidents of its own cluster.
    const asksOfList = () => questions(list).filter((question) => !question.cluster_id);
    open(path);
    await waitFor(() => expect(asksOfList()).toHaveLength(1));
    act(() => go(`${path}?cluster=c-prod`));
    const shown = await dialog();
    fireEvent.click(within(shown).getByRole('button', { name: 'History' }));
    await at(`${path}?cluster=c-prod&show=events`);
    fireEvent.click(within(shown).getByRole('button', { name: /^Close/ }));
    await closed();
    await at(path);
    expect(asksOfList()).toHaveLength(1);
  });
});

describe('Incidents and the address', () => {
  const FILTERED = '/incidents?status=all&cluster_id=c-prod&namespace=shop&severity=CRITICAL';

  it('filters as the link says, and keeps that while an incident is open', async () => {
    open(FILTERED);
    const link = await screen.findByRole('link', { name: 'Keeps crashing' });
    expect(last('incidents')).toEqual({ cluster_id: 'c-prod', namespace: 'shop', severity: 'CRITICAL', limit: '50', offset: '0', fixes: 'true' });
    expect(screen.getByRole('combobox', { name: 'Cluster' })).toHaveValue('c-prod');
    fireEvent.click(link);
    await at(`${FILTERED}&incident=inc-1`);
    expect(await screen.findByRole('link', { name: /All incidents/ })).toHaveAttribute('href', FILTERED);
    await back();
    await at(FILTERED);
    expect(screen.getByRole('combobox', { name: 'Severity' })).toHaveValue('CRITICAL');
  });

  it('leads from an open incident to its list by the menu too', async () => {
    open(`${FILTERED}&incident=inc-1`);
    await screen.findByRole('link', { name: /All incidents/ });
    fireEvent.click(screen.getByRole('link', { name: /^Incidents/ })); // with the number of open ones, once it is known
    await at(FILTERED);
  });

  it('shows a filter that has no incidents, instead of filtering by it unseen', async () => {
    open('/incidents?namespace=billing&cluster_id=c-stage&owner=bo%40example.com&severity=LOW');
    await screen.findByRole('link', { name: 'Keeps crashing' });
    expect(within(screen.getByRole('combobox', { name: 'Namespace' })).getByRole('option', { selected: true })).toHaveTextContent('billing');
    expect(within(screen.getByRole('combobox', { name: 'Cluster' })).getByRole('option', { selected: true })).toHaveTextContent('staging-us');
    expect(within(screen.getByRole('combobox', { name: 'Owner' })).getByRole('option', { selected: true })).toHaveTextContent('bo@example.com');
    expect(last('incidents').severity).toBeUndefined(); // there is no such severity
    fireEvent.click(await button(/Clear filters/));
    await at('/incidents');
  });

  it('goes to the last page when a link names one after it', async () => {
    const said = [];
    const watch = new window.MutationObserver(() => said.push(document.body.textContent));
    watch.observe(document.body, { childList: true, subtree: true });
    open('/incidents?page=40');
    expect(await screen.findByRole('link', { name: 'Keeps crashing' })).toBeInTheDocument();
    await at('/incidents');
    watch.disconnect();
    expect(said.join()).toContain('Loading incidents');
    expect(said.join()).not.toMatch(/No (open )?incidents/); // not for a moment either
  });
});

describe('an open cluster and the address', () => {
  it('closes with Back, and the list is as it was', async () => {
    open('/runbooks', '/clusters?state=critical');
    fireEvent.click(await button('Open staging-us'));
    await dialog();
    expect(address()).toBe('/clusters?state=critical&cluster=c-stage');
    await back();
    await closed();
    await at('/clusters?state=critical');
    await back();
    await at('/runbooks');
  });

  it('is not in the way of Back after it was closed with its button', async () => {
    open('/runbooks', '/clusters?state=critical');
    fireEvent.click(await button('Open staging-us'));
    fireEvent.click(within(await dialog()).getByRole('button', { name: /^Close/ }));
    await closed();
    expect(address()).toBe('/clusters?state=critical');
    await back();
    await at('/runbooks');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('opens at the tab a link names, and stays in the app when it is closed', async () => {
    open('/runbooks', '/clusters?cluster=c-prod&show=nodes');
    const shown = await dialog();
    expect(within(shown).getByRole('button', { name: /^Nodes/ })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(within(shown).getByRole('button', { name: 'Agent and token' }));
    await at('/clusters?cluster=c-prod&show=security');
    fireEvent.click(within(shown).getByRole('button', { name: /^Pods/ }));
    await at('/clusters?cluster=c-prod');
    fireEvent.click(within(shown).getByRole('button', { name: 'History' }));
    await at('/clusters?cluster=c-prod&show=events');
    fireEvent.click(within(shown).getByRole('button', { name: /^Close/ }));
    await closed();
    await at('/clusters');
    await back();
    await at('/runbooks');
  });

  it('comes back with Forward', async () => {
    open('/clusters');
    fireEvent.click(await button('Open prod-eu'));
    await dialog();
    await back();
    await closed();
    await act(async () => { go(1); });
    expect(await dialog()).toBeInTheDocument();
    expect(address()).toBe('/clusters?cluster=c-prod');
  });

  it('is dropped with its tab when a link’s cluster is gone', async () => {
    open('/clusters?cluster=c-gone&show=nodes&state=critical');
    await at('/clusters?state=critical');
    expect(screen.getByText(/isn’t in your organization any more/)).toBeInTheDocument();
  });
});

describe('the browser’s tab', () => {
  const titled = (title) => waitFor(() => expect(document.title).toBe(`${title} · ZELQORA`));

  it('is named after the page, the incident and the cluster on top of it', async () => {
    open('/incidents');
    await titled('Incidents');
    fireEvent.click(await screen.findByRole('link', { name: 'Keeps crashing' }));
    await titled('Keeps crashing: cart-0');
    act(() => go('/incidents?incident=inc-1&cluster=c-prod'));
    await titled('prod-eu');
    await back();
    await titled('Keeps crashing: cart-0');
    fireEvent.click(screen.getByRole('link', { name: 'Help' }));
    await titled('Help');
  });

  it('says nothing about the fleet to somebody signed out', async () => {
    localStorage.clear();
    open('/incidents?incident=inc-1');
    await titled('Sign in');
  });
});

describe('the start page', () => {
  const root = process.cwd();
  const html = readFileSync(join(root, 'index.html'), 'utf8');
  const page = new window.DOMParser().parseFromString(html, 'text/html');
  const content = (name) => page.querySelector(`meta[name="${name}"], meta[property="${name}"]`)?.getAttribute('content');
  const tokens = readFileSync(join(root, 'src/styles/tokens.css'), 'utf8');

  it('has an icon, and the files it names exist', () => {
    const icons = [...page.querySelectorAll('link[rel~="icon"], link[rel="apple-touch-icon"]')].map((link) => link.getAttribute('href'));
    const preview = new URL(content('og:image'));
    expect(icons).toHaveLength(2);
    for (const file of [...icons, preview.pathname]) expect(existsSync(join(root, 'public', file)), file).toBe(true);
    // The width and the height are in the first chunk of a PNG.
    const png = readFileSync(join(root, 'public', preview.pathname));
    expect([png.readUInt32BE(16), png.readUInt32BE(20)].map(String)).toEqual([content('og:image:width'), content('og:image:height')]);
  });

  it('uses the app’s colours', () => {
    expect(tokens).toContain(`--color-ink-950: ${content('theme-color')};`);
    for (const [colour] of readFileSync(join(root, 'public/icon.svg'), 'utf8').matchAll(/#[0-9A-F]{6}/gi)) expect(tokens).toContain(colour);
  });

  it('describes the app in a sentence that fits a preview', () => {
    for (const text of [content('description'), content('og:description')]) {
      expect(text.length).toBeLessThan(170);
      expect(text).not.toMatch(/[—–]/);
    }
  });
});
