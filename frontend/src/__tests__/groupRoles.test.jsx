import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import GroupRolesCard from '../components/GroupRolesCard';
import MembersCard from '../components/MembersCard';
import { useAnswer } from '../hooks/useAnswer';
import OrgAdminPage from '../pages/OrgAdminPage';
import { actionName } from '../utils/auditLog';

const answer = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const PLATFORM = { id: 'group-1', name: 'Platform', members: 3, role: null, updated_at: '2026-12-30T09:00:00Z' };
const ADMINS = { id: 'group-2', name: 'Admins', members: 1, role: 'admin', updated_at: '2026-12-30T09:00:00Z' };
const change = (over = {}) => ({ id: 'group-1', role: 'operator', changed: 0, released: 0, changes: [], ...over });
const ana = { user_id: 'u-ana', email: 'ana@acme.io', from: 'viewer', to: 'operator' };

let groups;
let put;
const onRoles = vi.fn();
const toast = vi.fn();
const sent = () => apiFetch.mock.calls.filter(([, init]) => init?.method === 'PUT').map(([url, init]) => [url, JSON.parse(init.body)]);

/** The card with a server that keeps the roles; `put` answers a change. */
const Card = () => <GroupRolesCard userId="u-me" groups={useAnswer('/api/v1/org/groups')} onRoles={onRoles} triggerToast={toast} />;
const open = async () => {
  render(<Card />);
  return screen.findByRole('combobox', { name: 'Role of the group Platform' });
};

beforeEach(() => {
  vi.clearAllMocks();
  groups = [PLATFORM, ADMINS];
  put = (body) => answer(change({ role: body.role }));
  apiFetch.mockImplementation(async (url, init) => {
    if (init?.method === 'PUT') {
      const body = JSON.parse(init.body);
      const res = await put(body);
      if (res.ok && !body.preview) groups = groups.map((g) => (url.includes(g.id) ? { ...g, role: body.role } : g));
      return res;
    }
    if (init?.method === 'DELETE') {
      groups = groups.filter((g) => !url.endsWith(g.id));
      return answer({ status: 'REMOVED' });
    }
    return answer({ default_role: 'viewer', groups });
  });
});

describe('the groups card', () => {
  it('says whose role changes, and saves only when told to', async () => {
    put = (body) => answer(change({ role: body.role, changed: 7, changes: [ana, { ...ana, user_id: 'u-ion', email: 'ion@acme.io' }] }));
    const select = await open();
    fireEvent.change(select, { target: { value: 'operator' } });
    expect(screen.getByText('Checking whose role this changes…')).toBeTruthy();
    expect(await screen.findByText('This changes the role of 7 people:')).toBeTruthy();
    expect(screen.getByText('ana@acme.io: Viewer to Operator')).toBeTruthy();
    expect(screen.getByText('and 5 more')).toBeTruthy();
    expect(sent()).toEqual([['/api/v1/org/groups/group-1/role', { role: 'operator', preview: true }]]);
    expect(onRoles).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Give the role Operator' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Platform now gives the role Operator. 7 people got another role.', 'success'));
    expect(sent()[1][1]).toEqual({ role: 'operator', preview: false });
    expect(onRoles).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.queryByText(/This changes the role/)).toBeNull());
    expect(select.value).toBe('operator');
    await waitFor(() => expect(document.activeElement).toBe(select));
  });

  it('leaves everything as it was when the admin changes their mind', async () => {
    const select = await open();
    fireEvent.change(select, { target: { value: 'viewer' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Leave it' }));
    expect(select.value).toBe('');
    expect(screen.queryByRole('button', { name: /Give the role/ })).toBeNull();
    expect(document.activeElement).toBe(select);
    expect(sent()).toHaveLength(1);
  });

  it('warns that the identity provider then decides who is an admin, and that you would lose this page', async () => {
    const select = await open();
    fireEvent.change(select, { target: { value: 'admin' } });
    expect(await screen.findByText(/then decides who is an admin here/)).toBeTruthy();
    expect(screen.getByText(/Nobody’s role changes now/)).toBeTruthy();
    put = () => answer(change({ role: 'viewer', changed: 1, changes: [{ user_id: 'u-me', email: 'me@acme.io', from: 'admin', to: 'viewer' }] }));
    fireEvent.change(select, { target: { value: 'viewer' } });
    expect(await screen.findByText('me@acme.io (you): Admin to Viewer')).toBeTruthy();
    expect(screen.getByText('This changes the role of 1 person:')).toBeTruthy();
    expect(screen.getByText(/You would no longer be an admin/)).toBeTruthy();
    expect(screen.queryByText(/then decides who is an admin here/)).toBeNull();
  });

  it('says that people keep their role when a group stops giving one', async () => {
    await open();
    put = () => answer(change({ id: 'group-2', role: null, released: 1 }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Role of the group Admins' }), { target: { value: '' } });
    expect(await screen.findByText(/1 person will keep the role they have/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Take the role off' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Admins no longer gives a role.', 'success'));
    expect(sent()[1][1]).toEqual({ role: null, preview: false });
  });

  it('says why the server refused, when looking and when saving', async () => {
    put = () => answer({ detail: 'This would leave the organization without an active admin.' }, 400);
    const select = await open();
    fireEvent.change(select, { target: { value: 'viewer' } });
    expect((await screen.findByRole('alert')).textContent).toContain('without an active admin');
    expect(select.value).toBe('');
    put = (body) => (body.preview ? answer(change()) : answer({ detail: 'Try again.' }, 503));
    fireEvent.change(select, { target: { value: 'operator' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Give the role Operator' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Try again.');
    expect(select.value).toBe('');
    expect(onRoles).not.toHaveBeenCalled();
  });

  it('shows what the last choice changes, whichever answer comes last', async () => {
    const waiting = {};
    put = (body) => new Promise((resolve) => { waiting[body.role] = (n) => resolve(answer(change({ role: body.role, changed: n }))); });
    const select = await open();
    fireEvent.change(select, { target: { value: 'viewer' } });
    fireEvent.change(select, { target: { value: 'operator' } });
    await act(async () => waiting.operator(2));
    await act(async () => waiting.viewer(9));
    expect(screen.getByText('This changes the role of 2 people:')).toBeTruthy();
    expect(screen.queryByText(/9 people/)).toBeNull();
  });

  it('drops a choice that was not saved when the role was changed elsewhere meanwhile', async () => {
    const card = (role) => (
      <GroupRolesCard
        userId="u-me" onRoles={onRoles} triggerToast={toast}
        groups={{ data: { default_role: 'viewer', groups: [{ ...PLATFORM, role }] }, setData: vi.fn(), error: '', reload: vi.fn() }}
      />
    );
    const { rerender } = render(card(null));
    const select = screen.getByRole('combobox', { name: 'Role of the group Platform' });
    fireEvent.change(select, { target: { value: 'operator' } });
    await screen.findByRole('button', { name: 'Give the role Operator' });
    rerender(card('admin'));
    expect(select.value).toBe('admin');
    expect(screen.queryByRole('button', { name: /Give the role/ })).toBeNull();
  });

  it('removes only a group without a role, after asking', async () => {
    await open();
    expect(screen.queryByRole('button', { name: 'Remove the group Admins' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Remove the group Platform' }));
    expect(apiFetch.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm remove the group Platform' }));
    await waitFor(() => expect(screen.queryByRole('combobox', { name: 'Role of the group Platform' })).toBeNull());
    expect(toast).toHaveBeenCalledWith('Platform was removed.', 'success');
  });

  it('says how groups get here when there are none, that it is loading, and why it could not', async () => {
    let go;
    apiFetch.mockImplementation(() => new Promise((resolve) => { go = resolve; }));
    const { unmount } = render(<Card />);
    expect(screen.getByRole('status').textContent).toContain('Loading the groups…');
    expect(screen.queryByText(/No groups yet/)).toBeNull();
    await act(async () => go(answer({ default_role: 'operator', groups: [] })));
    expect(screen.getByText(/No groups yet. They appear once your identity provider sends them/)).toBeTruthy();
    expect(screen.getByText(/gets the role Operator, or keeps a lower one/)).toBeTruthy();
    unmount();
    apiFetch.mockImplementation(async () => answer({ detail: 'busy' }, 503));
    render(<Card />);
    expect(await screen.findByText(/busy/)).toBeTruthy();
    expect(screen.queryByText(/No groups yet/)).toBeNull();
  });
});

describe('a role that comes from a group', () => {
  it('is shown with its groups and has nothing to choose', () => {
    const member = { id: 'u-ana', email: 'ana@acme.io', full_name: 'Ana', role: 'operator', is_active: true };
    const list = (members) => ({ data: { members }, setData: vi.fn(), error: '', reload: vi.fn() });
    const props = { userId: 'u-me', onPlaces: vi.fn(), security: { data: { require_mfa: false }, setData: vi.fn(), error: '', reload: vi.fn() } };
    render(<MembersCard {...props} members={list([
      { ...member, role_from_group: true, role_groups: ['Admins', 'Platform'] },
      { ...member, id: 'u-ion', full_name: 'Ion', role_from_group: false, role_groups: [] },
    ])} />);
    const row = screen.getByText('from Admins, Platform').closest('tr');
    expect(within(row).getByText('Operator')).toBeTruthy();
    expect(within(row).queryByRole('combobox')).toBeNull();
    expect(within(row).getByRole('button', { name: 'Suspend Ana' })).toBeTruthy();
    expect(screen.getByRole('combobox', { name: 'Role of Ion' }).value).toBe('operator');
  });

  it('has names in the audit log', () => {
    for (const action of ['SCIM_GROUP_CREATE', 'SCIM_GROUP_UPDATE', 'SCIM_GROUP_DELETE', 'ORG_GROUP_ROLE_SET', 'ORG_GROUP_REMOVE', 'GROUP_ROLE_CHANGE']) {
      expect(actionName(action)).toMatch(/[Gg]roup/);
      expect(actionName(action)).not.toContain('_');
    }
  });
});

describe('the Organization page', () => {
  it('loads the members again after a group changed roles', async () => {
    const serve = apiFetch.getMockImplementation();
    apiFetch.mockImplementation(async (url, init) => (url.startsWith('/api/v1/org/groups') ? serve(url, init) : answer(url.endsWith('/plan') ? { detail: 'busy' } : {}, url.endsWith('/plan') ? 503 : 200)));
    render(<OrgAdminPage user={{ id: 'u-me', role: 'admin', org_id: 'org-1' }} triggerToast={toast} />);
    fireEvent.change(await screen.findByRole('combobox', { name: 'Role of the group Platform' }), { target: { value: 'operator' } });
    const asked = () => apiFetch.mock.calls.filter(([url]) => url === '/api/v1/org/members').length;
    const before = asked();
    fireEvent.click(await screen.findByRole('button', { name: 'Give the role Operator' }));
    await waitFor(() => expect(asked()).toBe(before + 1));
  });
});
