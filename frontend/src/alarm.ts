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

/** Three short beeps, then a pause. */
function pattern({ sampleRate }: AudioContext): AudioBuffer {
  const buffer = new AudioBuffer({ length: sampleRate * 1.6, sampleRate });
  const samples = buffer.getChannelData(0);
  for (const start of [0, 0.22, 0.44]) {
    const length = 0.15 * sampleRate;
    for (let i = 0; i < length; i++) {
      const fade = Math.min(1, i / 200, (length - i) / 200);
      const wave = Math.sin((2 * Math.PI * 880 * i) / sampleRate);
      samples[Math.round(start * sampleRate) + i] = Math.tanh(wave * 3) * 0.6 * fade;
    }
  }
  return buffer;
}

export function setRinging(on: boolean) {
  if (!on) {
    source?.stop();
    source = undefined;
  } else if (!source) {
    context ??= new AudioContext();
    source = new AudioBufferSourceNode(context, { buffer: pattern(context), loop: true });
    source.connect(context.destination);
    source.start();
    void context.resume();
  }
}
