import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { soundFx } from '../utils/audioFx';
import Header from '../components/Header';
import UpgradeModal from '../components/UpgradeModal';
import ScorecardModal from '../components/ScorecardModal';
import SecurityAuditModal from '../components/SecurityAuditModal';
import IncidentHistoryModal from '../components/IncidentHistoryModal';
import DocsModal from '../components/DocsModal';
import SplashScreenModal from '../components/SplashScreenModal';
import InteractiveDemoShowcase from '../components/InteractiveDemoShowcase';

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

  it('renders Header sound toggle muted by default with aria-pressed and toggles on click', () => {
    render(
      <Header
        user={null}
        clustersCount={0}
        onBackToOverview={vi.fn()}
        onOpenSecurityModal={vi.fn()}
        onOpenUpgradeModal={vi.fn()}
        onOpenTerminalModal={vi.fn()}
        onOpenDocsModal={vi.fn()}
        onOpenSplashTour={vi.fn()}
        onOpenGitOpsModal={vi.fn()}
        onOpenReportModal={vi.fn()}
        onOpenAuthModal={vi.fn()}
        onLogout={vi.fn()}
        searchQuery=""
        onSearchChange={vi.fn()}
      />
    );

    const toggleBtn = screen.getByRole('button', { name: /Enable Sci-Fi Audio FX/i });
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(toggleBtn);
    expect(soundFx.soundEnabled).toBe(true);
    expect(screen.getByRole('button', { name: /Mute Sci-Fi Audio FX/i })).toHaveAttribute('aria-pressed', 'true');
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
      if (url === '/api/v1/incidents') {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve([]),
        });
      }
      if (String(url).startsWith('/api/v1/scorecard/')) {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              cluster_id: 'c-1',
              cluster_name: 'c-1',
              uptime_percentage: '99.99%',
              sla_status: 'EXCEEDED',
              monthly_incidents_auto_detected: 0,
              incidents_resolved: 0,
              mean_time_to_detect_seconds: 2,
              mean_time_to_recover_minutes: 1,
              shareable_url: null,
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
    ['UpgradeModal', (onClose) => <UpgradeModal onClose={onClose} onUpgradeSuccess={vi.fn()} />, /Upgrade to ZELQORA/i],
    ['ScorecardModal', (onClose) => <ScorecardModal clusterId="c-1" onClose={onClose} />, /99\.99%/i],
    ['SecurityAuditModal', (onClose) => <SecurityAuditModal onClose={onClose} />, /100 \/ 100/i],
    ['IncidentHistoryModal', (onClose) => <IncidentHistoryModal onClose={onClose} />, /Zero Active Incidents/i],
    ['DocsModal', (onClose) => <DocsModal onClose={onClose} />, /ZELQORA Setup/i],
    ['SplashScreenModal', (onClose) => <SplashScreenModal onClose={onClose} onOpenDocs={vi.fn()} onOpenPresentation={vi.fn()} />, /Welcome to ZELQORA/i],
    ['InteractiveDemoShowcase', (onClose) => <InteractiveDemoShowcase onClose={onClose} />, /Interactive Feature Demo/i],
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

  it('falls back safely without crashing when API endpoints return non-2xx JSON error bodies', async () => {
    apiFetch.mockResolvedValue({
      ok: false,
      status: 500,
      json: () => Promise.resolve({ detail: 'Internal Server Error' }),
    });

    const { unmount: u1 } = render(<SecurityAuditModal onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByText(/100 \/ 100/i)).toBeInTheDocument();
    });
    u1();

    const { unmount: u2 } = render(<IncidentHistoryModal onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByText(/Zero Active Incidents/i)).toBeInTheDocument();
    });
    u2();

    const { unmount: u3 } = render(<ScorecardModal clusterId="prod-01" onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByText('PROD-01')).toBeInTheDocument();
    });
    u3();
  });
});
