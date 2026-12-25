// v4 item 16, part C: the sound engine. Muted means silent (no audio context at all), the choice is remembered, every
// sound starts and stops its tones, and a broken audio API never breaks the page.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { SciFiAudioEngine } from '../utils/audioFx';

class FakeParam {
  setValueAtTime = vi.fn();
  exponentialRampToValueAtTime = vi.fn();
  linearRampToValueAtTime = vi.fn();
}
class FakeNode {
  frequency = new FakeParam();
  gain = new FakeParam();
  connect = vi.fn();
  start = vi.fn();
  stop = vi.fn();
}
class FakeAudioContext {
  static created = 0;
  state = 'suspended';
  currentTime = 1;
  destination = {};
  oscillators = [];
  constructor() { FakeAudioContext.created += 1; }
  resume = vi.fn(async () => { this.state = 'running'; });
  createOscillator() { const n = new FakeNode(); this.oscillators.push(n); return n; }
  createGain() { return new FakeNode(); }
  // Noise, for the doors
  sampleRate = 100;
  sources = [];
  filters = [];
  createBuffer(channels, length) { const data = new Float32Array(length); return { getChannelData: () => data }; }
  createBufferSource() { const n = new FakeNode(); this.sources.push(n); return n; }
  createBiquadFilter() { const n = new FakeNode(); this.filters.push(n); return n; }
}

const SOUNDS = [
  'playClick', 'playOrbitPing', 'playSuccess', 'playHealSweep', 'playAiActivate', 'playWittyDevopsSound',
  'playExecutiveSound', 'playStandardSreSound', 'playIncidentAlarm', 'playCriticalAlert', 'playWarningSiren', 'playToggle',
  'playDoorsOpen',
];

describe('SciFiAudioEngine', () => {
  beforeEach(() => {
    localStorage.clear();
    FakeAudioContext.created = 0;
    vi.stubGlobal('AudioContext', FakeAudioContext);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('starts muted, and stays silent without creating an audio context', () => {
    const engine = new SciFiAudioEngine();
    expect(engine.soundEnabled).toBe(false);
    for (const sound of SOUNDS) engine[sound]();
    engine.playPersonaAlarm('executive');
    expect(FakeAudioContext.created).toBe(0);
  });

  it('remembers the choice, and an explicit mute wins over an older "enabled"', () => {
    const engine = new SciFiAudioEngine();
    expect(engine.toggleSound()).toBe(true);
    expect(localStorage.getItem('zelqora_audio_enabled')).toBe('true');
    expect(localStorage.getItem('zelqora_audio_muted')).toBe('false');
    expect(new SciFiAudioEngine().soundEnabled).toBe(true);

    localStorage.setItem('zelqora_audio_muted', 'true');
    expect(new SciFiAudioEngine().soundEnabled).toBe(false);

    expect(engine.setSoundEnabled(false)).toBe(false);
    expect(localStorage.getItem('zelqora_audio_muted')).toBe('true');
  });

  it.each(SOUNDS)('%s schedules tones that start and stop', (sound) => {
    const engine = new SciFiAudioEngine();
    engine.setSoundEnabled(true);
    engine[sound]();
    const ctx = engine.audioCtx;
    expect(ctx).toBeInstanceOf(FakeAudioContext);
    expect(ctx.oscillators.length).toBeGreaterThan(0);
    for (const osc of ctx.oscillators) {
      expect(osc.connect).toHaveBeenCalled();
      expect(osc.start).toHaveBeenCalled();
      expect(osc.stop).toHaveBeenCalled();
    }
  });

  it('plays the doors as tones and filtered noise, and stops all of it when the movement is skipped', () => {
    const engine = new SciFiAudioEngine();
    engine.setSoundEnabled(true);
    const stop = engine.playDoorsOpen();
    const { oscillators, sources, filters } = engine.audioCtx;
    expect(sources.length).toBe(filters.length);
    sources.forEach((source, i) => expect(source.connect).toHaveBeenCalledWith(filters[i]));
    const all = [...oscillators, ...sources];
    all.forEach((source) => expect(source.stop).toHaveBeenCalledTimes(1)); // its own end
    stop();
    all.forEach((source) => expect(source.stop).toHaveBeenCalledTimes(2));
    stop(); // nothing is left to stop
    all.forEach((source) => expect(source.stop).toHaveBeenCalledTimes(2));
  });

  it('hands the doors something to stop even when there is no sound', () => {
    const muted = new SciFiAudioEngine();
    expect(() => muted.playDoorsOpen()()).not.toThrow();
    expect(FakeAudioContext.created).toBe(0);
    vi.stubGlobal('AudioContext', undefined);
    const withoutApi = new SciFiAudioEngine();
    withoutApi.setSoundEnabled(true);
    expect(() => withoutApi.playDoorsOpen()()).not.toThrow();
  });

  it('resumes a suspended context and creates only one', () => {
    const engine = new SciFiAudioEngine();
    engine.setSoundEnabled(true);
    engine.playClick();
    engine.playSuccess();
    expect(FakeAudioContext.created).toBe(1);
    expect(engine.audioCtx.resume).toHaveBeenCalled();
  });

  it.each([
    ['devops_witty', 4],
    ['executive', null],
    ['standard', null],
    ['anything-else', null],
  ])('plays the %s alert sound', (persona, notes) => {
    const engine = new SciFiAudioEngine();
    engine.setSoundEnabled(true);
    const spies = {
      devops_witty: vi.spyOn(engine, 'playWittyDevopsSound'),
      executive: vi.spyOn(engine, 'playExecutiveSound'),
      standard: vi.spyOn(engine, 'playStandardSreSound'),
    };
    engine.playPersonaAlarm(persona);
    const expected = spies[persona] ? persona : 'standard';
    for (const [name, spy] of Object.entries(spies)) expect(spy).toHaveBeenCalledTimes(name === expected ? 1 : 0);
    if (notes) expect(engine.audioCtx.oscillators).toHaveLength(notes);
  });

  it('does nothing where the browser has no audio API', () => {
    vi.stubGlobal('AudioContext', undefined);
    const engine = new SciFiAudioEngine();
    engine.setSoundEnabled(true);
    for (const sound of SOUNDS) expect(() => engine[sound]()).not.toThrow();
    expect(engine.audioCtx).toBeNull();
  });

  it.each(SOUNDS)('%s contains an audio API failure', (sound) => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const engine = new SciFiAudioEngine();
    engine.setSoundEnabled(true);
    engine.initContext();
    engine.audioCtx.createOscillator = () => { throw new Error('audio device lost'); };
    expect(() => engine[sound]()).not.toThrow();
    expect(warn).toHaveBeenCalledWith('Audio FX error:', expect.any(Error));
  });

  it('keeps working when storage is unavailable', () => {
    vi.spyOn(window.Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('QuotaExceededError'); });
    const engine = new SciFiAudioEngine();
    expect(engine.setSoundEnabled(true)).toBe(true);
  });
});
