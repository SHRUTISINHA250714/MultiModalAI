import React, { useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Camera, CheckCircle2, Clock, FileAudio, FileText, FileVideo, Image as ImageIcon, Loader2, Mic,
  MonitorSpeaker, Paperclip, PenLine, Plus, Square, Trash2, UploadCloud, XCircle,
} from 'lucide-react'
import { api, directUpload } from '../api'
import { ErrorBox, useNotify, Warnings } from './Notices'
import { setEchoMood } from './Mascot'
import { EASE, fadeUp, spotlight, stagger } from '../motion'

const ICONS = { audio: FileAudio, video: FileVideo, document: FileText, text: PenLine, image: ImageIcon }
const STATUS = {
  uploading: ['Uploading', Loader2], queued: ['Waiting', Clock], processing: ['Processing', Loader2],
  done: ['Ready', CheckCircle2], failed: ['Failed', XCircle],
}
const ACCEPT = '.mp3,.wav,.m4a,.ogg,.webm,.flac,.aac,.opus,.mp4,.mov,.mkv,.avi,.m4v,.pdf,.docx,.txt,.md,.csv,.png,.jpg,.jpeg,.webp'

const CONSENT = 'Before recording:\n\n• Make sure everyone being recorded knows and agrees.\n• Follow your local laws and the rules of the meeting platform.\n\nDo you have permission to record?'

const fmtSize = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`)

export default function AddContent({ session, config, reload }) {
  const notify = useNotify()
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState('')
  const [drag, setDrag] = useState(false)
  const [rec, setRec] = useState(null) // { kind, seconds, stop }
  const [progress, setProgress] = useState([]) // [{ name, size, pct, state }]
  const fileInput = useRef(null)

  async function upload(files, typed = '') {
    if (!files.length && !typed.trim()) return
    const big = files.find((f) => f.size > config.max_upload_mb * 1024 * 1024)
    if (big) {
      notify.error({ error: { message: `"${big.name}" is larger than ${config.max_upload_mb} MB.`, hint: 'Upload a shorter file.' } })
      return
    }
    setBusy(true)
    setEchoMood('think')
    let added = 0
    try {
      if (config.direct_upload && files.length) {
        // Cloud storage: each file goes straight from the browser to storage, with a progress bar.
        setProgress(files.map((f) => ({ name: f.name, size: f.size, pct: 0, state: 'waiting' })))
        const mark = (i, patch) => setProgress((p) => p.map((x, j) => (j === i ? { ...x, ...patch } : x)))
        for (let i = 0; i < files.length; i++) {
          mark(i, { state: 'uploading' })
          reload()
          try {
            await directUpload(session.id, files[i], (pct) => mark(i, { pct }))
            mark(i, { pct: 1, state: 'done' })
            added++
          } catch (e) {
            mark(i, { state: 'failed' })
            throw e
          }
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
      notify.ok(`Added ${added} item${added === 1 ? '' : 's'}. Processing has started.`)
      setEchoMood('happy', 2500)
    } catch (e) {
      notify.error(e)
      setEchoMood('idle')
    } finally {
      setBusy(false)
      reload()
      setTimeout(() => setProgress((p) => p.filter((x) => x.state === 'failed')), 1800)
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

  const onDrag = (on) => { setDrag(on); setEchoMood(on ? 'happy' : 'idle') }

  return (
    <motion.div className="panel" variants={stagger(0.06)} initial="hidden" animate="show">
      <motion.div variants={fadeUp} className="panel-head">
        <span className="panel-kicker">Step 1</span>
        <h2>Add your content</h2>
        <p className="muted">Upload files, record audio, take a screenshot or type text. One session can hold many items.</p>
      </motion.div>

      <motion.div variants={fadeUp}
        className={`dropzone spotlight ${drag ? 'dropzone-on' : ''}`}
        onMouseMove={spotlight}
        onDragOver={(e) => { e.preventDefault(); if (!drag) onDrag(true) }}
        onDragLeave={() => onDrag(false)}
        onDrop={(e) => { e.preventDefault(); onDrag(false); upload([...e.dataTransfer.files]) }}
        onClick={() => fileInput.current.click()}
        role="button" tabIndex={0} onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && fileInput.current.click()}
      >
        <motion.div className="dropzone-icon" animate={drag ? { y: -6, scale: 1.08 } : { y: [0, -5, 0] }}
          transition={drag ? { duration: 0.3 } : { duration: 2.6, repeat: Infinity, ease: 'easeInOut' }}>
          <UploadCloud size={30} />
        </motion.div>
        <b>{drag ? 'Drop to add them' : 'Drop files here, or click to choose'}</b>
        <span className="muted">Audio · Video · PDF, DOCX, TXT · PNG, JPG, up to {config.max_upload_mb} MB each</span>
        <div className="file-types">
          {[FileAudio, FileVideo, FileText, ImageIcon].map((I, i) => <span key={i}><I size={15} /></span>)}
        </div>
        <input ref={fileInput} type="file" multiple hidden accept={ACCEPT}
          onChange={(e) => { upload([...e.target.files]); e.target.value = '' }} />
      </motion.div>

      <AnimatePresence>
        {progress.length > 0 && (
          <motion.div className="uploads" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }}>
            {progress.map((p, i) => (
              <div key={i} className={`upload upload-${p.state}`}>
                <div className="upload-top">
                  <span className="upload-name">{p.name}</span>
                  <span className="muted small">
                    {p.state === 'failed' ? 'Failed' : p.state === 'done' ? 'Uploaded' : p.state === 'waiting' ? 'Waiting' : `${Math.round(p.pct * 100)}% of ${fmtSize(p.size)}`}
                  </span>
                </div>
                <div className="progress"><motion.i animate={{ width: `${Math.round(p.pct * 100)}%` }} transition={{ duration: 0.3, ease: EASE }} /></div>
              </div>
            ))}
          </motion.div>
        )}
      </AnimatePresence>

      <motion.div variants={fadeUp} className="input-buttons">
        {rec ? (
          <button className="btn btn-danger" onClick={rec.stop}>
            <span className="rec-dot" /><Square size={14} fill="currentColor" /> Stop recording ({Math.floor(rec.seconds / 60)}:{String(rec.seconds % 60).padStart(2, '0')})
          </button>
        ) : (
          <>
            <button className="tile-btn" onClick={() => startRecording('mic')} disabled={!!busy}>
              <span className="tile-ic ic-violet"><Mic size={18} /></span><span><b>Record microphone</b><small>Talk or capture a room</small></span>
            </button>
            <button className="tile-btn" onClick={() => startRecording('tab')} disabled={!!busy}>
              <span className="tile-ic ic-teal"><MonitorSpeaker size={18} /></span><span><b>Record a tab's audio</b><small>Meetings, lectures, videos</small></span>
            </button>
            <button className="tile-btn" onClick={screenshot} disabled={!!busy}>
              <span className="tile-ic ic-pink"><Camera size={18} /></span><span><b>Take a screenshot</b><small>Read text from the screen</small></span>
            </button>
          </>
        )}
      </motion.div>

      <motion.div variants={fadeUp} className="textentry">
        <textarea rows={3} placeholder="…or paste or type text here" value={text} onChange={(e) => setText(e.target.value)} />
        <button className="btn" disabled={!!busy || !text.trim()} onClick={() => upload([], text)}><Plus size={16} /> Add text</button>
      </motion.div>

      {busy && !progress.length && <p className="muted working"><Loader2 size={15} className="spin" /> Uploading…</p>}

      {session.items.length > 0 && (
        <motion.div variants={fadeUp} className="items">
          <div className="items-head"><b>In this session</b><span className="muted small">{session.items.length} item{session.items.length === 1 ? '' : 's'}</span></div>
          <AnimatePresence initial={false}>
            {session.items.map((it) => <ItemRow key={it.id} item={it} config={config} reload={reload} />)}
          </AnimatePresence>
        </motion.div>
      )}
    </motion.div>
  )
}

function ItemRow({ item, config, reload }) {
  const notify = useNotify()
  const act = async (fn) => { try { await fn(); reload() } catch (e) { notify.error(e) } }
  const Icon = ICONS[item.kind] || Paperclip
  const [label, SIcon] = STATUS[item.status] || [item.status, Clock]
  const spinning = ['processing', 'uploading'].includes(item.status)

  return (
    <motion.div layout className={`item item-${item.status}`}
      initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: -20, height: 0, marginTop: 0 }}
      transition={{ duration: 0.4, ease: EASE }}>
      <div className="item-main">
        <span className={`item-icon kind-${item.kind}`}><Icon size={18} /></span>
        <div className="item-name">
          <b>{item.filename}</b>
          <span className="muted">
            {item.kind}{item.status === 'done' ? ` · ${item.segments} piece${item.segments === 1 ? '' : 's'} of text` : ''}
          </span>
        </div>
        {item.status === 'done' && (
          <label className="item-lang" title="Language of this content. Correct it if detection was wrong.">
            <select value={item.language || ''} onChange={(e) => act(() => api(`/items/${item.id}`, { method: 'PATCH', body: { language: e.target.value } }))}>
              <option value="">Unknown language</option>
              {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
            </select>
          </label>
        )}
        <span className={`badge badge-${item.status}`}>
          <SIcon size={13} className={spinning ? 'spin' : ''} /> {label}
        </span>
        <button className="icon-btn" title="Remove" onClick={() => window.confirm(`Remove "${item.filename}" and its text?`) && act(() => api(`/items/${item.id}`, { method: 'DELETE' }))}><Trash2 size={16} /></button>
      </div>
      {spinning && <div className="item-shimmer" />}
      <Warnings items={item.warnings} />
      {item.status === 'failed' && (
        <ErrorBox error={item.error} onRetry={item.job_id ? () => act(() => api(`/jobs/${item.job_id}/retry`, { method: 'POST' })) : null} />
      )}
    </motion.div>
  )
}
