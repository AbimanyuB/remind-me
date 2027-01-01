/** The alarm sound while the app is open. It loops inside the audio engine, so a background
 * tab with slowed-down timers keeps ringing. */

let context: AudioContext | undefined;
let source: AudioBufferSourceNode | undefined;

// Browsers only allow sound after the user has touched the page.
const unlock = () => {
  context ??= new AudioContext();
  void context.resume();
};
addEventListener("pointerdown", unlock);
addEventListener("keydown", unlock);

export const soundBlocked = () => context?.state !== "running";

const LOOP_SECONDS = 3.6;
// An E major arpeggio: [start in seconds, frequency in Hz].
const NOTES = [
  [0, 659.26],
  [0.2, 830.61],
  [0.4, 987.77],
  [0.6, 1318.51],
] as const;
// Soft bell timbre: [multiple of the note, loudness, seconds to fade].
const PARTIALS = [
  [1, 1, 0.9],
  [2, 0.35, 0.5],
  [3, 0.12, 0.25],
] as const;

/** One loop of a rising bell chime. */
export function chime(sampleRate: number): Float32Array<ArrayBuffer> {
  const samples = new Float32Array(Math.round(sampleRate * LOOP_SECONDS));
  for (const [start, frequency] of NOTES) {
    const first = Math.round(start * sampleRate);
    for (let i = 0; i < samples.length; i++) {
      const t = i / sampleRate;
      let value = 0;
      for (const [multiple, loudness, fade] of PARTIALS)
        value += loudness * Math.exp(-t / fade) * Math.sin(2 * Math.PI * frequency * multiple * t);
      // A short attack avoids a click. Tails wrap around, so the loop has no seam.
      samples[(first + i) % samples.length]! += value * Math.min(1, t / 0.008);
    }
  }
  const peak = samples.reduce((max, sample) => Math.max(max, Math.abs(sample)), 0);
  return samples.map((sample) => (sample / peak) * 0.8);
}

function chimeBuffer({ sampleRate }: AudioContext): AudioBuffer {
  const samples = chime(sampleRate);
  const buffer = new AudioBuffer({ length: samples.length, sampleRate });
  buffer.copyToChannel(samples, 0);
  return buffer;
}

export function setRinging(on: boolean) {
  if (!on) {
    source?.stop();
    source = undefined;
  } else if (!source) {
    context ??= new AudioContext();
    source = new AudioBufferSourceNode(context, { buffer: chimeBuffer(context), loop: true });
    source.connect(context.destination);
    source.start();
    void context.resume();
  }
}
