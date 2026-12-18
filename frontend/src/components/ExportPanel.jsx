import React, { useState } from 'react'
import { downloadFile } from '../api'
import { useNotify } from './Notices'

const PARTS = [
  ['transcript', 'Original transcript'],
  ['translation', 'Translated transcript'],
  ['summary', 'Summary'],
  ['answers', 'Questions and answers'],
]

export default function ExportPanel({ session, config }) {
  const notify = useNotify()
  const [format, setFormat] = useState('docx')
  const [lang, setLang] = useState(session.translated_langs[0] || '')
  const [include, setInclude] = useState(['transcript', 'translation', 'summary', 'answers'])
  const [busy, setBusy] = useState(false)

  const toggle = (k) => setInclude((s) => (s.includes(k) ? s.filter((x) => x !== k) : [...s, k]))

  async function go() {
    setBusy(true)
    try {
      await downloadFile(`/sessions/${session.id}/export`, { format, lang, include }, `export.${format}`)
      notify.ok('Download started.')
    } catch (e) {
      notify.error(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="panel">
      <h2>4 · Export</h2>
      <p className="muted">Download your results. Generated audio can be downloaded from each answer in step 3.</p>

      <div className="export-grid">
        <div>
          <h4>Format</h4>
          <label className="radio"><input type="radio" checked={format === 'docx'} onChange={() => setFormat('docx')} /> Word (.docx)</label>
          <label className="radio"><input type="radio" checked={format === 'txt'} onChange={() => setFormat('txt')} /> Plain text (.txt)</label>
          <p className="muted small">Need a PDF? Open the Word file and choose File → Save as → PDF.</p>
        </div>
        <div>
          <h4>Include</h4>
          {PARTS.map(([k, label]) => (
            <label key={k} className="radio"><input type="checkbox" checked={include.includes(k)} onChange={() => toggle(k)} /> {label}</label>
          ))}
        </div>
        <div>
          <h4>Language for translations</h4>
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            <option value="">— none —</option>
            {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}{session.translated_langs.includes(c) ? ' ✓' : ''}</option>)}
          </select>
          <p className="muted small">✓ = transcript already translated. Translate in step 2 first.</p>
        </div>
      </div>

      <button className="btn" onClick={go} disabled={busy || !include.length}>
        {busy ? <><span className="spinner" /> Preparing…</> : '⬇ Download file'}
      </button>
    </div>
  )
}
