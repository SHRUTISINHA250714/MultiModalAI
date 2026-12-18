import React, { useEffect, useState } from 'react'
import { api, mediaUrl } from '../api'
import { useNotify, Warnings } from './Notices'
import { SourceChip } from './Player'

function LangSelect({ value, onChange, config, allowEmpty }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {allowEmpty && <option value="">{allowEmpty}</option>}
      {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
    </select>
  )
}

// Renders "## Heading" and "- bullet" lines from the AI's summaries.
function SimpleMarkdown({ text }) {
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
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState('') // which action is running
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [summary, setSummary] = useState(session.summary || '')

  const hasContent = session.items.some((i) => i.status === 'done')

  async function run(name, fn) {
    setBusy(name)
    try {
      const out = await fn()
      notify.warn(out?.warnings)
      return out?.result
    } catch (e) {
      notify.error(e)
    } finally {
      setBusy('')
    }
  }

  const search = (e) => {
    e.preventDefault()
    if (query.trim()) run('search', () => api(`/sessions/${session.id}/search?q=${encodeURIComponent(query)}`)).then((r) => r && setResults(r))
  }
  const summarize = () => run('summary', () => api(`/sessions/${session.id}/summary`, { method: 'POST', body: { lang } })).then((r) => r && setSummary(r))
  const findQuestions = () => run('questions', () => api(`/sessions/${session.id}/questions/extract`, { method: 'POST' })).then(reload)
  const ask = (e) => {
    e?.preventDefault()
    if (!question.trim()) return
    run('ask', () => api(`/sessions/${session.id}/answers`, { method: 'POST', body: { question, lang, mode } })).then((r) => {
      if (r) { setQuestion(''); reload() }
    })
  }

  if (!hasContent) {
    return <div className="panel"><h2>3 · Ask AI</h2><div className="empty">Add content in step 1 first. When it shows “Done”, you can search it and ask questions here.</div></div>
  }

  return (
    <div className="panel">
      <h2>3 · Search, summarize and ask</h2>

      <form className="toolbar" onSubmit={search}>
        <input className="grow" placeholder="Search your content for a word, name or topic…" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button className="btn btn-light" disabled={busy === 'search'}>{busy === 'search' ? <span className="spinner" /> : '🔍'} Search</button>
      </form>
      {results && (
        <div className="results">
          {!results.length && <p className="muted">No matches.</p>}
          {results.map((r) => (
            <div key={r.segment_id} className="result">
              <SourceChip itemId={r.item_id} start={r.start} label={r.label} />
              <span className={`tag tag-${r.match}`}>{r.match === 'exact' ? 'exact match' : 'related'}</span>
              <p>{r.text}</p>
            </div>
          ))}
          <button className="link" onClick={() => setResults(null)}>Close results</button>
        </div>
      )}

      <div className="toolbar">
        <label>Answer language <LangSelect value={lang} onChange={setLang} config={config} /></label>
        <button className="btn btn-light" onClick={summarize} disabled={!!busy}>{busy === 'summary' ? <><span className="spinner" /> Summarizing…</> : '💡 Summarize key points'}</button>
        <button className="btn btn-light" onClick={findQuestions} disabled={!!busy}>{busy === 'questions' ? <><span className="spinner" /> Looking…</> : '❓ Find questions in content'}</button>
      </div>

      {summary && (
        <div className="card summary">
          <div className="card-head"><b>Summary</b><button className="link" onClick={() => setSummary('')}>Hide</button></div>
          <SimpleMarkdown text={summary} />
          <p className="ai-label">AI-generated. Check important details against the source.</p>
        </div>
      )}

      {session.questions.length > 0 && (
        <div className="questions">
          <span className="muted">Questions — click one to ask it:</span>
          {session.questions.map((q) => (
            <button key={q.id} className={`qchip ${q.origin}`} onClick={() => setQuestion(q.text)}>{q.text}</button>
          ))}
        </div>
      )}

      <form className="ask" onSubmit={ask}>
        <textarea rows={2} placeholder="Ask a question about your content, e.g. “What is regression testing?”" value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask() } }} />
        <div className="ask-row">
          <div className="toggle">
            <button type="button" className={mode === 'source_only' ? 'on' : ''} onClick={() => setMode('source_only')}>Source only</button>
            <button type="button" className={mode === 'source_plus_general' ? 'on' : ''} onClick={() => setMode('source_plus_general')}>Source + general knowledge</button>
          </div>
          <button className="btn" disabled={busy === 'ask' || !question.trim()}>{busy === 'ask' ? <><span className="spinner" /> Thinking…</> : '✨ Get answer'}</button>
        </div>
      </form>

      {session.answers.map((a) => <AnswerCard key={a.id} answer={a} config={config} reload={reload} />)}
    </div>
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
    <div className="card answer">
      <div className="card-head">
        <b>Q: {answer.question}</b>
        <button className="icon-btn" title="Delete answer" onClick={() => window.confirm('Delete this answer?') && run('del', () => api(`/answers/${answer.id}`, { method: 'DELETE' }))}>🗑</button>
      </div>

      {answer.grounded
        ? <span className="tag tag-grounded">✓ From your content</span>
        : <span className="tag tag-notfound">Not found in your content</span>}

      <div className="answer-text">{renderText(text)}</div>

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
          <span className="tag tag-general">General knowledge — not from your content</span>
          <p>{general}</p>
        </div>
      )}

      <Warnings items={answer.warnings} />
      <p className="ai-label">AI-generated answer.</p>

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
            {busy === 'tr' ? <span className="spinner" /> : '🌐'} Translate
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
            {busy === 'audio' ? <><span className="spinner" /> Generating…</> : '🔊 Generate audio'}
          </button>
          <button className="btn btn-small btn-light" title="Free backup: uses your browser's built-in voice (cannot be downloaded)" onClick={browserSpeak}>🗣 Browser voice</button>
        </div>
      </div>

      {answer.audio.length > 0 && (
        <div className="audios">
          {answer.audio.map((f) => <AudioClip key={f.id} file={f} config={config} />)}
        </div>
      )}
    </div>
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
    <div className="audio">
      <span className="muted">{config.languages[file.lang] || file.lang} · {file.provider}{file.voice ? ` · ${file.voice}` : ''}</span>
      {url ? <audio controls src={url} /> : <span className="spinner" />}
      {url && <button className="btn btn-small btn-light" onClick={download}>⬇ Download</button>}
    </div>
  )
}
