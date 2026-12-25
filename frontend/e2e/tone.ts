// A short recording made on the spot, so the tests need no audio files in
// the repository. The same plucked tone as backend/scripts/smoke_test_api.py.

/** Plucked-sounding notes (three harmonics, decaying), one after another, as 16-bit mono WAV. */
export function toneWav(pitches: number[] = [57], noteSeconds = 1.0, rate = 22050): Buffer {
  const perNote = Math.round(noteSeconds * rate);
  const samples = new Int16Array(perNote * Math.max(pitches.length, 1)); // no pitches: silence
  pitches.forEach((pitch, n) => {
    const freq = 440 * 2 ** ((pitch - 69) / 12);
    for (let i = 0; i < perNote; i++) {
      const t = i / rate;
      const sample = Math.exp(-3 * t) * [1, 2, 3].reduce((sum, k) => sum + Math.sin(2 * Math.PI * k * freq * t) / k, 0);
      samples[n * perNote + i] = Math.round((0.4 * 32767 * sample) / 1.84);
    }
  });
  // A random value in the last two samples, too quiet to hear: every recording made is a new file,
  // so the API never answers with a tab it made before for the same file.
  const salt = crypto.getRandomValues(new Uint16Array(2));
  samples[samples.length - 2] = (salt[0] % 64) - 32;
  samples[samples.length - 1] = (salt[1] % 64) - 32;
  const data = Buffer.from(samples.buffer);
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + data.length, 4);
  header.write("WAVE", 8);
  header.write("fmt ", 12);
  header.writeUInt32LE(16, 16); // fmt chunk size
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(1, 22); // mono
  header.writeUInt32LE(rate, 24);
  header.writeUInt32LE(rate * 2, 28); // bytes per second
  header.writeUInt16LE(2, 32); // bytes per frame
  header.writeUInt16LE(16, 34); // bits per sample
  header.write("data", 36);
  header.writeUInt32LE(data.length, 40);
  return Buffer.concat([header, data]);
}
