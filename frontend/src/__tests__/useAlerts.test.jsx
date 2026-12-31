// v4 item 16, part C: the alert toasts and sound tests.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({
  soundFx: {
    soundEnabled: true,
    playWarningSiren: vi.fn(), playHealSweep: vi.fn(), playOrbitPing: vi.fn(), playClick: vi.fn(), playSuccess: vi.fn(),
  },
}));

import { soundFx } from '../utils/audioFx';
import { useAlerts } from '../hooks/useAlerts';


describe('useAlerts', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('shows its own toast for 4 seconds when the page passes none', () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAlerts());
    act(() => result.current.triggerToast('Saved'));
    expect(result.current.alertToast).toEqual({ msg: 'Saved', type: 'info' });
    act(() => vi.advanceTimersByTime(3999));
    expect(result.current.alertToast).not.toBeNull();
    act(() => vi.advanceTimersByTime(1));
    expect(result.current.alertToast).toBeNull();
  });

  it('remembers the alert sound chosen earlier', () => {
    localStorage.setItem('zelqora_alert_persona', 'executive');
    const { result } = renderHook(() => useAlerts());
    expect(result.current.alertPersona).toBe('executive');
  });

  it.each([
    ['heal', 'playHealSweep'],
    ['orbit', 'playOrbitPing'],
    ['click', 'playClick'],
    ['success', 'playSuccess'],
  ])('plays the %s sound', async (sound, method) => {
    const toast = vi.fn();
    const { result } = renderHook(() => useAlerts(toast));
    await act(() => result.current.handleSoundTest(sound));
    expect(soundFx[method]).toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith('The sound was played.', 'info');
  });

  it('sounds the siren for 3 seconds', async () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAlerts(vi.fn()));
    await act(() => result.current.handleSoundTest('siren'));
    expect(soundFx.playWarningSiren).toHaveBeenCalled();
    expect(result.current.sirenActive).toBe(true);
    act(() => vi.advanceTimersByTime(3000));
    expect(result.current.sirenActive).toBe(false);
  });

  it('says where to turn sounds on when they are off, instead of claiming that one was played', async () => {
    const toast = vi.fn();
    soundFx.soundEnabled = false;
    try {
      const { result } = renderHook(() => useAlerts(toast));
      await act(() => result.current.handleSoundTest('click'));
    } finally {
      soundFx.soundEnabled = true;
    }
    expect(toast.mock.calls).toEqual([[expect.stringMatching(/^Sounds are off in this browser\. Turn them on in your account menu/), 'warning']]);
  });
});
