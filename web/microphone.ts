// The sound of the microphone, in the form that the speech models of the app want.

export const RATE = 16000; // samples per second
const PIECE = 1024; // samples, 64 ms

// Runs in the browser's thread for sound, which wants its code from an address.
const COLLECT = `registerProcessor("collect", class extends AudioWorkletProcessor {
  piece = new Int16Array(${PIECE});
  size = 0;
  process([[samples]]) {
    for (const sample of samples ?? []) {
      this.piece[this.size++] = Math.max(-1, Math.min(1, sample)) * 32767;
      if (this.size === ${PIECE}) {
        this.port.postMessage(this.piece.slice());
        this.size = 0;
      }
    }
    return true;
  }
});`;

/** Open it, and give its sound to `hear` as base64 until the returned function is called. */
export async function open(hear: (pcm: string) => void, lost: () => void): Promise<() => void> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  let context: AudioContext | undefined;
  const close = () => {
    for (const track of stream.getTracks()) track.stop();
    void context?.close();
  };
  try {
    context = new AudioContext({ sampleRate: RATE });
    const address = URL.createObjectURL(new Blob([COLLECT], { type: "text/javascript" }));
    await context.audioWorklet.addModule(address);
    URL.revokeObjectURL(address);
    const collect = new AudioWorkletNode(context, "collect");
    collect.port.onmessage = ({ data }: MessageEvent<Int16Array>) =>
      hear(btoa(String.fromCharCode(...new Uint8Array(data.buffer))));
    context.createMediaStreamSource(stream).connect(collect);
  } catch (error) {
    close();
    throw error;
  }
  for (const track of stream.getTracks()) track.onended = lost; // such as when it is unplugged
  return close;
}
