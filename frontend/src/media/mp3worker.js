// Runs in a background thread: turns raw audio samples into a small MP3.
import { Mp3Encoder } from '@breezystack/lamejs'

self.onmessage = (e) => {
  const { samples, sampleRate, kbps } = e.data // samples: Int16Array, mono
  try {
    const enc = new Mp3Encoder(1, sampleRate, kbps)
    const out = []
    const block = 1152 * 32
    let n = 0
    for (let i = 0; i < samples.length; i += block) {
      const buf = enc.encodeBuffer(samples.subarray(i, i + block))
      if (buf.length) out.push(new Uint8Array(buf))
      if (n++ % 40 === 0) self.postMessage({ progress: i / samples.length })
    }
    const end = enc.flush()
    if (end.length) out.push(new Uint8Array(end))
    self.postMessage({ done: new Blob(out, { type: 'audio/mpeg' }) })
  } catch (err) {
    self.postMessage({ error: String(err) })
  }
}
