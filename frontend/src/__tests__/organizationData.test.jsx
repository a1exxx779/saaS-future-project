// v5 item 8: downloading, importing and deleting an organization's data.
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import OrganizationDataCard from '../components/OrganizationDataCard';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const TERMS = {
  name: 'Acme', problem: null, clusters: 2, users: 3, needs_password: true, needs_code: false, needs_new_sign_in: false, sign_in_minutes: 10,
};
const json = (body, status = 200) => new Response(JSON.stringify(body), { status });

let notify;
let onImported;
let onDeleted;

function open(terms = {}, answers = {}) {
  apiFetch.mockImplementation((url, options) => {
    if (url === '/api/v1/org/deletion') return Promise.resolve(json({ ...TERMS, ...terms }));
    return Promise.resolve(answers[url] ? answers[url](options) : json({}));
  });
  return render(<OrganizationDataCard orgId="org-1" notify={notify} onImported={onImported} onDeleted={onDeleted} />);
}

const sent = (url) => apiFetch.mock.calls.filter(([u]) => u === url).map(([, o]) => (o?.body ? JSON.parse(o.body) : null));

beforeEach(() => {
  vi.clearAllMocks();
  notify = vi.fn();
  onImported = vi.fn();
  onDeleted = vi.fn();
});

describe('deleting', () => {
  const startDeleting = async () => fireEvent.click(await screen.findByRole('button', { name: 'Delete organization…' }));

  it('says what goes, and waits for the exact name', async () => {
    open({}, { '/api/v1/org/delete': () => json({ status: 'DELETED' }) });
    await startDeleting();
    const form = await screen.findByRole('form', { name: 'Delete Acme?' });
    expect(form.textContent).toContain('2 clusters');
    expect(form.textContent).toContain('All 3 accounts are deleted');
    expect(form.textContent).toContain('helm uninstall zelqora-agent -n zelqora-system');
    const button = screen.getByRole('button', { name: 'Delete everything' });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Type the organization's name/), { target: { value: 'acme' } });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Type the organization's name/), { target: { value: 'Acme' } });
    fireEvent.change(screen.getByLabelText('Your password'), { target: { value: 'pw' } });
    fireEvent.click(button);
    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1));
    expect(sent('/api/v1/org/delete')).toEqual([{ name: 'Acme', password: 'pw', code: null }]);
  });

  it('takes the name as a phone types it', async () => {
    open({ name: "Dana  Test's organization" });
    await startDeleting();
    const field = await screen.findByLabelText(/Type the organization's name/);
    fireEvent.change(field, { target: { value: 'Dana Tests organization' } });
    expect(screen.getByRole('button', { name: 'Delete everything' })).toBeDisabled();
    fireEvent.change(field, { target: { value: 'Dana Test\u2019s organization ' } });
    expect(screen.getByRole('button', { name: 'Delete everything' })).toBeEnabled();
  });

  it('asks for a new sign-in when the last one got too old while the page was open', async () => {
    open({ needs_password: false });
    const button = await screen.findByRole('button', { name: 'Delete organization…' });
    apiFetch.mockResolvedValue(json({ ...TERMS, needs_password: false, needs_new_sign_in: true }));
    fireEvent.click(button);
    expect(await screen.findByText(/sign in again through single sign-on/)).toBeTruthy();
    expect(screen.queryByRole('form')).toBeNull();
  });

  it('shows why the server refused, and keeps the form', async () => {
    open({ needs_code: true }, { '/api/v1/org/delete': () => json({ detail: 'Password is incorrect.' }, 400) });
    await startDeleting();
    fireEvent.change(await screen.findByLabelText(/Type the organization's name/), { target: { value: 'Acme' } });
    fireEvent.change(screen.getByLabelText('Your password'), { target: { value: 'pw' } });
    fireEvent.change(screen.getByLabelText(/authenticator app/), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: 'Delete everything' }));
    expect(await screen.findByText('Password is incorrect.')).toBeTruthy();
    expect(sent('/api/v1/org/delete')[0].code).toBe('123456');
    expect(onDeleted).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('form')).toBeNull();
  });

  it('asks single sign-on users for a new sign-in, then for no password', async () => {
    const { unmount } = open({ needs_password: false, needs_new_sign_in: true });
    expect(await screen.findByText(/sign in again through single sign-on/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Delete organization…' })).toBeNull();
    unmount();
    open({ needs_password: false, clusters: 0, users: 1 });
    await startDeleting();
    const form = await screen.findByRole('form');
    expect(screen.queryByLabelText('Your password')).toBeNull();
    expect(form.textContent).toContain('Your account is deleted');
    expect(form.textContent).not.toContain('helm uninstall');
  });

  it("isn't offered for the server's own organization, or when the terms can't be read", async () => {
    const { unmount } = open({ problem: "This is the server's own organization." });
    expect(await screen.findByText("This is the server's own organization.")).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Delete organization…' })).toBeNull();
    unmount();
    apiFetch.mockResolvedValue(json({ detail: 'nope' }, 500));
    render(<OrganizationDataCard orgId="org-1" notify={notify} onDeleted={onDeleted} />);
    expect(await screen.findByText(/Couldn't check whether it can be deleted: nope/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Delete organization…' })).toBeNull();
  });
});

describe('export and import', () => {
  it('downloads the file under the organization’s id, and reports a failure', async () => {
    URL.createObjectURL = vi.fn(() => 'blob:x');
    URL.revokeObjectURL = vi.fn();
    const names = [];
    const click = vi.spyOn(window.HTMLAnchorElement.prototype, 'click').mockImplementation(function name() { names.push(this.download); });
    let ok = true;
    open({}, { '/api/v1/org/export': () => (ok ? json({ org_id: 'org-1' }) : json({ detail: 'busy' }, 503)) });
    fireEvent.click(screen.getByRole('button', { name: 'Download all data' }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith(expect.stringMatching(/was downloaded/), 'success'));
    expect(names).toEqual(['zelqora-org-1.json']);
    ok = false;
    fireEvent.click(screen.getByRole('button', { name: 'Download all data' }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith("Couldn't download the data: busy", 'error'));
    expect(names).toHaveLength(1);
    click.mockRestore();
  });

  const pick = (text) => fireEvent.change(screen.getByLabelText('Import a file'), { target: { files: [{ text: () => Promise.resolve(text) }] } });

  it('sends only what an import reads', async () => {
    open({}, { '/api/v1/org/import': () => json({ restored_counts: { clusters: 1, incidents: 4 } }) });
    pick(JSON.stringify({ clusters: [{ id: 'c' }], incidents: [], audit_logs: [{ id: 'big' }], members: [{ email: 'a@x.io' }] }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith('Imported 1 cluster and 4 incidents.', 'success'));
    expect(sent('/api/v1/org/import')).toEqual([{ clusters: [{ id: 'c' }], policies: [], incidents: [], remediation_actions: [], learned_memories: [] }]);
    expect(onImported).toHaveBeenCalledTimes(1);
  });

  it("refuses a file that isn't an export", async () => {
    open();
    for (const text of ['not json', '{"name": "package"}', '[1]', 'null']) {
      notify.mockClear();
      pick(text);
      await waitFor(() => expect(notify).toHaveBeenCalledWith("Couldn't import the file: it isn't a ZELQORA export", 'error'));
      await waitFor(() => expect(screen.getByLabelText('Import a file')).toBeEnabled());
    }
    expect(sent('/api/v1/org/import')).toEqual([]);
  });
});
