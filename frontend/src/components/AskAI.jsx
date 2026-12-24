import React, { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  BookOpen, CheckCircle2, FolderOpen, Library, RefreshCw, Download, Globe2, HelpCircle, Languages, Lightbulb, Loader2, MessageCircleQuestion,
  Search, SendHorizontal, Sparkles, Trash2, Volume2, X,
} from 'lucide-react'
import { api, mediaUrl } from '../api'
import { useNotify, Warnings } from './Notices'
import { SourceChip } from './Player'
import { setEchoMood } from './Mascot'
import { EmptyState } from './EmptyState'
import { Waveform } from './Brand'
import { EASE, fadeUp, pop, spotlight, stagger } from '../motion'

function LangSelect({ value, onChange, config, allowEmpty }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {allowEmpty && <option value="">{allowEmpty}</option>}
      {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
    </select>
  )
}

// Renders "## Heading" and "- bullet" lines from the AI's summaries.
export function SimpleMarkdown({ text }) {
  return (
    <div className="md">
      {text.split('\n').map((ln, i) => {
        if (ln.startsWith('## ')) return <h4 key={i}>{ln.slice(3)}</h4>
        if (/^\s*[-*] /.test(ln)) return <li key={i}>{ln.replace(/^\s*[-*] /, '').replace(/\*\*/g, '')}</li>
        return ln.trim() ? <p key={i}>{ln.replace(/\*\*/g, '')}</p> : null
      })}
    </div>
  )
}

export default function AskAI({ session, config, reload }) {
  const notify = useNotify()
  const [lang, setLang] = useState('en')
  const [mode, setMode] = useState('source_only')
  const [scope, setScope] = useState('session')
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState('') // which action is running
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [summary, setSummary] = useState(session.summary || '')

  const hasContent = session.items.some((i) => i.status === 'done')

  async function run(name, fn) {
    setBusy(name)
    setEchoMood('think')
    try {
      const out = await fn()
      notify.warn(out?.warnings)
      notify.note(out?.notes)
      setEchoMood('happy', 2500)
      return out?.result
    } catch (e) {
      notify.error(e)
      setEchoMood('idle')
    } finally {
      setBusy('')
    }
  }

  const search = (e) => {
    e.preventDefault()
    if (query.trim()) run('search', () => api(`/sessions/${session.id}/search?q=${encodeURIComponent(query)}`)).then((r) => r && setResults(r))
  }
  const summarize = (fresh = false) => run('summary', () => api(`/sessions/${session.id}/summary`, { method: 'POST', body: { lang, fresh } })).then((r) => r && setSummary(r))
  const findQuestions = () => run('questions', () => api(`/sessions/${session.id}/questions/extract`, { method: 'POST' })).then(reload)
  const ask = (e) => {
    e?.preventDefault()
    if (!question.trim()) return
    run('ask', () => api(`/sessions/${session.id}/answers`, { method: 'POST', body: { question, lang, mode, scope } })).then((r) => {
      if (r) { setQuestion(''); reload() }
    })
  }

  if (!hasContent) {
    return (
      <div className="panel">
        <div className="panel-head"><span className="panel-kicker">Step 3</span><h2>Ask AI</h2></div>
        <EmptyState mood="think" title="Nothing to ask about yet" text="Add content in step 1. When it shows “Ready”, you can search it, summarize it and ask questions here." />
      </div>
    )
  }

  const MODES = [['source_only', 'Source only', BookOpen], ['source_plus_general', 'Source + general knowledge', Globe2]]
  const SCOPES = [['session', 'This session', FolderOpen], ['all', 'All sessions', Library]]

  return (
    <motion.div className="panel" variants={stagger(0.06)} initial="hidden" animate="show">
      <motion.div variants={fadeUp} className="panel-head">
        <span className="panel-kicker">Step 3</span>
        <h2>Search, summarize and ask</h2>
        <p className="muted">Answers cite the exact moment or page they came from. Click a citation to check it.</p>
      </motion.div>

      <motion.form variants={fadeUp} className="ask spotlight" onSubmit={ask} onMouseMove={spotlight}>
        <div className="ask-top">
          <Sparkles size={18} className="accent-ic" />
          <textarea rows={2} placeholder="Ask a question about your content, e.g. “What is regression testing?”" value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask() } }} />
        </div>
        <div className="ask-row">
          <div className="row-gap">
            <div className="toggle" title="Where the answer may come from">
              {MODES.map(([k, label, I]) => (
                <button key={k} type="button" className={mode === k ? 'on' : ''} onClick={() => setMode(k)}>
                  {mode === k && <motion.span layoutId="mode-pill" className="toggle-pill" transition={{ duration: 0.4, ease: EASE }} />}
                  <span className="toggle-label"><I size={14} /> {label}</span>
                </button>
              ))}
            </div>
            <div className="toggle" title="Which sessions to search">
              {SCOPES.map(([k, label, I]) => (
                <button key={k} type="button" className={scope === k ? 'on' : ''} onClick={() => setScope(k)}>
                  {scope === k && <motion.span layoutId="scope-pill" className="toggle-pill" transition={{ duration: 0.4, ease: EASE }} />}
                  <span className="toggle-label"><I size={14} /> {label}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="row-gap">
            <label className="inline-select" title="Answer language"><Languages size={15} /><LangSelect value={lang} onChange={setLang} config={config} /></label>
            <button className="btn" disabled={busy === 'ask' || !question.trim()}>
              {busy === 'ask' ? <><Loader2 size={16} className="spin" /> Thinking…</> : <>Get answer <SendHorizontal size={16} /></>}
            </button>
          </div>
        </div>
      </motion.form>

      {session.questions.length > 0 && (
        <motion.div variants={fadeUp} className="questions">
          <span className="muted small"><MessageCircleQuestion size={14} /> Questions found. Click one to ask it.</span>
          <div className="qchips">
            {session.questions.map((q, i) => (
              <motion.button key={q.id} className={`qchip ${q.origin}`} onClick={() => setQuestion(q.text)}
                initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.04, duration: 0.4, ease: EASE }}
                whileHover={{ y: -2 }}>{q.text}</motion.button>
            ))}
          </div>
        </motion.div>
      )}

      <motion.div variants={fadeUp} className="quick-actions">
        <button className="action-card spotlight" onMouseMove={spotlight} onClick={() => summarize()} disabled={!!busy}>
          <span className="tile-ic ic-amber">{busy === 'summary' ? <Loader2 size={18} className="spin" /> : <Lightbulb size={18} />}</span>
          <span><b>{busy === 'summary' ? 'Summarizing…' : 'Summarize key points'}</b><small>A short overview in your answer language</small></span>
        </button>
        <button className="action-card spotlight" onMouseMove={spotlight} onClick={findQuestions} disabled={!!busy}>
          <span className="tile-ic ic-teal">{busy === 'questions' ? <Loader2 size={18} className="spin" /> : <HelpCircle size={18} />}</span>
          <span><b>{busy === 'questions' ? 'Looking…' : 'Find questions in content'}</b><small>Questions asked in your recording or files</small></span>
        </button>
        <form className="action-card search-card" onSubmit={search}>
          <span className="tile-ic ic-violet">{busy === 'search' ? <Loader2 size={18} className="spin" /> : <Search size={18} />}</span>
          <input placeholder="Search for a word, name or topic…" value={query} onChange={(e) => setQuery(e.target.value)} />
        </form>
      </motion.div>

      <AnimatePresence>
        {results && (
          <motion.div className="card results" variants={pop} initial="hidden" animate="show" exit="exit">
            <div className="card-head"><b><Search size={15} /> {results.length} result{results.length === 1 ? '' : 's'} for “{query}”</b>
              <button className="icon-btn" onClick={() => setResults(null)} aria-label="Close results"><X size={16} /></button></div>
            {!results.length && <p className="muted">No matches.</p>}
            {results.map((r, i) => (
              <motion.div key={r.segment_id} className="result" initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * 0.04 }}>
                <SourceChip itemId={r.item_id} start={r.start} label={r.label} />
                <span className={`tag tag-${r.match}`}>{r.match === 'exact' ? 'exact match' : 'related'}</span>
                <p>{r.text}</p>
              </motion.div>
            ))}
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {summary && (
          <motion.div className="card summary" variants={pop} initial="hidden" animate="show" exit="exit">
            <div className="card-head"><b><Lightbulb size={16} /> Summary</b>
              <span className="row-gap">
                <button className="link" onClick={() => summarize(true)} disabled={!!busy} title="Ask the AI again"><RefreshCw size={13} /> Regenerate</button>
                <button className="icon-btn" onClick={() => setSummary('')} aria-label="Hide summary"><X size={16} /></button>
              </span></div>
            <SimpleMarkdown text={summary} />
            <p className="ai-label"><Sparkles size={12} /> AI-generated. Check important details against the source.</p>
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {busy === 'ask' && (
          <motion.div className="card answer thinking" variants={pop} initial="hidden" animate="show" exit="exit">
            <div className="card-head"><b className="question"><MessageCircleQuestion size={17} /> {question}</b></div>
            <div className="thinking-row"><Waveform bars={5} /> <span className="shimmer-text">Echo is reading your sources…</span></div>
            <div className="skeleton" /><div className="skeleton short" />
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence initial={false}>
        {session.answers.map((a) => <AnswerCard key={a.id} answer={a} config={config} reload={reload} />)}
      </AnimatePresence>
    </motion.div>
  )
}

function AnswerCard({ answer, config, reload }) {
  const notify = useNotify()
  const [view, setView] = useState(answer.lang)
  const [target, setTarget] = useState(answer.lang === 'en' ? 'hi' : 'en')
  const [provider, setProvider] = useState(config.tts_provider)
  const [voice, setVoice] = useState('')
  const [voices, setVoices] = useState([])
  const [busy, setBusy] = useState('')

  useEffect(() => {
    if (provider === 'elevenlabs') {
      api('/voices?provider=elevenlabs').then((r) => setVoices(r.result)).catch((e) => { notify.error(e); setVoices([]) })
    } else setVoices(config.gemini_voices.map((v) => ({ id: v, name: v })))
    setVoice('')
  }, [provider]) // eslint-disable-line

  const tr = answer.translations.find((t) => t.lang === view)
  const text = view === answer.lang ? answer.text : tr?.text
  const general = view === answer.lang ? answer.general_text : tr?.general_text
  const langs = [answer.lang, ...answer.translations.map((t) => t.lang)]

  async function run(name, fn) {
    setBusy(name)
    try {
      const out = await fn()
      notify.warn(out?.warnings)
      notify.note(out?.notes)
      reload()
      return true
    } catch (e) {
      notify.error(e)
    } finally {
      setBusy('')
    }
  }

  // Turn [1] markers into clickable source chips.
  const cite = (n) => answer.citations.find((c) => c.n === n)
  const renderText = (t) => (t || '').split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/)
    const c = m && cite(Number(m[1]))
    return c ? <SourceChip key={i} itemId={c.item_id} start={c.start} label={`[${c.n}]`} /> : part
  })

  function browserSpeak() {
    if (!('speechSynthesis' in window)) return notify.error({ error: { message: 'Your browser has no built-in voice.' } })
    const u = new SpeechSynthesisUtterance((text || '').replace(/\[\d+\]/g, '') + (general ? '. ' + general : ''))
    u.lang = view
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(u)
  }

  return (
    <motion.div layout className="card answer" variants={pop} initial="hidden" animate="show" exit="exit">
      <div className="card-head">
        <b className="question"><MessageCircleQuestion size={17} /> {answer.question}</b>
        <button className="icon-btn" title="Delete answer" onClick={() => window.confirm('Delete this answer?') && run('del', () => api(`/answers/${answer.id}`, { method: 'DELETE' }))}><Trash2 size={16} /></button>
      </div>

      <div className="row-gap">
        {answer.grounded
          ? <span className="tag tag-grounded"><CheckCircle2 size={13} /> From your content</span>
          : <span className="tag tag-notfound">Not found in your content</span>}
        {answer.scope === 'all' && <span className="tag tag-related"><Library size={13} /> Searched all sessions</span>}
      </div>

      <AnimatePresence mode="wait">
        <motion.div key={view} className="answer-text" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.35, ease: EASE }}>
          {renderText(text)}
        </motion.div>
      </AnimatePresence>

      {answer.citations.length > 0 && (
        <div className="citations">
          <span className="muted">Sources:</span>
          {answer.citations.map((c) => (
            <span key={c.n} title={c.text}><SourceChip itemId={c.item_id} start={c.start} label={`[${c.n}] ${c.label}`} /></span>
          ))}
        </div>
      )}

      {general && (
        <div className="general">
          <span className="tag tag-general"><Globe2 size={13} /> General knowledge, not from your content</span>
          <p>{general}</p>
        </div>
      )}

      <Warnings items={answer.warnings} />
      <p className="ai-label"><Sparkles size={12} /> AI-generated answer.</p>

      <div className="answer-actions">
        <div className="action-group">
          <span className="muted">Showing</span>
          <select value={view} onChange={(e) => setView(e.target.value)}>
            {langs.map((l) => <option key={l} value={l}>{config.languages[l] || l}</option>)}
          </select>
        </div>
        <div className="action-group">
          <span className="muted">Translate to</span>
          <LangSelect value={target} onChange={setTarget} config={config} />
          <button className="btn btn-small btn-light" disabled={!!busy}
            onClick={() => run('tr', () => api(`/answers/${answer.id}/translate`, { method: 'POST', body: { lang: target } })).then((ok) => ok && setView(target))}>
            {busy === 'tr' ? <Loader2 size={14} className="spin" /> : <Languages size={14} />} Translate
          </button>
        </div>
        <div className="action-group">
          <span className="muted">Voice</span>
          <select value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="gemini">Gemini</option>
            {config.elevenlabs && <option value="elevenlabs">ElevenLabs</option>}
          </select>
          <select value={voice} onChange={(e) => setVoice(e.target.value)}>
            <option value="">Default voice</option>
            {voices.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
          </select>
          <button className="btn btn-small" disabled={!!busy}
            onClick={() => run('audio', () => api(`/answers/${answer.id}/audio`, { method: 'POST', body: { lang: view, provider, voice } }))}>
            {busy === 'audio' ? <><Loader2 size={14} className="spin" /> Generating…</> : <><Volume2 size={14} /> Generate audio</>}
          </button>
          <button className="btn btn-small btn-light" title="Free backup: uses your browser's built-in voice (cannot be downloaded)" onClick={browserSpeak}><Volume2 size={14} /> Browser voice</button>
        </div>
      </div>

      {answer.audio.length > 0 && (
        <div className="audios">
          {answer.audio.map((f) => <AudioClip key={f.id} file={f} config={config} />)}
        </div>
      )}
    </motion.div>
  )
}

function AudioClip({ file, config }) {
  const notify = useNotify()
  const [url, setUrl] = useState('')
  useEffect(() => { mediaUrl(`/audio/${file.id}/url`).then(setUrl).catch((e) => notify.error(e)) }, [file.id]) // eslint-disable-line

  async function download() {
    try {
      const href = await mediaUrl(`/audio/${file.id}/url?download=true`)
      const a = document.createElement('a')
      a.href = href
      a.download = `answer-${file.id}.${file.ext}`
      a.click()
    } catch (e) { notify.error(e) }
  }

  return (
    <motion.div className="audio" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: EASE }}>
      <span className="muted">{config.languages[file.lang] || file.lang} · {file.provider}{file.voice ? ` · ${file.voice}` : ''}</span>
      {url ? <audio controls src={url} /> : <Loader2 size={16} className="spin" />}
      {url && <button className="btn btn-small btn-light" onClick={download}><Download size={14} /> Download</button>}
    </motion.div>
  )
}
