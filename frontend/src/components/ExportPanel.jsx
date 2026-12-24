import React, { useState } from 'react'
import { motion } from 'framer-motion'
import { Check, Download, FileText, FileType2, Languages, Lightbulb, Loader2, MessageSquareText, ScrollText } from 'lucide-react'
import { downloadFile } from '../api'
import { useNotify } from './Notices'
import { setEchoMood } from './Mascot'
import { fadeUp, spotlight, stagger } from '../motion'

const PARTS = [
  ['transcript', 'Original transcript', ScrollText],
  ['translation', 'Translated transcript', Languages],
  ['summary', 'Summary', Lightbulb],
  ['answers', 'Questions and answers', MessageSquareText],
]
const FORMATS = [
  ['docx', 'Word document', '.docx · headings, ready to share', FileType2],
  ['txt', 'Plain text', '.txt · works everywhere', FileText],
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
    setEchoMood('think')
    try {
      await downloadFile(`/sessions/${session.id}/export`, { format, lang, include }, `export.${format}`)
      notify.ok('Download started.')
      setEchoMood('happy', 2500)
    } catch (e) {
      notify.error(e)
      setEchoMood('idle')
    } finally {
      setBusy(false)
    }
  }

  return (
    <motion.div className="panel" variants={stagger(0.06)} initial="hidden" animate="show">
      <motion.div variants={fadeUp} className="panel-head">
        <span className="panel-kicker">Step 4</span>
        <h2>Export</h2>
        <p className="muted">Download your results. Generated audio can be downloaded from each answer in step 3.</p>
      </motion.div>

      <motion.h4 variants={fadeUp} className="sub">Format</motion.h4>
      <motion.div variants={fadeUp} className="choice-grid two">
        {FORMATS.map(([k, label, sub, I]) => (
          <button key={k} className={`choice spotlight ${format === k ? 'on' : ''}`} onMouseMove={spotlight} onClick={() => setFormat(k)}>
            <span className="tile-ic ic-violet"><I size={18} /></span>
            <span><b>{label}</b><small>{sub}</small></span>
            <span className="choice-check">{format === k && <Check size={14} />}</span>
          </button>
        ))}
      </motion.div>
      <motion.p variants={fadeUp} className="muted small">Need a PDF? Open the Word file and choose File → Save as → PDF.</motion.p>

      <motion.h4 variants={fadeUp} className="sub">Include</motion.h4>
      <motion.div variants={fadeUp} className="choice-grid">
        {PARTS.map(([k, label, I]) => (
          <button key={k} className={`choice ${include.includes(k) ? 'on' : ''}`} onClick={() => toggle(k)}>
            <span className="tile-ic ic-teal"><I size={17} /></span>
            <span><b>{label}</b></span>
            <span className="choice-check">{include.includes(k) && <Check size={14} />}</span>
          </button>
        ))}
      </motion.div>

      <motion.div variants={fadeUp} className="toolbar card-lite">
        <Languages size={18} className="accent-ic" />
        <label>
          Language for translations
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            <option value="">None</option>
            {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}{session.translated_langs.includes(c) ? ' (translated)' : ''}</option>)}
          </select>
        </label>
        <span className="muted small">Translate the transcript in step 2 first.</span>
      </motion.div>

      <motion.div variants={fadeUp}>
        <motion.button className="btn btn-big" onClick={go} disabled={busy || !include.length} whileTap={{ scale: 0.97 }}>
          {busy ? <><Loader2 size={18} className="spin" /> Preparing…</> : <><Download size={18} /> Download file</>}
        </motion.button>
      </motion.div>
    </motion.div>
  )
}
