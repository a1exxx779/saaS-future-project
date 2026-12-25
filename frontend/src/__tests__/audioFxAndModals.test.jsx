import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { soundFx } from '../utils/audioFx';
import Header from '../components/Header';
import SecurityAuditModal from '../components/SecurityAuditModal';
import DocsModal from '../components/DocsModal';
import SplashScreenModal from '../components/SplashScreenModal';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

describe('audioFx default mute & alias safety', () => {
  const originalAudioContext = window.AudioContext;

  beforeEach(() => {
    localStorage.clear();
    soundFx.audioCtx = null;
    soundFx.setSoundEnabled(false);
    localStorage.clear();
  });

  afterEach(() => {
    window.AudioContext = originalAudioContext;
    soundFx.setSoundEnabled(false);
    localStorage.clear();
  });

  it('defaults soundEnabled to false and does not initialize AudioContext while muted', () => {
    const audioCtorSpy = vi.fn();
    window.AudioContext = audioCtorSpy;

    const freshEngine = new soundFx.constructor();
    expect(freshEngine.soundEnabled).toBe(false);
    expect(soundFx.soundEnabled).toBe(false);

    soundFx.playClick();
    soundFx.playCriticalAlert();
    soundFx.playWarningSiren();
    soundFx.playToggle();

    expect(audioCtorSpy).not.toHaveBeenCalled();
  });

  it('toggles sound preference and persists opt-in state to localStorage', () => {
    const enabled = soundFx.toggleSound();
    expect(enabled).toBe(true);
    expect(localStorage.getItem('zelqora_audio_enabled')).toBe('true');
    expect(localStorage.getItem('zelqora_audio_muted')).toBe('false');

    const muted = soundFx.toggleSound();
    expect(muted).toBe(false);
    expect(localStorage.getItem('zelqora_audio_enabled')).toBe('false');
    expect(localStorage.getItem('zelqora_audio_muted')).toBe('true');
  });

  it('has sounds off by default, and turns them on and off in the More menu', () => {
    render(
      <Header
        user={null}
        onOpenSecurityModal={vi.fn()}
        onOpenTerminalModal={vi.fn()}
        onOpenDocsModal={vi.fn()}
        onOpenSplashTour={vi.fn()}
        onOpenAuthModal={vi.fn()}
        onLogout={vi.fn()}
        searchQuery=""
        onSearchChange={vi.fn()}
      />
    );

    const choose = (name) => {
      fireEvent.click(screen.getByRole('button', { name: 'More tools' }));
      fireEvent.click(screen.getByRole('menuitem', { name }));
    };
    expect(soundFx.soundEnabled).toBe(false);
    choose('Turn sounds on');
    expect(soundFx.soundEnabled).toBe(true);
    choose('Turn sounds off');
    expect(soundFx.soundEnabled).toBe(false);
  });
});

describe('migrated modals accessible dialog behavior', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/security-audit') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              security_score: 100,
              security_grade: 'A+',
              total_findings: 0,
              critical_vulnerabilities: 0,
              high_risks: 0,
              medium_risks: 0,
              findings: [],
            }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({}),
      });
    });
  });

  it.each([
    ['SecurityAuditModal', (onClose) => <SecurityAuditModal clusterCount={1} onClose={onClose} />, /100 \/ 100/i],
    ['DocsModal', (onClose) => <DocsModal onClose={onClose} />, /^Setup guide$/],
    ['SplashScreenModal', (onClose) => <SplashScreenModal onClose={onClose} onOpenDocs={vi.fn()} />, /Welcome to ZELQORA/i],
  ])('%s renders role="dialog", aria-modal="true", and dismisses on Escape', async (_name, renderModal, readyText) => {
    const onClose = vi.fn();
    render(renderModal(onClose));

    await waitFor(() => {
      expect(screen.getByText(readyText)).toBeInTheDocument();
    });

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('shows no score when the security checks could not be loaded, and loads them on request', async () => {
    const working = apiFetch.getMockImplementation();
    apiFetch.mockResolvedValue({ ok: false, status: 500, json: () => Promise.resolve({ detail: 'Internal Server Error' }) });
    render(<SecurityAuditModal clusterCount={1} onClose={vi.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the security checks');
    expect(screen.queryByText(/100|A\+/)).toBeNull();
    apiFetch.mockImplementation(working);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText(/100 \/ 100/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows no security score without a cluster', async () => {
    render(<SecurityAuditModal clusterCount={0} onClose={vi.fn()} />);
    expect(await screen.findByText('No cluster is connected, so nothing was checked yet.')).toBeInTheDocument();
    expect(screen.queryByText(/100/)).toBeNull();
  });
});
