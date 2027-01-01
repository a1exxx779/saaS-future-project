// Web Audio API Synthesizer for Sci-Fi / Futuristic Sound Effects

export type AlertPersona = 'devops_witty' | 'executive' | 'standard' | string;

type WindowWithWebkitAudio = Window & {
  webkitAudioContext?: typeof AudioContext;
};

function readInitialSoundPreference(): boolean {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return false;
    if (window.localStorage.getItem('zelqora_audio_muted') === 'true') return false;
    return window.localStorage.getItem('zelqora_audio_enabled') === 'true';
  } catch {
    return false;
  }
}

export class SciFiAudioEngine {
  public audioCtx: AudioContext | null = null;
  public soundEnabled: boolean = readInitialSoundPreference();

  public initContext(): void {
    if (!this.audioCtx && typeof window !== 'undefined') {
      const win = window as WindowWithWebkitAudio;
      const AudioCtx = window.AudioContext || win.webkitAudioContext;
      if (AudioCtx) {
        this.audioCtx = new AudioCtx();
      }
    }
    if (this.audioCtx && this.audioCtx.state === 'suspended') {
      void this.audioCtx.resume();
    }
  }

  public setSoundEnabled(enabled: boolean): boolean {
    this.soundEnabled = Boolean(enabled);
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        window.localStorage.setItem('zelqora_audio_enabled', this.soundEnabled ? 'true' : 'false');
        window.localStorage.setItem('zelqora_audio_muted', this.soundEnabled ? 'false' : 'true');
      }
    } catch {
      // Ignore storage errors in restricted environments
    }
    return this.soundEnabled;
  }

  public toggleSound(): boolean {
    return this.setSoundEnabled(!this.soundEnabled);
  }

  public playClick(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    if (!this.audioCtx) return;

    try {
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(800, this.audioCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(300, this.audioCtx.currentTime + 0.08);

      gain.gain.setValueAtTime(0.15, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.01, this.audioCtx.currentTime + 0.08);

      osc.connect(gain);
      gain.connect(this.audioCtx.destination);

      osc.start();
      osc.stop(this.audioCtx.currentTime + 0.08);
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playOrbitPing(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    if (!this.audioCtx) return;

    try {
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();

      osc.type = 'triangle';
      osc.frequency.setValueAtTime(520, this.audioCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(1040, this.audioCtx.currentTime + 0.15);

      gain.gain.setValueAtTime(0.2, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, this.audioCtx.currentTime + 0.25);

      osc.connect(gain);
      gain.connect(this.audioCtx.destination);

      osc.start();
      osc.stop(this.audioCtx.currentTime + 0.25);
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playSuccess(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    const ctx = this.audioCtx;
    if (!ctx) return;

    try {
      const now = ctx.currentTime;
      [587.33, 880].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + idx * 0.08);

        gain.gain.setValueAtTime(0.15, now + idx * 0.08);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.08 + 0.3);

        osc.connect(gain);
        gain.connect(ctx.destination);

        osc.start(now + idx * 0.08);
        osc.stop(now + idx * 0.08 + 0.3);
      });
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playHealSweep(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    if (!this.audioCtx) return;

    try {
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();

      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(200, this.audioCtx.currentTime);
      osc.frequency.linearRampToValueAtTime(1200, this.audioCtx.currentTime + 0.4);

      gain.gain.setValueAtTime(0.15, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.01, this.audioCtx.currentTime + 0.4);

      osc.connect(gain);
      gain.connect(this.audioCtx.destination);

      osc.start();
      osc.stop(this.audioCtx.currentTime + 0.4);
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playAiActivate(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    if (!this.audioCtx) return;

    try {
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(440, this.audioCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, this.audioCtx.currentTime + 0.2);

      gain.gain.setValueAtTime(0.18, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.01, this.audioCtx.currentTime + 0.3);

      osc.connect(gain);
      gain.connect(this.audioCtx.destination);

      osc.start();
      osc.stop(this.audioCtx.currentTime + 0.3);
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playWittyDevopsSound(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    const ctx = this.audioCtx;
    if (!ctx) return;

    try {
      const now = ctx.currentTime;
      const notes = [523.25, 659.25, 783.99, 1046.5];
      notes.forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + i * 0.08);

        gain.gain.setValueAtTime(0.12, now + i * 0.08);
        gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.08 + 0.35);

        osc.connect(gain);
        gain.connect(ctx.destination);

        osc.start(now + i * 0.08);
        osc.stop(now + i * 0.08 + 0.35);
      });
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playExecutiveSound(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    const ctx = this.audioCtx;
    if (!ctx) return;

    try {
      const now = ctx.currentTime;
      const freqs = [220, 329.63, 440, 554.37];
      freqs.forEach((freq) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now);

        gain.gain.setValueAtTime(0.1, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.9);

        osc.connect(gain);
        gain.connect(ctx.destination);

        osc.start(now);
        osc.stop(now + 0.9);
      });
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  public playStandardSreSound(): void {
    if (!this.soundEnabled) return;
    this.initContext();
    const ctx = this.audioCtx;
    if (!ctx) return;

    try {
      const now = ctx.currentTime;
      [660, 880].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(freq, now + idx * 0.14);

        gain.gain.setValueAtTime(0.18, now + idx * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.14 + 0.4);

        osc.connect(gain);
        gain.connect(ctx.destination);

        osc.start(now + idx * 0.14);
        osc.stop(now + idx * 0.14 + 0.4);
      });
    } catch (e) {
      console.warn('Audio FX error:', e);
    }
  }

  /** The doors of the sign-in screen: the lock, the seal, the steam, the doors rolling. Returns what stops it early. */
  public playDoorsOpen(): () => void {
    if (!this.soundEnabled) return () => {};
    this.initContext();
    const ctx = this.audioCtx;
    if (!ctx) return () => {};

    const playing: AudioScheduledSourceNode[] = [];
    const stop = () => playing.splice(0).forEach((source) => source.stop());
    try {
      const now = ctx.currentTime;
      // Swells from `start` to `peak`, then dies away until `end` (seconds).
      const send = (source: AudioScheduledSourceNode, filter: AudioNode | null, volume: number, start: number, peak: number, end: number) => {
        const gain = ctx.createGain();
        gain.gain.setValueAtTime(0.0001, now + start);
        gain.gain.exponentialRampToValueAtTime(volume, now + peak);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + end);
        if (filter) source.connect(filter);
        (filter || source).connect(gain);
        gain.connect(ctx.destination);
        source.start(now + start);
        source.stop(now + end);
        playing.push(source);
      };
      const tone = (from: number, to: number, volume: number, start: number, end: number) => {
        const osc = ctx.createOscillator();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(from, now + start);
        osc.frequency.exponentialRampToValueAtTime(to, now + end);
        send(osc, null, volume, start, start + 0.012, end);
      };
      const hiss = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate); // a second of noise, repeated
      const samples = hiss.getChannelData(0);
      for (let i = 0; i < samples.length; i += 1) samples[i] = Math.random() * 2 - 1;
      const noise = (type: BiquadFilterType, frequency: number, volume: number, start: number, peak: number, end: number) => {
        const source = ctx.createBufferSource();
        source.buffer = hiss;
        source.loop = true;
        const filter = ctx.createBiquadFilter();
        filter.type = type;
        filter.frequency.setValueAtTime(frequency, now + start);
        send(source, filter, volume, start, peak, end);
      };

      noise('bandpass', 900, 0.03, 0.12, 0.3, 0.64); // the lock turns
      tone(150, 46, 0.3, 0.6, 0.82); // and stops
      noise('highpass', 3200, 0.04, 0.7, 0.76, 1.15); // the seal lets go
      noise('highpass', 2400, 0.035, 0.6, 0.7, 1.75); // steam
      noise('bandpass', 1300, 0.05, 0.62, 0.74, 1.3);
      noise('lowpass', 150, 0.5, 0.82, 1.2, 1.85); // the doors roll
      tone(90, 34, 0.25, 1.7, 2.05); // and stop
    } catch (e) {
      stop();
      console.warn('Audio FX error:', e);
    }
    return stop;
  }

  public playPersonaAlarm(persona: AlertPersona): void {
    if (persona === 'devops_witty') {
      this.playWittyDevopsSound();
    } else if (persona === 'executive') {
      this.playExecutiveSound();
    } else {
      this.playStandardSreSound();
    }
  }

  public playIncidentAlarm(): void {
    this.playStandardSreSound();
  }

  public playCriticalAlert(): void {
    this.playStandardSreSound();
  }

  public playWarningSiren(): void {
    this.playStandardSreSound();
  }

  public playToggle(): void {
    this.playClick();
  }
}

export const soundFx = new SciFiAudioEngine();
