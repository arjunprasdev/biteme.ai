const SAMPLE_RATE = 16_000;

/** Decode the browser's native recording (e.g. Opus/WebM or AAC/MP4) before upload. */
export async function toSpeechWav(recording: Blob): Promise<Blob> {
  // decodeAudioData resamples to the context rate, but preserves the input channel count.
  const decoder = new OfflineAudioContext(1, 1, SAMPLE_RATE);
  let audio: AudioBuffer;
  try {
    audio = await decoder.decodeAudioData(await recording.arrayBuffer());
  } catch {
    throw new Error("Couldn't read this recording. Record again or type your message.");
  }

  const channels = Array.from({ length: audio.numberOfChannels }, (_, i) => audio.getChannelData(i));
  const bytesPerSample = 2;
  const dataSize = audio.length * bytesPerSample;
  const buffer = new ArrayBuffer(44 + dataSize);
  const header = new DataView(buffer);
  const writeTag = (offset: number, tag: string) => {
    for (let i = 0; i < tag.length; i++) header.setUint8(offset + i, tag.charCodeAt(i));
  };
  writeTag(0, "RIFF");
  header.setUint32(4, 36 + dataSize, true);
  writeTag(8, "WAVE");
  writeTag(12, "fmt ");
  header.setUint32(16, 16, true); // PCM format chunk length
  header.setUint16(20, 1, true); // linear PCM
  header.setUint16(22, 1, true); // mono
  header.setUint32(24, SAMPLE_RATE, true);
  header.setUint32(28, SAMPLE_RATE * bytesPerSample, true);
  header.setUint16(32, bytesPerSample, true);
  header.setUint16(34, 16, true);
  writeTag(36, "data");
  header.setUint32(40, dataSize, true);

  for (let frame = 0; frame < audio.length; frame++) {
    let sample = 0;
    for (const channel of channels) sample += channel[frame];
    sample = Math.max(-1, Math.min(1, sample / channels.length));
    header.setInt16(44 + frame * bytesPerSample, Math.round(sample * (sample < 0 ? 32768 : 32767)), true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}
