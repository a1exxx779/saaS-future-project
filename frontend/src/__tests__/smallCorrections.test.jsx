// v5 item 7: what Settings, the setup guide, the Resources page, the Audit Log and the copilot button say and do.
import React, { useState } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import SettingsPage from '../pages/SettingsPage';
import DocsModal from '../components/DocsModal';
import AuditPage from '../pages/AuditPage';
import ResourcesPage from '../pages/ResourcesPage';
import Header from '../components/Header';
import AiChatWindow from '../components/AiChatWindow';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));
import { apiFetch } from '../api/client';

const serve = (answers = {}) => apiFetch.mockImplementation((url) => Promise.resolve(new Response(JSON.stringify(answers[url] ?? {}), { status: 200 })));

beforeEach(() => {
  vi.clearAllMocks();
  serve();
});

describe('Settings: auto-heal', () => {
  const NOTHING = /Does nothing yet: it starts once your own AI is connected/;
  const open = (config) => {
    serve({ '/api/v1/settings/ai-config': { provider: 'groq', auto_heal: true, ...config } });
    render(<SettingsPage triggerToast={vi.fn()} retentionDays={7} setRetentionDays={vi.fn()} handlePurgeMetrics={vi.fn()} />);
    return waitFor(() => expect(screen.getByLabelText('AI provider')).toHaveValue('groq'));
  };

  it('says that it does nothing until AI is on, and that fixes wait for approval', async () => {
    await open({ enabled: false });
    expect(screen.getByText(NOTHING)).toBeTruthy();
    expect(screen.getByText(/It waits for your approval on the Approvals page, unless/)).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Use your own AI' }));
    expect(screen.queryByText(NOTHING)).toBeNull();
  });

  it('leaves the first part out when AI is on', async () => {
    await open({ enabled: true });
    expect(screen.queryByText(NOTHING)).toBeNull();
  });
});

describe('the setup guide', () => {
  it("links to this server's API documentation, only when it has one", async () => {
    serve({ '/api/v1/system/status': { ready: true, api_docs: true } });
    const { unmount } = render(<DocsModal onClose={vi.fn()} />);
    expect(await screen.findByRole('link', { name: /Open the API docs/ })).toHaveAttribute('href', '/docs');
    unmount();

    serve({ '/api/v1/system/status': { ready: true, api_docs: false } });
    render(<DocsModal onClose={vi.fn()} />);
    await waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole('link', { name: /Open the API docs/ })).toBeNull();
  });
});

it('the Resources page promises no network, memory or storage figures', () => {
  const { container } = render(<ResourcesPage clusters={[]} loaded loadError="" onRetry={vi.fn()} setSelectedCluster={vi.fn()} />);
  expect(screen.getByRole('heading', { name: 'Nodes and pods per cluster' })).toBeTruthy();
  expect(container.textContent).not.toMatch(/Network|Storage|RAM|Quota/);
});

it("the Audit Log's table can be reached and scrolled with the keyboard", async () => {
  serve({ '/api/v1/audit-logs': { logs: [] } });
  render(<AuditPage />);
  const region = screen.getByRole('region', { name: 'Audit events' });
  expect(region).toHaveAttribute('tabindex', '0');
  expect(region.querySelector('table')).not.toBeNull();
});

describe('the copilot button', () => {
  beforeEach(() => { window.HTMLElement.prototype.scrollIntoView = vi.fn(); }); // jsdom has none

  function Shell({ viewport }) {
    const [view, setView] = useState('closed');
    return (
      <>
        <Header viewport={viewport} copilotOpen={view === 'open'} onToggleCopilot={() => setView((v) => (v === 'open' ? 'closed' : 'open'))} />
        <AiChatWindow clusters={[]} triggerToast={vi.fn()} view={view} onViewChange={setView} />
      </>
    );
  }

  it.each(['desktop', 'tablet', 'phone'])('is in the header, not over the page (%s)', (viewport) => {
    render(<Shell viewport={viewport} />);
    expect(screen.getByRole('banner')).toContainElement(screen.getByRole('button', { name: 'Copilot' }));
  });

  it('opens and closes the chat, and takes the keyboard along', () => {
    render(<Shell viewport="desktop" />);
    const button = screen.getByRole('button', { name: 'Copilot' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(screen.getByRole('region', { name: 'Copilot' })).toHaveFocus();
    expect(button).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(screen.getByTitle('Close chat'));
    expect(screen.queryByRole('region', { name: 'Copilot' })).toBeNull();
    expect(button).toHaveFocus();
  });

  it('asks the server nothing until it is opened', () => {
    apiFetch.mockClear();
    render(<Shell viewport="desktop" />);
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Copilot' }));
    expect(apiFetch).toHaveBeenCalledWith('/api/v1/settings/ai-config');
  });

  it('brings back a minimized chat', () => {
    render(<Shell viewport="desktop" />);
    const button = screen.getByRole('button', { name: 'Copilot' });
    fireEvent.click(button);
    fireEvent.click(screen.getByTitle('Minimize'));
    expect(screen.queryByRole('textbox', { name: /copilot/i })).toBeNull();
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(screen.getByTitle('Minimize')).toBeTruthy();
    fireEvent.click(button);
    expect(screen.queryByRole('region', { name: 'Copilot' })).toBeNull();
  });
});
