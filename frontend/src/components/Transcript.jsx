import React, { useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { Check, FileText, Languages, Loader2, Pencil, RotateCcw, Users, X } from 'lucide-react'
import { api } from '../api'
import { ErrorBox, useNotify, Warnings } from './Notices'
import { SourceChip } from './Player'
import { EmptyState } from './EmptyState'
import { EASE, fadeUp, stagger } from '../motion'

export default function Transcript({ session, config, reload }) {
  const notify = useNotify()
  const [lang, setLang] = useState(session.translated_langs[0] || '')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)
  const [editing, setEditing] = useState(null) // { id, text }
  const [speakerBusy, setSpeakerBusy] = useState('')

  const job = session.jobs.find((j) => j.type === 'translate' && j.params?.lang === lang)
  const running = job && ['queued', 'processing'].includes(job.status)
  const doneCount = session.items.filter((i) => i.status === 'done').length

  async function load() {
    setLoading(true)
    try {
      setRows(await api(`/sessions/${session.id}/segments?lang=${lang}`))
    } catch (e) {
      notify.error(e)
    } finally {
      setLoading(false)
    }
  }

  // Reload when the language changes, a file finishes, or a translation job finishes.
  useEffect(() => { load() }, [session.id, lang, doneCount, job?.status]) // eslint-disable-line

  async function translate() {
    try {
      await api(`/sessions/${session.id}/translate`, { method: 'POST', body: { lang } })
      reload()
    } catch (e) {
      notify.error(e)
    }
  }

  async function saveEdit() {
    try {
      const r = await api(`/segments/${editing.id}`, { method: 'PATCH', body: { text: editing.text } })
      setEditing(null)
      notify.ok(r.note || 'Saved')
      load()
    } catch (e) {
      notify.error(e)
    }
  }

  async function guessSpeakers(itemId, clear) {
    setSpeakerBusy(itemId)
    try {
      if (clear) await api(`/items/${itemId}/speakers`, { method: 'DELETE' })
      else {
        const r = await api(`/items/${itemId}/speakers`, { method: 'POST' })
        notify.warn(r.warnings)
        notify.ok(`Labelled ${r.result.labelled} lines: ${r.result.speakers.join(', ')}`)
      }
      load()
    } catch (e) {
      notify.error(e)
    } finally {
      setSpeakerBusy('')
    }
  }

  async function transcribeAgain(item, language) {
    const as = language === 'auto' ? 'detecting the language again' : `as ${config.languages[language]}`
    if (!window.confirm(`Transcribe "${item.filename}" again, ${as}?\n\nIts current transcript, edits, translations and speaker labels are replaced.`)) return
    try {
      await api(`/items/${item.item_id}/transcribe`, { method: 'POST', body: { language: language === 'auto' ? '' : language } })
      notify.ok('Transcribing again. The new text appears here when it is ready.')
      reload()
    } catch (e) {
      notify.error(e)
    }
  }

  const missing = lang ? rows.filter((r) => !r.translated).length : 0
  const pct = rows.length && lang ? Math.round(((rows.length - missing) / rows.length) * 100) : 0
  let lastItem = null

  return (
    <motion.div className="panel" variants={stagger(0.06)} initial="hidden" animate="show">
      <motion.div variants={fadeUp} className="panel-head">
        <span className="panel-kicker">Step 2</span>
        <h2>Transcript and translation</h2>
        <p className="muted">Translation never changes the original text. Click a timestamp to hear that moment.</p>
      </motion.div>

      <motion.div variants={fadeUp} className="toolbar card-lite">
        <Languages size={18} className="accent-ic" />
        <label>
          Show translation in
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            <option value="">Original only</option>
            {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
          </select>
        </label>
        {lang && (
          <button className="btn" onClick={translate} disabled={running || !rows.length || missing === 0}>
            {running ? <><Loader2 size={15} className="spin" /> Translating…</>
              : missing === 0 && rows.length ? <><Check size={15} /> Translated</>
                : `Translate ${missing} piece${missing === 1 ? '' : 's'}`}
          </button>
        )}
        {lang && rows.length > 0 && (
          <div className="mini-progress" title={`${pct}% translated`}>
            <div className="progress"><motion.i animate={{ width: `${pct}%` }} transition={{ duration: 0.6, ease: EASE }} /></div>
            <span className="muted small">{pct}%</span>
          </div>
        )}
      </motion.div>

      {job?.status === 'failed' && (
        <ErrorBox error={job.error} onRetry={async () => { try { await api(`/jobs/${job.id}/retry`, { method: 'POST' }); reload() } catch (e) { notify.error(e) } }} />
      )}
      {job?.status === 'done' && <Warnings items={job.warnings} />}

      {loading && !rows.length && <div className="skeletons">{[0, 1, 2].map((i) => <div key={i} className="skeleton" />)}</div>}
      {!loading && !rows.length && (
        <EmptyState mood="think" title="No text yet" text="Add content in step 1. When an item shows “Ready”, its transcript appears here." />
      )}

      <div className={`segments ${lang ? 'two-col' : ''}`}>
        {lang && rows.length > 0 && (
          <div className="seg seg-colhead"><div /><div>Original</div><div>{config.languages[lang]}</div></div>
        )}
        {rows.map((r, idx) => {
          const recording = r.kind === 'audio' || r.kind === 'video'
          const hasSpeakers = recording && rows.some((x) => x.item_id === r.item_id && x.speaker)
          const header = r.item_id !== lastItem
            ? (
              <div className="seg-file" key={`h${r.id}`}>
                <FileText size={14} /> {r.filename} <span className="muted">· {config.languages[r.language] || 'language unknown'}</span>
                {recording && (
                  <span className="seg-file-actions">
                    <button className="link" disabled={!!speakerBusy} onClick={() => guessSpeakers(r.item_id, false)}
                      title="The AI guesses who speaks each line from the words (not from the voices)">
                      {speakerBusy === r.item_id ? <Loader2 size={13} className="spin" /> : <Users size={13} />} {hasSpeakers ? 'Guess speakers again' : 'Guess speakers'}
                    </button>
                    {hasSpeakers && <button className="link" disabled={!!speakerBusy} onClick={() => guessSpeakers(r.item_id, true)}><X size={13} /> Clear</button>}
                    <label className="link redo" title="Wrong language or wrong letters (for example Hindi shown in Urdu script)? Transcribe this recording again.">
                      <RotateCcw size={13} />
                      <select value="" onChange={(e) => e.target.value && transcribeAgain(r, e.target.value)}>
                        <option value="">Transcribe again…</option>
                        <option value="auto">Detect language automatically</option>
                        {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>in {n}</option>)}
                      </select>
                    </label>
                  </span>
                )}
              </div>
            )
            : null
          lastItem = r.item_id
          return (
            <React.Fragment key={r.id}>
              {header}
              <motion.div className="seg" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.45, ease: EASE, delay: Math.min(idx, 12) * 0.03 }}>
                <div className="seg-meta">
                  {(r.start_s != null || r.page) && <SourceChip itemId={r.item_id} start={r.start_s} label={r.start_s != null ? r.label.split(' @ ')[1] : `p. ${r.page}`} />}
                </div>
                <div className="seg-text">
                  {editing?.id === r.id ? (
                    <div className="seg-edit">
                      <textarea rows={3} autoFocus value={editing.text} onChange={(e) => setEditing({ ...editing, text: e.target.value })} />
                      <div className="row-gap">
                        <button className="btn btn-small" onClick={saveEdit}><Check size={14} /> Save</button>
                        <button className="btn btn-small btn-light" onClick={() => setEditing(null)}>Cancel</button>
                      </div>
                    </div>
                  ) : (
                    <>
                      {r.speaker && <span className="speaker" style={{ '--hue': hue(r.speaker) }}>{r.speaker}</span>}
                      {r.text}
                      <button className="icon-btn seg-edit-btn" title="Edit this text" onClick={() => setEditing({ id: r.id, text: r.text })}><Pencil size={13} /></button>
                    </>
                  )}
                </div>
                {lang && <div className="seg-trans">{r.translated || <span className="muted">{running ? <span className="shimmer-text">Translating…</span> : 'Not translated yet'}</span>}</div>}
              </motion.div>
            </React.Fragment>
          )
        })}
      </div>
    </motion.div>
  )
}

// A stable colour for each speaker name.
function hue(name) {
  let h = 0
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) % 360
  return h
}
