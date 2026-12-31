// Changing the password on the Settings page.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import PasswordCard from '../components/PasswordCard';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

function fill(current, next, again = next) {
  fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
  fireEvent.change(screen.getByLabelText('Current password'), { target: { value: current } });
  fireEvent.change(screen.getByLabelText('New password (at least 12 characters)'), { target: { value: next } });
  fireEvent.change(screen.getByLabelText('New password again'), { target: { value: again } });
  fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
}

describe('PasswordCard', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('zelqora_token', 'old');
  });
  afterEach(() => vi.unstubAllGlobals());

  it('changes the password and hands on the new session', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ access_token: 'new', refresh_token: null, user: {} })));
    const renewed = vi.fn();
    const toast = vi.fn();
    render(<PasswordCard onSessionRenewed={renewed} triggerToast={toast} />);
    fill('Old-Password-1', 'New-Password-1');
    await waitFor(() => expect(renewed).toHaveBeenCalledWith('new'));
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('was changed'), 'success');
    expect(screen.queryByLabelText('Current password')).toBeNull();
  });

  it('sends nothing when the new passwords differ', () => {
    vi.stubGlobal('fetch', vi.fn());
    render(<PasswordCard />);
    fill('Old-Password-1', 'New-Password-1', 'New-Password-2');
    expect(screen.getByRole('alert').textContent).toBe("The two new passwords aren't the same.");
    expect(fetch).not.toHaveBeenCalled();
  });

  it('says why the server refused, and keeps the form and the session', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: "That isn't your current password." }, 400)));
    const renewed = vi.fn();
    render(<PasswordCard onSessionRenewed={renewed} />);
    fill('Wrong-Password-1', 'New-Password-1');
    expect((await screen.findByRole('alert')).textContent).toBe("That isn't your current password.");
    expect(renewed).not.toHaveBeenCalled();
    expect(localStorage.getItem('zelqora_token')).toBe('old');
  });

  it('forgets what was typed on Cancel', () => {
    render(<PasswordCard />);
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    fireEvent.change(screen.getByLabelText('Current password'), { target: { value: 'typed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(screen.getByLabelText('Current password').value).toBe('');
  });
});
