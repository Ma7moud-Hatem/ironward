/**
 * Precision Web Audio tactile synthesizer for Ironward Oath Ceremony.
 *
 * Uses strict monophonic voice-gating: every new keystroke rapidly fades out
 * the previous voice over 6ms before starting the next impulse, guaranteeing
 * zero overlap, zero mud, and zero clipping even at high typing speeds.
 */

class TactileAudioEngine {
  private ctx: AudioContext | null = null;
  private activeNodes: Array<{ stop?: (when?: number) => void; gain?: GainNode }> = [];
  private lastTickAt = 0;
  private noiseBuffer: AudioBuffer | null = null;

  private ensureContext(): AudioContext | null {
    if (typeof window === "undefined") return null;
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return null;
    if (!this.ctx) {
      this.ctx = new AudioCtx();
      this.noiseBuffer = this.buildNoiseBuffer(this.ctx);
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  private buildNoiseBuffer(ctx: AudioContext): AudioBuffer {
    const len = Math.floor(ctx.sampleRate * 0.08);
    const buffer = ctx.createBuffer(1, len, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < len; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.16));
    }
    return buffer;
  }

  /** Immediately choke previous keystroke voice so rapid hits never stack or overlap. */
  private chokeActive(ctx: AudioContext): void {
    const now = ctx.currentTime;
    for (const node of this.activeNodes) {
      try {
        if (node.gain) {
          node.gain.gain.cancelScheduledValues(now);
          node.gain.gain.setTargetAtTime(0.0001, now, 0.0025);
        }
        if (node.stop) {
          node.stop(now + 0.012);
        }
      } catch (_) {}
    }
    this.activeNodes = [];
  }

  /**
   * Solemn mechanical detent click per valid keystroke.
   * Pitch rises subtly from 135Hz to 245Hz as the oath approaches 100%,
   * giving real physical tension like turning heavy steel tumblers.
   */
  public keystroke(progress: number, enabled = true): void {
    if (!enabled) return;
    const nowMs = performance.now();
    if (nowMs - this.lastTickAt < 28) return; // Gate ultra-rapid repeats
    this.lastTickAt = nowMs;

    const ctx = this.ensureContext();
    if (!ctx) return;
    this.chokeActive(ctx);

    const now = ctx.currentTime;
    const clamped = Math.max(0, Math.min(1, progress));

    // 1. Heavy metallic body thump (short triangle+sine strike)
    const osc = ctx.createOscillator();
    const bodyGain = ctx.createGain();
    const baseFreq = 138 + clamped * 112;
    osc.type = "triangle";
    osc.frequency.setValueAtTime(baseFreq * 1.45, now);
    osc.frequency.exponentialRampToValueAtTime(baseFreq, now + 0.022);
    osc.frequency.exponentialRampToValueAtTime(baseFreq * 0.62, now + 0.068);

    bodyGain.gain.setValueAtTime(0.0001, now);
    bodyGain.gain.linearRampToValueAtTime(0.16, now + 0.003);
    bodyGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.072);

    osc.connect(bodyGain);
    bodyGain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.078);

    // 2. Crisp dry click transient (bandpass-filtered micro burst)
    if (this.noiseBuffer) {
      const noise = ctx.createBufferSource();
      noise.buffer = this.noiseBuffer;
      const filter = ctx.createBiquadFilter();
      filter.type = "bandpass";
      filter.frequency.setValueAtTime(1600 + clamped * 900, now);
      filter.Q.setValueAtTime(2.6, now);

      const nGain = ctx.createGain();
      nGain.gain.setValueAtTime(0.0001, now);
      nGain.gain.linearRampToValueAtTime(0.11, now + 0.0015);
      nGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.028);

      noise.connect(filter);
      filter.connect(nGain);
      nGain.connect(ctx.destination);
      noise.start(now);
      noise.stop(now + 0.032);
      this.activeNodes.push({ stop: (t) => noise.stop(t), gain: nGain });
    }

    this.activeNodes.push({ stop: (t) => osc.stop(t), gain: bodyGain });
  }

  /** Dull, uncompromising low thud on wrong letter or blocked paste attempt. */
  public reject(enabled = true): void {
    if (!enabled) return;
    const ctx = this.ensureContext();
    if (!ctx) return;
    this.chokeActive(ctx);

    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(102, now);
    osc.frequency.exponentialRampToValueAtTime(52, now + 0.14);

    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.setValueAtTime(280, now);

    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.linearRampToValueAtTime(0.19, now + 0.006);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.16);

    osc.connect(filter);
    filter.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.17);
    this.activeNodes.push({ stop: (t) => osc.stop(t), gain });
  }

  /** Heavy vault bolt unlatch when oath reaches 100% match. */
  public oathReady(enabled = true): void {
    if (!enabled) return;
    const ctx = this.ensureContext();
    if (!ctx) return;
    this.chokeActive(ctx);

    const now = ctx.currentTime;
    const notes = [196, 293.66]; // Deep solemn fifth (G3 -> D4)
    notes.forEach((freq, idx) => {
      const start = now + idx * 0.075;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, start);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.linearRampToValueAtTime(0.12, start + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.34);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start);
      osc.stop(start + 0.36);
      this.activeNodes.push({ stop: (t) => osc.stop(t), gain });
    });
  }

  /** Solid hydraulic seal sound on Panic Lock or manual re-lock. */
  public lockSeal(enabled = true): void {
    if (!enabled) return;
    const ctx = this.ensureContext();
    if (!ctx) return;
    this.chokeActive(ctx);

    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(170, now);
    osc.frequency.exponentialRampToValueAtTime(60, now + 0.18);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.linearRampToValueAtTime(0.2, now + 0.005);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.22);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.24);
  }
}

export const soundEngine = new TactileAudioEngine();
