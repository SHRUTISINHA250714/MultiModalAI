import React, { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorBox, useNotify, Warnings } from './Notices'
import { SourceChip } from './Player'

export default function Transcript({ session, config, reload }) {
  const notify = useNotify()
  const [lang, setLang] = useState(session.translated_langs[0] || '')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)
  const [editing, setEditing] = useState(null) // { id, text }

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

  const missing = lang ? rows.filter((r) => !r.translated).length : 0
  let lastItem = null

  return (
    <div className="panel">
      <h2>2 · Transcript and translation</h2>
      <p className="muted">The original text is never changed by translation. Click ▶ on a timestamp to hear that moment.</p>

      <div className="toolbar">
        <label>
          Show translation in
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            <option value="">— Original only —</option>
            {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
          </select>
        </label>
        {lang && (
          <button className="btn" onClick={translate} disabled={running || !rows.length || missing === 0}>
            {running ? <><span className="spinner" /> Translating…</> : missing === 0 && rows.length ? '✓ Translated' : `Translate ${missing} piece${missing === 1 ? '' : 's'}`}
          </button>
        )}
      </div>

      {job?.status === 'failed' && (
        <ErrorBox error={job.error} onRetry={async () => { try { await api(`/jobs/${job.id}/retry`, { method: 'POST' }); reload() } catch (e) { notify.error(e) } }} />
      )}
      {job?.status === 'done' && <Warnings items={job.warnings} />}

      {loading && !rows.length && <p className="muted">Loading…</p>}
      {!loading && !rows.length && <div className="empty">No text yet. Add content in step 1 and wait until it shows “Done”.</div>}

      <div className={`segments ${lang ? 'two-col' : ''}`}>
        {rows.map((r) => {
          const header = r.item_id !== lastItem ? <div className="seg-file" key={`h${r.id}`}>{r.filename} · {config.languages[r.language] || 'language unknown'}</div> : null
          lastItem = r.item_id
          return (
            <React.Fragment key={r.id}>
              {header}
              <div className="seg">
                <div className="seg-meta">
                  {(r.start_s != null || r.page) && <SourceChip itemId={r.item_id} start={r.start_s} label={r.start_s != null ? r.label.split(' @ ')[1] : `p. ${r.page}`} />}
                </div>
                <div className="seg-text">
                  {editing?.id === r.id ? (
                    <div className="seg-edit">
                      <textarea rows={3} value={editing.text} onChange={(e) => setEditing({ ...editing, text: e.target.value })} />
                      <button className="btn btn-small" onClick={saveEdit}>Save</button>
                      <button className="btn btn-small btn-light" onClick={() => setEditing(null)}>Cancel</button>
                    </div>
                  ) : (
                    <>
                      {r.text}
                      <button className="icon-btn seg-edit-btn" title="Edit this text" onClick={() => setEditing({ id: r.id, text: r.text })}>✎</button>
                    </>
                  )}
                </div>
                {lang && <div className="seg-trans">{r.translated || <span className="muted">Not translated yet</span>}</div>}
              </div>
            </React.Fragment>
          )
        })}
      </div>
    </div>
  )
}
