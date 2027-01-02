import { microphoneWish } from "./device-microphone";
import { loudness } from "./microphone";
import { addPhoneWorklet, createResampler, MIC_RATE, packPcm16le } from "./phone-audio";

export type Ear = {
  /** How loud it is right now, 0 to 1. */
  level: () => number;
  stop: () => void;
};

/** Hear this device's microphone outside a talk, for Settings > Voice (#3638). Call it from a press, which the browser
 * wants before it gives sound. `onSound` gets what the microphone hears: 16 bits, mono, 16000 a second. */
export async function listen(onSound?: (sound: Uint8Array<ArrayBuffer>) => void): Promise<Ear> {
  const ctx = new AudioContext();
  void ctx.resume().catch(() => undefined);
  let stream: MediaStream | null = null;
  const stop = () => {
    stream?.getTracks().forEach((track) => track.stop());
    if (ctx.state !== "closed") void ctx.close().catch(() => undefined);
  };
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: microphoneWish() });
    const source = ctx.createMediaStreamSource(stream);
    const ear = ctx.createAnalyser();
    const samples = new Float32Array((ear.fftSize = 1024));
    source.connect(ear);
    if (onSound) {
      await addPhoneWorklet(ctx);
      const node = new AudioWorkletNode(ctx, "phone-audio");
      const resampler = createResampler(ctx.sampleRate, MIC_RATE);
      node.port.onmessage = ({ data }: MessageEvent<{ type: string; pcm?: ArrayBuffer }>) => {
        if (data.type === "mic" && data.pcm) onSound(packPcm16le(resampler.push(new Float32Array(data.pcm))));
      };
      source.connect(node);
      node.connect(ctx.destination); // it plays silence, and a browser runs only what plays
    }
    return {
      stop,
      level: () => {
        ear.getFloatTimeDomainData(samples);
        return loudness(samples);
      },
    };
  } catch (error) {
    stop();
    throw error;
  }
}
