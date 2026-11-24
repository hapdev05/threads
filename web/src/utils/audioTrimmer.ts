import JSZip from "jszip";

export interface AudioItem {
  id: string;
  file: File;
  name: string;
  size: number;
  duration: number; // in seconds
  startTime: number; // in seconds
  endTime: number; // in seconds
  peaks: number[]; // normalized 0..1
  audioBuffer: AudioBuffer | null;
  isDownloaded: boolean;
  status: "idle" | "decoding" | "ready" | "error";
  error?: string;
}

let sharedAudioCtx: AudioContext | null = null;

export function getAudioContext(): AudioContext {
  if (!sharedAudioCtx || sharedAudioCtx.state === "closed") {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    sharedAudioCtx = new AudioCtx();
  }
  if (sharedAudioCtx.state === "suspended") {
    void sharedAudioCtx.resume();
  }
  return sharedAudioCtx;
}

/**
 * Extract representative waveform peak points from AudioBuffer
 */
export function extractWaveformPeaks(buffer: AudioBuffer, samples = 100): number[] {
  const channelData = buffer.getChannelData(0);
  const totalLength = channelData.length;
  const blockSize = Math.max(1, Math.floor(totalLength / samples));
  const peaks: number[] = [];

  for (let i = 0; i < samples; i++) {
    const start = i * blockSize;
    let max = 0;
    // Step by 2 or 4 to speed up calculation without losing visible contour
    for (let j = 0; j < blockSize && start + j < totalLength; j += 4) {
      const val = Math.abs(channelData[start + j]);
      if (val > max) max = val;
    }
    peaks.push(max);
  }

  const maxVal = Math.max(...peaks, 0.01);
  return peaks.map((p) => Math.min(1, Math.max(0.04, p / maxVal)));
}

/**
 * Decode an uploaded audio file into an AudioBuffer & extract waveform
 */
export async function decodeAudioFile(file: File): Promise<{
  audioBuffer: AudioBuffer;
  duration: number;
  peaks: number[];
}> {
  const audioCtx = getAudioContext();
  const arrayBuffer = await file.arrayBuffer();
  // decodeAudioData consumes arrayBuffer, so use slice if needed, or arrayBuffer directly
  const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer);
  const duration = audioBuffer.duration;
  const peaks = extractWaveformPeaks(audioBuffer, 100);

  return {
    audioBuffer,
    duration,
    peaks,
  };
}

/**
 * Slices an AudioBuffer from startSec to endSec
 */
export function sliceAudioBuffer(
  buffer: AudioBuffer,
  startSec: number,
  endSec: number
): AudioBuffer {
  const audioCtx = getAudioContext();
  const sampleRate = buffer.sampleRate;
  const numChannels = buffer.numberOfChannels;

  const startOffset = Math.max(0, Math.floor(startSec * sampleRate));
  const endOffset = Math.min(buffer.length, Math.floor(endSec * sampleRate));
  const frameCount = Math.max(1, endOffset - startOffset);

  const slicedBuffer = audioCtx.createBuffer(numChannels, frameCount, sampleRate);
  for (let ch = 0; ch < numChannels; ch++) {
    const src = buffer.getChannelData(ch);
    const dst = slicedBuffer.getChannelData(ch);
    dst.set(src.subarray(startOffset, endOffset));
  }
  return slicedBuffer;
}

/**
 * Converts an AudioBuffer into standard 16-bit PCM WAV Blob
 */
export function audioBufferToWav(buffer: AudioBuffer): Blob {
  const numChannels = buffer.numberOfChannels;
  const sampleRate = buffer.sampleRate;
  const format = 1; // PCM
  const bitDepth = 16;
  const bytesPerSample = bitDepth / 8;
  const blockAlign = numChannels * bytesPerSample;

  const dataByteLength = buffer.length * blockAlign;
  const headerByteLength = 44;
  const totalLength = headerByteLength + dataByteLength;

  const arrayBuffer = new ArrayBuffer(totalLength);
  const view = new DataView(arrayBuffer);

  function writeString(offset: number, str: string) {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  }

  // RIFF Chunk Descriptor
  writeString(0, "RIFF");
  view.setUint32(4, 36 + dataByteLength, true);
  writeString(8, "WAVE");

  // fmt sub-chunk
  writeString(12, "fmt ");
  view.setUint32(16, 16, true); // SubChunk1Size (16 for PCM)
  view.setUint16(20, format, true); // AudioFormat
  view.setUint16(22, numChannels, true); // NumChannels
  view.setUint32(24, sampleRate, true); // SampleRate
  view.setUint32(28, sampleRate * blockAlign, true); // ByteRate
  view.setUint16(32, blockAlign, true); // BlockAlign
  view.setUint16(34, bitDepth, true); // BitsPerSample

  // data sub-chunk
  writeString(36, "data");
  view.setUint32(40, dataByteLength, true);

  // Interleave channel samples & write 16-bit PCM
  let offset = 44;
  const channels: Float32Array[] = [];
  for (let i = 0; i < numChannels; i++) {
    channels.push(buffer.getChannelData(i));
  }

  for (let i = 0; i < buffer.length; i++) {
    for (let ch = 0; ch < numChannels; ch++) {
      let sample = channels[ch][i];
      // Clamp between -1.0 and 1.0
      sample = Math.max(-1, Math.min(1, sample));
      // Scale to 16-bit signed integer (-32768 to 32767)
      const intSample = sample < 0 ? sample * 32768 : sample * 32767;
      view.setInt16(offset, intSample, true);
      offset += 2;
    }
  }

  return new Blob([arrayBuffer], { type: "audio/wav" });
}

/**
 * Trigger direct download in browser
 */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.style.display = "none";
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => {
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }, 1000);
}

/**
 * Format seconds to MM:SS.s
 */
export function formatTime(seconds: number): string {
  if (isNaN(seconds) || seconds < 0) return "00:00.0";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  const wholeSecs = Math.floor(secs);
  const millis = Math.floor((secs - wholeSecs) * 10);
  return `${String(mins).padStart(2, "0")}:${String(wholeSecs).padStart(2, "0")}.${millis}`;
}

/**
 * Detect silence at beginning and end of audio
 */
export function detectSilenceBounds(
  buffer: AudioBuffer,
  threshold = 0.02
): { start: number; end: number } {
  const channelData = buffer.getChannelData(0);
  const len = channelData.length;
  let startIdx = 0;
  let endIdx = len - 1;

  for (let i = 0; i < len; i += 32) {
    if (Math.abs(channelData[i]) > threshold) {
      startIdx = Math.max(0, i - 16);
      break;
    }
  }

  for (let i = len - 1; i >= 0; i -= 32) {
    if (Math.abs(channelData[i]) > threshold) {
      endIdx = Math.min(len - 1, i + 16);
      break;
    }
  }

  if (startIdx >= endIdx) {
    return { start: 0, end: buffer.duration };
  }

  const start = Math.max(0, startIdx / buffer.sampleRate);
  const end = Math.min(buffer.duration, endIdx / buffer.sampleRate);
  return { start: Number(start.toFixed(1)), end: Number(end.toFixed(1)) };
}

/**
 * Bundle all trimmed audio blobs into a single zip file and trigger download
 */
export async function downloadAllAsZip(
  items: { name: string; blob: Blob }[],
  zipFilename = "trimmed_audios.zip"
): Promise<void> {
  const zip = new JSZip();
  items.forEach((item, index) => {
    // Ensure unique filenames inside zip
    const dotIdx = item.name.lastIndexOf(".");
    const baseName = dotIdx !== -1 ? item.name.slice(0, dotIdx) : item.name;
    const safeName = `${baseName}_trimmed_${index + 1}.wav`;
    zip.file(safeName, item.blob);
  });

  const zipContent = await zip.generateAsync({ type: "blob" });
  downloadBlob(zipContent, zipFilename);
}
