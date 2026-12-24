// Shrinks audio and video in the browser before upload: keeps only the sound, as a small
// mono MP3 (about 14 MB per hour). Faster uploads, less storage, and longer files fit the
// 50 MB limit. The timeline is unchanged, so timestamps still match the original.

const MEDIA = /\.(mp3|wav|m4a|ogg|webm|flac|aac|opus|mp4|mov|mkv|avi|m4v)$/i
const RATE = 16000 // speech recognition works at 16 kHz
const KBPS = 32

export function canCompress(file) {
  return MEDIA.test(file.name) &&
    file.size > 3 * 1024 * 1024 &&        // small files are not worth it
    file.size < 400 * 1024 * 1024 &&      // very large files could run out of memory
    !!(window.OfflineAudioContext || window.webkitOfflineAudioContext) &&
    typeof Worker !== 'undefined'
}

// Returns a smaller MP3 File, or null if it would not be smaller. Throws if the browser
// cannot read the file (then the original is uploaded instead).
export async function compressToMp3(file, onProgress) {
  const data = await file.arrayBuffer()
  onProgress?.(0.05)
  const Ctx = window.OfflineAudioContext || window.webkitOfflineAudioContext
  const ctx = new Ctx(1, RATE, RATE)
  // Decoding also converts to the context's 16 kHz sample rate.
  const audio = await new Promise((resolve, reject) => {
    const p = ctx.decodeAudioData(data, resolve, reject)
    if (p && p.then) p.then(resolve, reject)
  })
  onProgress?.(0.3)
  const len = audio.length
  const chans = Array.from({ length: audio.numberOfChannels }, (_, c) => audio.getChannelData(c))
  const pcm = new Int16Array(len)
  for (let i = 0; i < len; i++) {
    let v = 0
    for (const ch of chans) v += ch[i]
    v /= chans.length
    pcm[i] = v < 0 ? Math.max(-1, v) * 0x8000 : Math.min(1, v) * 0x7fff
  }
  const blob = await new Promise((resolve, reject) => {
    const w = new Worker(new URL('./mp3worker.js', import.meta.url), { type: 'module' })
    w.onmessage = (e) => {
      if (e.data.progress != null) onProgress?.(0.3 + e.data.progress * 0.7)
      if (e.data.done) { w.terminate(); resolve(e.data.done) }
      if (e.data.error) { w.terminate(); reject(new Error(e.data.error)) }
    }
    w.onerror = (e) => { w.terminate(); reject(e) }
    w.postMessage({ samples: pcm, sampleRate: RATE, kbps: KBPS }, [pcm.buffer])
  })
  onProgress?.(1)
  if (blob.size >= file.size * 0.9) return null
  const base = file.name.replace(/\.[^.]+$/, '')
  return new File([blob], `${base}.mp3`, { type: 'audio/mpeg' })
}
