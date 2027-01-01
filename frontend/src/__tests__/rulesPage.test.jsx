// Simple item 6 of issue #243: Automation, Rules: what ZELQORA may do on each cluster. The tests of the rules came with them from Approvals.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import RulesPage from '../pages/RulesPage';
import RunbooksPage from '../pages/RunbooksPage';

const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });
const ago = (min) => new Date(Date.now() - min * 60_000).toISOString();
const RULES = { mode: 'approve', allowed_actions: ['restart', 'rollback'], allowed_namespaces: ['shop', 'pay'], max_actions_per_hour: 6, configured: true, updated_at: ago(60) };
const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'staging' }];

let rules;
let saved;
const toast = vi.fn();
const puts = () => apiFetch.mock.calls.filter(([, init]) => init?.method === 'PUT');
const show = (role = 'admin', clusters = CLUSTERS) =>
  render(<MemoryRouter><RulesPage clusters={clusters} user={{ role }} triggerToast={toast} /></MemoryRouter>);
const form = () => within(screen.getByRole('region', { name: 'What ZELQORA may do' }));

beforeEach(() => {
  rules = RULES;
  saved = (init) => answer({ ...JSON.parse(init.body), configured: true, updated_at: ago(0) });
  toast.mockReset();
  apiFetch.mockReset();
  apiFetch.mockImplementation(async (url, init) => {
    if (url.endsWith('/policy')) return init?.method === 'PUT' ? saved(init) : answer(rules);
    if (url.endsWith('/runbooks')) return answer({ runbooks: [] });
    return answer({});
  });
});

describe('a cluster’s rules', () => {
  it('are shown once loaded, and saved as typed', async () => {
    show();
    expect(form().getByText('Loading the rules…')).toBeInTheDocument();
    expect(await form().findByRole('radio', { name: 'Ask first' })).toBeChecked();
    expect(form().getByRole('checkbox', { name: 'Restart' })).toBeChecked();
    expect(form().getByRole('checkbox', { name: 'Delete the pod' })).not.toBeChecked();
    fireEvent.click(form().getByRole('radio', { name: 'Run without asking' }));
    fireEvent.click(form().getByRole('checkbox', { name: 'Delete the pod' }));
    fireEvent.click(form().getByRole('checkbox', { name: 'Restart' }));
    fireEvent.change(form().getByLabelText('Namespaces'), { target: { value: ' shop , , api ' } });
    fireEvent.change(form().getByLabelText('Most fixes in an hour'), { target: { value: '9' } });
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The rules were saved.', 'success'));
    expect(puts()[0][0]).toBe('/api/v1/clusters/c1/policy');
    expect(JSON.parse(puts()[0][1].body)).toEqual({ mode: 'auto', allowed_actions: ['rollback', 'delete'], allowed_namespaces: ['shop', 'api'], max_actions_per_hour: 9 });
    expect(form().getByLabelText('Namespaces')).toHaveValue('shop, api');
  });

  it('are never widened because a field is empty', async () => {
    show();
    const save = form().getByRole('button', { name: 'Save the rules' });
    const namespaces = await form().findByLabelText('Namespaces');
    fireEvent.change(namespaces, { target: { value: ' , ' } });
    fireEvent.click(save);
    expect(form().getByRole('alert')).toHaveTextContent('Name at least one namespace');
    fireEvent.change(namespaces, { target: { value: 'shop' } });
    expect(form().queryByRole('alert')).toBeNull();
    for (const bad of ['', '0', '101', '2.5']) {
      fireEvent.change(form().getByLabelText('Most fixes in an hour'), { target: { value: bad } });
      fireEvent.click(save);
      expect(form().getByRole('alert')).toHaveTextContent('between 1 and 100');
    }
    fireEvent.click(form().getByRole('checkbox', { name: 'Restart' }));
    fireEvent.click(form().getByRole('checkbox', { name: 'Roll back to an earlier version' }));
    fireEvent.click(save);
    expect(form().getByRole('alert')).toHaveTextContent('Choose at least one kind of fix');
    expect(puts()).toHaveLength(0);
  });

  it('that were never saved are called a suggestion, and * means every fix', async () => {
    rules = { ...RULES, configured: false, updated_at: null, allowed_actions: ['*'], allowed_namespaces: ['*'] };
    show();
    expect(await form().findByText(/No rules were saved for this cluster yet/)).toBeInTheDocument();
    for (const box of form().getAllByRole('checkbox')) expect(box).toBeChecked();
  });

  it('are only read by those who are not admins', async () => {
    show('operator');
    expect(await form().findByRole('radio', { name: 'Ask first' })).toBeDisabled();
    expect(form().getByText('Only an admin can change these rules.')).toBeInTheDocument();
    expect(form().queryByRole('button', { name: 'Save the rules' })).toBeNull();
  });

  it('that were refused or didn’t arrive say so, and stay as typed', async () => {
    show();
    fireEvent.click(await form().findByRole('radio', { name: 'No fixes' }));
    saved = () => answer({ detail: 'Policy mode is wrong.' }, 400);
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    expect(await form().findByRole('alert')).toHaveTextContent('The rules were not saved: Policy mode is wrong.');
    expect(form().getByRole('radio', { name: 'No fixes' })).toBeChecked();
    saved = () => { throw new TypeError('network'); };
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    await waitFor(() => expect(form().getByRole('alert')).toHaveTextContent("the server can't be reached"));
  });

  it('need a cluster', async () => {
    show('admin', []);
    expect(form().getByText('Connect a cluster to set its rules.')).toBeInTheDocument();
  });

  it('open where something has to change, also right after that part was closed', async () => {
    show();
    const summary = await screen.findByText(/^Limits/);
    const limits = summary.closest('details');
    fireEvent.click(summary);
    await new Promise((resolve) => { setTimeout(resolve, 20); }); // the browser has reported that it opened
    expect(limits.open).toBe(true);
    fireEvent.change(form().getByLabelText('Namespaces'), { target: { value: '' } });
    fireEvent.click(summary);
    expect(limits.open).toBe(false);
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' })); // before it has reported the closing
    await new Promise((resolve) => { setTimeout(resolve, 20); });
    expect(form().getByRole('alert')).toHaveTextContent('Name at least one namespace');
    expect(limits.open).toBe(true);
    fireEvent.click(summary);
    await new Promise((resolve) => { setTimeout(resolve, 20); });
    expect(limits.open).toBe(false); // and it can be closed again
  });

  it('say in a few words what is allowed, and open where something has to change', async () => {
    show();
    const fold = (text) => screen.getByText(text).closest('details');
    await screen.findByText('Allowed fixes: 2 of 10');
    expect(fold(/^Allowed fixes/).open).toBe(false);
    expect(fold(/^Limits/).open).toBe(false);
    expect(screen.getByText('Limits: shop, pay; at most 6 in an hour')).toBeInTheDocument();
    fireEvent.change(form().getByLabelText('Namespaces'), { target: { value: '*, kube-system' } });
    expect(screen.getByText('Limits: every namespace except the system’s, kube-system; at most 6 in an hour')).toBeInTheDocument();
    fireEvent.change(form().getByLabelText('Namespaces'), { target: { value: '' } });
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    expect(fold(/^Limits: no namespace/).open).toBe(true);
    expect(fold(/^Allowed fixes/).open).toBe(false);
    fireEvent.change(form().getByLabelText('Namespaces'), { target: { value: 'shop' } });
    for (const box of form().getAllByRole('checkbox', { checked: true })) fireEvent.click(box);
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    expect(fold('Allowed fixes: 0 of 10').open).toBe(true);
    expect(puts()).toHaveLength(0);
  });
});

describe('the guide', () => {
  const PAGES = [['Rules', '/rules'], ['Runbooks', '/runbooks'], ['Approvals', '/approvals']];
  it.each(['Rules', 'Runbooks'])('says on %s what each page is for, in order, and which one is open', async (here) => {
    render(<MemoryRouter>{here === 'Rules' ? <RulesPage clusters={[]} user={null} /> : <RunbooksPage />}</MemoryRouter>);
    const guide = within(screen.getByRole('list', { name: 'How fixes work, in order' }));
    const steps = guide.getAllByRole('listitem');
    expect(steps.map((step) => step.textContent)).toEqual([
      expect.stringMatching(/^RulesSay which fixes may run/), expect.stringMatching(/^RunbooksAdd fixes of your own/), expect.stringMatching(/^ApprovalsDecide on the fixes/),
    ]);
    PAGES.forEach(([title, path], i) => {
      if (title === here) expect(steps[i]).toHaveAttribute('aria-current', 'step');
      else expect(within(steps[i]).getByRole('link', { name: title })).toHaveAttribute('href', path);
    });
    expect(guide.getAllByRole('link')).toHaveLength(2);
    await screen.findByText(here === 'Rules' ? /Connect a cluster/ : /No runbooks yet/);
  });
});
