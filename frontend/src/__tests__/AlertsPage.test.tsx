// UI item 12, part A: the tokens other tools send alerts with, and the sound of this browser.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import InboundTokensCard from '../components/InboundTokensCard';
import AlertsPage from '../pages/AlertsPage';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

const CONFIGS = '/api/v1/integrations/configs';
const TOKEN = { id: 'int-1', provider: 'opsgenie', name: 'On-call', has_signing_secret: false, is_active: true, last_used_at: null };
const serve = (answers: Record<string, object | null>) => vi.mocked(apiFetch).mockImplementation(async (url, init) => {
  const body = answers[`${init?.method || 'GET'} ${String(url)}`];
  return { ok: body !== null && body !== undefined, status: body ? 200 : 500, json: async () => body ?? {} } as Response;
});
const sent = (method: string) => vi.mocked(apiFetch).mock.calls.filter(([, init]) => init?.method === method);

beforeEach(() => vi.clearAllMocks());

describe('alerts from other tools', () => {
  it('lists each token with where its tool sends to, and nothing for a revoked one', async () => {
    serve({ [`GET ${CONFIGS}`]: { configs: [{ ...TOKEN, id: 'old', name: 'Old', is_active: false }, TOKEN] } });
    render(<InboundTokensCard user={{ role: 'admin' }} />);
    const row = within((await screen.findByText('On-call')).closest('tr') as HTMLElement);
    expect(row.getByText(`${window.location.origin}/api/v1/integrations/opsgenie/webhook`)).toBeInTheDocument();
    expect(row.getByText('Never')).toBeInTheDocument();
    const old = within(screen.getByText('Old').closest('tr') as HTMLElement);
    expect(old.getByText('Revoked')).toBeInTheDocument();
    expect(old.queryByRole('button')).toBeNull();
  });

  it('revokes a token only once that is confirmed', async () => {
    serve({ [`GET ${CONFIGS}`]: { configs: [TOKEN] }, [`DELETE ${CONFIGS}/int-1`]: {} });
    const toast = vi.fn();
    render(<InboundTokensCard user={{ role: 'admin' }} triggerToast={toast} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke On-call' }));
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Revoke On-call' })).toHaveFocus();
    expect(sent('DELETE')).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Revoke On-call' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm revoke On-call' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The token "On-call" was revoked.', 'info'));
    expect(sent('DELETE')).toHaveLength(1);
  });

  it('gives Slack addresses that name the token, as Slack cannot send it', async () => {
    serve({ [`GET ${CONFIGS}`]: { configs: [] }, [`POST ${CONFIGS}`]: { ...TOKEN, id: 'int-9', provider: 'slack', name: 'Approvals', webhook_token: 'zq_int_x' } });
    render(<InboundTokensCard user={{ role: 'admin' }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add a tool' }));
    fireEvent.change(screen.getByLabelText('Tool'), { target: { value: 'slack' } });
    expect(screen.getByLabelText('Signing secret')).toBeRequired();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: ' Approvals ' } });
    fireEvent.change(screen.getByLabelText('Signing secret'), { target: { value: 's3cret' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await screen.findByTestId('issued-integration-token')).toHaveTextContent('zq_int_x');
    expect(JSON.parse(String(sent('POST')[0][1]?.body))).toEqual({ provider: 'slack', name: 'Approvals', signing_secret: 's3cret' });
    expect(screen.getByText(/slack\/actions\?integration_id=int-9$/)).toBeInTheDocument();
    expect(screen.getByText(/slack\/commands\?integration_id=int-9$/)).toBeInTheDocument();
  });

  it('says why a token was not created, and when the list could not be loaded', async () => {
    serve({});
    render(<InboundTokensCard user={{ role: 'admin' }} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the tokens');
    expect(screen.queryByText(/No tool sends alerts/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add a tool' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'X' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await within(screen.getByRole('form')).findByRole('alert')).toHaveTextContent('Could not create the token.');
  });

  it('asks the server for nothing when somebody is not an admin', () => {
    render(<InboundTokensCard user={{ role: 'operator' }} />);
    expect(screen.getByText(/Only an organization admin can see, create and revoke/)).toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
  });
});

it('changes the sound of this browser and plays it', async () => {
  serve({});
  const setSound = vi.fn();
  const play = vi.fn();
  render(<AlertsPage alertPersona="unknown" setAlertPersona={setSound} handleSoundTest={play} />);
  expect(screen.getByLabelText('Sound')).toHaveDisplayValue('Chime');
  fireEvent.change(screen.getByLabelText('Sound'), { target: { value: 'executive' } });
  expect(setSound).toHaveBeenCalledWith('executive');
  expect(localStorage.getItem('zelqora_alert_persona')).toBe('executive');
  fireEvent.click(screen.getByRole('button', { name: 'Play the chime' }));
  expect(play).toHaveBeenCalledWith('heal');
  await screen.findAllByRole('alert'); // the lists above it couldn't be loaded here
});
