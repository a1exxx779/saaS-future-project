// Growth item 4, part A: an admin makes a key that only reads, sees it once, and withdraws it.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import ApiKeysCard from '../components/ApiKeysCard';
import { FAQ_DATA } from '../pages/faqContent';

const KEYS = '/api/v1/org/api-keys';
const CLUSTERS = ['prod-eu', 'staging'].map((name) => ({ cluster_id: `c-${name}`, name }));
const inDays = (days) => new Date(Date.now() + days * 24 * 3600 * 1000).toISOString();
const KEY = {
  id: 'k-1', name: 'Grafana', hint: 'x9Yz', all_clusters: false, cluster_ids: ['c-prod-eu'], created_by: 'ada@acme.test', creator_is_admin: true,
  created_at: inDays(-1), expires_at: inDays(80), last_used_at: null,
};
const RAW = 'zq_api_only-shown-once-x9Yz';
const answer = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const calls = (method) => apiFetch.mock.calls.filter(([, init]) => init?.method === method);

/** The card over a server that keeps what is made and withdrawn. */
const show = async (keys = [KEY], { refuse, max_keys = 50 } = {}) => {
  const store = { keys };
  apiFetch.mockImplementation(async (url, init) => {
    if (init?.method && refuse) return answer(...refuse);
    if (init?.method === 'POST') {
      const made = { ...KEY, id: 'k-new', ...JSON.parse(init.body) };
      store.keys = [...store.keys, made];
      return answer({ ...made, key: RAW }, 201);
    }
    if (init?.method === 'DELETE') store.keys = store.keys.filter((k) => `${KEYS}/${k.id}` !== url);
    return answer(init?.method ? {} : { api_keys: store.keys, max_keys });
  });
  const toast = vi.fn();
  render(<ApiKeysCard clusters={CLUSTERS} triggerToast={toast} />);
  await screen.findAllByText(keys.length ? new RegExp(`ends in ${keys[0].hint}`) : 'No keys yet.');
  return toast;
};
const newKey = () => screen.getByRole('button', { name: 'New key' });
const press = (name) => fireEvent.click(screen.getByRole('button', { name }));
const row = (name) => screen.getByRole('button', { name: `Withdraw ${name}` }).closest('tr');

beforeEach(() => vi.clearAllMocks());

describe('the keys', () => {
  it('are listed with what they read, until when, and when they were last used', async () => {
    await show([
      KEY,
      { ...KEY, id: 'k-2', name: 'Nightly', all_clusters: true, cluster_ids: [], expires_at: inDays(5), last_used_at: inDays(-2) },
      { ...KEY, id: 'k-3', name: 'Old one', cluster_ids: [], expires_at: inDays(-1) },
    ]);
    expect(row('Grafana')).toHaveTextContent(/ends in x9Yz, from ada@acme\.test.*prod-eu.*Works.*Not yet/);
    expect(row('Nightly')).toHaveTextContent(/All.*Ends soon/);
    expect(row('Nightly')).not.toHaveTextContent('Not yet');
    expect(row('Old one')).toHaveTextContent(/None.*Ended/);
    expect(row('Old one').querySelector('.badge-healthy, .pulse-dot.healthy')).toBeNull();
    expect(screen.getByText(/A key only reads: it can’t approve a fix or change a setting/)).toBeInTheDocument();
  });

  it('say that there are none, and never that when they could not be loaded', async () => {
    await show([]);
    expect(newKey()).toBeEnabled();
    document.body.innerHTML = '';
    apiFetch.mockImplementation(async () => answer({ detail: 'The database is busy.' }, 503));
    render(<ApiKeysCard clusters={CLUSTERS} />);
    expect(await screen.findByText(/The database is busy/)).toBeInTheDocument();
    expect(screen.queryByText('No keys yet.')).toBeNull();
    expect(newKey()).toBeDisabled();
  });

  it('warn about a key whose maker is no longer an admin, by its name', async () => {
    await show([KEY, { ...KEY, id: 'k-2', name: 'Left behind', creator_is_admin: false }]);
    const warnings = document.querySelectorAll('.zq-form-warning');
    expect([...warnings].map((w) => w.textContent)).toEqual(['Whoever made the key Left behind is no longer an admin here. Replace it, in case they kept a copy.']);
  });

  it('can’t be more than the server allows, and the page says so first', async () => {
    await show([KEY], { max_keys: 1 });
    expect(newKey()).toBeDisabled();
    expect(screen.getByText(/withdraw one to make another/)).toBeInTheDocument();
  });
});

describe('a new key', () => {
  it('starts with 90 days, is sent as chosen, and is shown once', async () => {
    const toast = await show([]);
    press('New key');
    const name = screen.getByLabelText(/^Name/);
    expect(name).toHaveFocus();
    expect(screen.getByLabelText('Works for')).toHaveValue('90');
    fireEvent.change(name, { target: { value: '  Board ' } });
    fireEvent.change(screen.getByLabelText('Works for'), { target: { value: '30' } });
    fireEvent.click(screen.getByLabelText('All clusters, including ones added later'));
    fireEvent.click(screen.getByLabelText('staging'));
    press('Create the key');
    expect(await screen.findByTestId('api-key')).toHaveTextContent(RAW);
    expect(JSON.parse(calls('POST')[0][1].body)).toEqual({ name: 'Board', expires_days: 30, all_clusters: false, cluster_ids: ['c-staging'] });
    expect(screen.queryByRole('form')).toBeNull();
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('shown only once'), 'success');
    await waitFor(() => expect(row('Board')).toHaveTextContent('staging'));
    press('Done');
    expect(document.body.textContent).not.toContain(RAW);
  });

  it('needs a name and a cluster before anything is sent', async () => {
    await show([]);
    press('New key');
    press('Create the key');
    expect(screen.getByRole('alert')).toHaveTextContent('Give the key a name.');
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'Board' } });
    fireEvent.click(screen.getByLabelText('All clusters, including ones added later'));
    press('Create the key');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at least one cluster');
    expect(calls('POST')).toEqual([]);
  });

  it('that the server refuses keeps what was typed and says why', async () => {
    await show([], { refuse: [{ detail: 'Unknown cluster: staging' }, 400] });
    press('New key');
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'Board' } });
    press('Create the key');
    expect(await screen.findByRole('alert')).toHaveTextContent('Unknown cluster: staging');
    expect(screen.getByLabelText(/^Name/)).toHaveValue('Board');
    expect(screen.getByRole('button', { name: 'Create the key' })).toBeEnabled();
    expect(screen.queryByTestId('api-key')).toBeNull();
    press('Cancel');
    await waitFor(() => expect(newKey()).toHaveFocus());
  });
});

describe('withdrawing a key', () => {
  it('asks first, then it is gone, with the copy of it on the page', async () => {
    const toast = await show([]);
    press('New key');
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'Board' } });
    press('Create the key');
    await screen.findByTestId('api-key');
    fireEvent.click(await screen.findByRole('button', { name: 'Withdraw Board' }));
    expect(screen.getByText(/can’t read anything any more, from now on/)).toBeInTheDocument();
    expect(calls('DELETE')).toEqual([]);
    press('Confirm withdraw Board');
    expect(await screen.findByText('No keys yet.')).toBeInTheDocument();
    expect(calls('DELETE')[0][0]).toBe(`${KEYS}/k-new`);
    expect(screen.queryByTestId('api-key')).toBeNull();
    expect(toast).toHaveBeenLastCalledWith('Board was withdrawn.', 'success');
  });

  it('that fails leaves it in the list, and says so', async () => {
    const toast = await show([KEY], { refuse: [{ detail: 'The database is busy.' }, 503] });
    press('Withdraw Grafana');
    press('Confirm withdraw Grafana');
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The database is busy.', 'error'));
    expect(row('Grafana')).toBeInTheDocument();
  });
});

it('the card shows how to use a key, with this server’s address and no real key', async () => {
  await show([KEY]);
  const how = within(screen.getByText('How to use a key').closest('details'));
  expect(how.getByText(`curl -H "Authorization: Bearer YOUR_KEY" ${window.location.origin}/api/public/v1/clusters`)).toBeInTheDocument();
  expect(how.getAllByRole('listitem').map((li) => li.querySelector('code').textContent)).toEqual(['clusters', 'incidents', 'fixes', 'costs', 'key'].map((p) => `/api/public/v1/${p}`));
  expect(FAQ_DATA.find((faq) => faq.id === 'api-keys').bulletPoints.join(' ')).toContain('120 times a minute');
});
