import React, { useRef, useState } from 'react'
import { api, directUpload } from '../api'
import { ErrorBox, useNotify, Warnings } from './Notices'

const ICONS = { audio: '🎙️', video: '🎬', document: '📄', text: '✏️', image: '🖼️' }
const STATUS = { uploading: 'Uploading…', queued: 'Waiting', processing: 'Processing…', done: 'Done', failed: 'Failed' }
const ACCEPT = '.mp3,.wav,.m4a,.ogg,.webm,.flac,.aac,.opus,.mp4,.mov,.mkv,.avi,.m4v,.pdf,.docx,.txt,.md,.csv,.png,.jpg,.jpeg,.webp'

const CONSENT = 'Before recording:\n\n• Make sure everyone being recorded knows and agrees.\n• Follow your local laws and the rules of the meeting platform.\n\nDo you have permission to record?'

export default function AddContent({ session, config, reload }) {
  const notify = useNotify()
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState('')
  const [drag, setDrag] = useState(false)
  const [rec, setRec] = useState(null) // { kind, seconds, stop }
  const fileInput = useRef(null)

  async function upload(files, typed = '') {
    if (!files.length && !typed.trim()) return
    const big = files.find((f) => f.size > config.max_upload_mb * 1024 * 1024)
    if (big) {
      notify.error({ error: { message: `"${big.name}" is larger than ${config.max_upload_mb} MB.`, hint: 'Upload a shorter file.' } })
      return
    }
    setBusy(true)
    let added = 0
    try {
      if (config.direct_upload) {
        // Cloud storage: each file goes straight from the browser to storage.
        for (const f of files) {
          setBusy(`Uploading ${f.name}…`)
          reload()
          await directUpload(session.id, f)
          added++
        }
        files = []
      }
      if (files.length || typed) {
        const form = new FormData()
        files.forEach((f) => form.append('files', f))
        if (typed) form.append('text', typed)
        await api(`/sessions/${session.id}/items`, { method: 'POST', form })
        added += files.length + (typed ? 1 : 0)
        setText('')
      }
      notify.ok(`Added ${added} item(s). Processing has started.`)
    } catch (e) {
      notify.error(e)
    } finally {
      setBusy(false)
      reload()
    }
  }

  // ---------- Recording (microphone, or a browser tab's audio) ----------
  async function startRecording(kind) {
    if (!window.confirm(CONSENT)) return
    let stream, display
    try {
      if (kind === 'mic') {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      } else {
        display = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true })
        const tracks = display.getAudioTracks()
        if (!tracks.length) {
          display.getTracks().forEach((t) => t.stop())
          notify.error({ error: { message: 'No audio was shared.', hint: 'Choose a Chrome tab and tick "Also share tab audio", then try again.' } })
          return
        }
        stream = new MediaStream(tracks)
      }
    } catch (e) {
      notify.error({ error: { message: 'Recording permission was not given.', hint: 'Allow microphone or screen sharing in your browser and try again.', detail: String(e) } })
      return
    }
    const chunks = []
    const recorder = new MediaRecorder(stream)
    recorder.ondataavailable = (ev) => ev.data.size && chunks.push(ev.data)
    const started = Date.now()
    const timer = setInterval(() => setRec((r) => r && { ...r, seconds: Math.round((Date.now() - started) / 1000) }), 1000)
    recorder.onstop = () => {
      clearInterval(timer)
      ;[...stream.getTracks(), ...(display ? display.getTracks() : [])].forEach((t) => t.stop())
      setRec(null)
      const blob = new Blob(chunks, { type: 'audio/webm' })
      if (blob.size < 1000) {
        notify.error({ error: { message: 'The recording is empty.', hint: 'Check that sound was playing or that your microphone works.' } })
        return
      }
      const name = `${kind === 'mic' ? 'Microphone' : 'Tab audio'} ${new Date().toLocaleString().replace(/[/:]/g, '-')}.webm`
      upload([new File([blob], name, { type: 'audio/webm' })])
    }
    // If the user clicks Chrome's own "Stop sharing" button
    stream.getTracks().forEach((t) => (t.onended = () => recorder.state !== 'inactive' && recorder.stop()))
    recorder.start(1000)
    setRec({ kind, seconds: 0, stop: () => recorder.stop() })
  }

  async function screenshot() {
    try {
      const display = await navigator.mediaDevices.getDisplayMedia({ video: true })
      const video = document.createElement('video')
      video.srcObject = display
      video.muted = true
      await video.play()
      await new Promise((r) => setTimeout(r, 400))
      const canvas = document.createElement('canvas')
      canvas.width = video.videoWidth
      canvas.height = video.videoHeight
      canvas.getContext('2d').drawImage(video, 0, 0)
      display.getTracks().forEach((t) => t.stop())
      canvas.toBlob((blob) => upload([new File([blob], `Screenshot ${new Date().toLocaleString().replace(/[/:]/g, '-')}.png`, { type: 'image/png' })]), 'image/png')
    } catch (e) {
      notify.error({ error: { message: 'Screenshot was cancelled or not allowed.', hint: 'Choose a screen, window or tab to capture.', detail: String(e) } })
    }
  }

  return (
    <div className="panel">
      <h2>1 · Add your content</h2>
      <p className="muted">Upload files, record audio, take a screenshot or type text. You can add several items to one session.</p>

      <div
        className={`dropzone ${drag ? 'dropzone-on' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); upload([...e.dataTransfer.files]) }}
        onClick={() => fileInput.current.click()}
      >
        <div className="dropzone-icon">⬆</div>
        <b>Drop files here or click to choose</b>
        <span className="muted">Audio · Video · PDF, DOCX, TXT · PNG, JPG — up to {config.max_upload_mb} MB each</span>
        <input ref={fileInput} type="file" multiple hidden accept={ACCEPT}
          onChange={(e) => { upload([...e.target.files]); e.target.value = '' }} />
      </div>

      <div className="input-buttons">
        {rec ? (
          <button className="btn btn-danger" onClick={rec.stop}>
            <span className="rec-dot" /> Stop recording ({Math.floor(rec.seconds / 60)}:{String(rec.seconds % 60).padStart(2, '0')})
          </button>
        ) : (
          <>
            <button className="btn btn-light" onClick={() => startRecording('mic')} disabled={busy}>🎙️ Record microphone</button>
            <button className="btn btn-light" onClick={() => startRecording('tab')} disabled={busy}>🖥️ Record a tab's audio</button>
            <button className="btn btn-light" onClick={screenshot} disabled={busy}>📸 Take screenshot</button>
          </>
        )}
      </div>

      <div className="textentry">
        <textarea rows={3} placeholder="…or paste or type text here" value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn" disabled={busy || !text.trim()} onClick={() => upload([], text)}>Add text</button>
      </div>

      {busy && <p className="muted"><span className="spinner" /> {typeof busy === 'string' ? busy : 'Uploading…'}</p>}

      {session.items.length > 0 && (
        <div className="items">
          {session.items.map((it) => <ItemRow key={it.id} item={it} config={config} reload={reload} />)}
        </div>
      )}
    </div>
  )
}

function ItemRow({ item, config, reload }) {
  const notify = useNotify()
  const act = async (fn) => { try { await fn(); reload() } catch (e) { notify.error(e) } }

  return (
    <div className={`item item-${item.status}`}>
      <div className="item-main">
        <span className="item-icon">{ICONS[item.kind] || '📎'}</span>
        <div className="item-name">
          <b>{item.filename}</b>
          <span className="muted">
            {item.kind}{item.status === 'done' ? ` · ${item.segments} piece${item.segments === 1 ? '' : 's'} of text` : ''}
          </span>
        </div>
        {item.status === 'done' && (
          <label className="item-lang" title="Language of this content. Correct it if detection was wrong.">
            Language
            <select value={item.language || ''} onChange={(e) => act(() => api(`/items/${item.id}`, { method: 'PATCH', body: { language: e.target.value } }))}>
              <option value="">Unknown</option>
              {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
            </select>
          </label>
        )}
        <span className={`badge badge-${item.status}`}>
          {item.status === 'processing' && <span className="spinner" />} {STATUS[item.status] || item.status}
        </span>
        <button className="icon-btn" title="Remove" onClick={() => window.confirm(`Remove "${item.filename}" and its text?`) && act(() => api(`/items/${item.id}`, { method: 'DELETE' }))}>🗑</button>
      </div>
      <Warnings items={item.warnings} />
      {item.status === 'failed' && (
        <ErrorBox error={item.error} onRetry={item.job_id ? () => act(() => api(`/jobs/${item.job_id}/retry`, { method: 'POST' })) : null} />
      )}
    </div>
  )
}
