import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api, getToken, setToken } from './api'
import { ErrorBox, NotifyProvider, StatusBanner, useNotify } from './components/Notices'
import { PlayerProvider } from './components/Player'
import AddContent from './components/AddContent'
import Transcript from './components/Transcript'
import AskAI from './components/AskAI'
import ExportPanel from './components/ExportPanel'

export default function App() {
  return (
    <NotifyProvider>
      <PlayerProvider>
        <Root />
      </PlayerProvider>
    </NotifyProvider>
  )
}

function Root() {
  const [config, setConfig] = useState(null)
  const [configError, setConfigError] = useState(null)
  const [authed, setAuthed] = useState(!!getToken())

  const loadConfig = useCallback(() => {
    setConfigError(null)
    api('/config').then(setConfig).catch(setConfigError)
  }, [])
  useEffect(loadConfig, [loadConfig])
  useEffect(() => {
    const onAuth = () => setAuthed(false)
    window.addEventListener('auth-required', onAuth)
    return () => window.removeEventListener('auth-required', onAuth)
  }, [])

  if (configError) return <div className="center"><ErrorBox error={configError.error} onRetry={loadConfig} /></div>
  if (!config) return <div className="center"><span className="spinner" /> Loading…</div>
  if (config.auth_required && !authed) return <Login onDone={() => setAuthed(true)} />
  return <Workspace config={config} />
}

function Login({ onDone }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await api('/login', { method: 'POST', body: { password } })
      setToken(r.token)
      onDone()
    } catch (err) {
      setError(err.error)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="center">
      <form className="login" onSubmit={submit}>
        <div className="logo big">✨</div>
        <h1>Multimodal AI Assistant</h1>
        <p className="muted">Enter the app password to continue.</p>
        <input type="password" autoFocus placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <button className="btn" disabled={busy || !password}>{busy ? 'Checking…' : 'Log in'}</button>
        <ErrorBox error={error} />
      </form>
    </div>
  )
}

const TABS = [
  ['add', '1 · Add content'],
  ['transcript', '2 · Transcript'],
  ['ask', '3 · Ask AI'],
  ['export', '4 · Export'],
]

function Workspace({ config }) {
  const notify = useNotify()
  const [sessions, setSessions] = useState([])
  const [current, setCurrent] = useState(() => localStorage.getItem('mma_session') || '')
  const [session, setSession] = useState(null)
  const [sessionError, setSessionError] = useState(null)
  const [tab, setTab] = useState('add')
  const [health, setHealth] = useState(null)
  const [checking, setChecking] = useState(false)

  const loadSessions = useCallback(() => api('/sessions').then(setSessions).catch(notify.error), []) // eslint-disable-line
  const checkHealth = useCallback((force) => {
    setChecking(true)
    api(`/health${force ? '?force=true' : ''}`).then(setHealth).catch(notify.error).finally(() => setChecking(false))
  }, []) // eslint-disable-line

  const reload = useCallback(async () => {
    if (!current) return setSession(null)
    try {
      setSession(await api(`/sessions/${current}`))
      setSessionError(null)
    } catch (e) {
      if (e.status === 404) { setCurrent(''); return }
      setSessionError(e.error)
    }
  }, [current])

  useEffect(() => { loadSessions(); checkHealth(false) }, [loadSessions, checkHealth])
  useEffect(() => { localStorage.setItem('mma_session', current); setSession(null); reload() }, [current]) // eslint-disable-line

  // While anything is processing, refresh every 2.5 seconds.
  const busy = session && (session.items.some((i) => ['queued', 'processing'].includes(i.status)) ||
    session.jobs.some((j) => ['queued', 'processing'].includes(j.status)))
  useEffect(() => {
    if (!busy) return
    const t = setTimeout(reload, 2500)
    return () => clearTimeout(t)
  }, [busy, session, reload])

  // Serverless hosts (Vercel) cannot work in the background, so this tab runs the jobs:
  // each call works for up to ~4 minutes and saves progress; long jobs take several calls.
  const running = useRef(new Set())
  const lastTry = useRef({})
  useEffect(() => {
    if (!config.serverless || !session) return
    const jobs = [
      ...session.items.filter((i) => i.job_id).map((i) => ({ id: i.job_id, status: i.job_status })),
      ...session.jobs.map((j) => ({ id: j.id, status: j.status })),
    ]
    for (const j of jobs) {
      if (running.current.has(j.id)) continue
      // A "processing" job not run by this tab may have been cut off; the server
      // only restarts it if it has been silent for a while, so try at most once a minute.
      if (j.status === 'processing' && Date.now() - (lastTry.current[j.id] || 0) < 60000) continue
      if (!['queued', 'processing'].includes(j.status)) continue
      running.current.add(j.id)
      lastTry.current[j.id] = Date.now()
      api(`/jobs/${j.id}/run`, { method: 'POST' })
        .catch((e) => { if (e.status !== 0) notify.error(e) })
        .finally(() => { running.current.delete(j.id); reload() })
    }
  }, [session, config.serverless, reload]) // eslint-disable-line

  async function newSession() {
    try {
      const s = await api('/sessions', { method: 'POST', body: { title: '' } })
      await loadSessions()
      setCurrent(s.id)
      setTab('add')
    } catch (e) { notify.error(e) }
  }

  async function deleteSession(s) {
    if (!window.confirm(`Delete "${s.title}"? Its files, transcripts, answers and audio will be removed permanently.`)) return
    try {
      await api(`/sessions/${s.id}`, { method: 'DELETE' })
      if (s.id === current) setCurrent('')
      loadSessions()
      notify.ok('Session deleted')
    } catch (e) { notify.error(e) }
  }

  async function rename() {
    const title = window.prompt('Session name', session.title)
    if (!title) return
    try {
      await api(`/sessions/${session.id}`, { method: 'PATCH', body: { title } })
      reload(); loadSessions()
    } catch (e) { notify.error(e) }
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand"><span className="logo">✨</span> Multimodal AI Assistant</div>
        <button className="btn btn-block" onClick={newSession}>+ New session</button>
        <div className="side-label">History</div>
        <div className="session-list">
          {!sessions.length && <p className="muted small">No sessions yet.</p>}
          {sessions.map((s) => (
            <div key={s.id} className={`session ${s.id === current ? 'active' : ''}`} onClick={() => setCurrent(s.id)}>
              <div>
                <div className="session-title">{s.title}</div>
                <div className="muted small">{new Date(s.created_at * 1000).toLocaleDateString()} · {s.items} item{s.items === 1 ? '' : 's'}</div>
              </div>
              <button className="icon-btn" title="Delete session" onClick={(e) => { e.stopPropagation(); deleteSession(s) }}>🗑</button>
            </div>
          ))}
        </div>
        {config.auth_required && (
          <button className="link logout" onClick={() => { setToken(''); window.location.reload() }}>Log out</button>
        )}
      </aside>

      <main className="main">
        <StatusBanner health={health} onRecheck={() => checkHealth(true)} checking={checking} />

        {!current && <Welcome onStart={newSession} />}
        {current && sessionError && <ErrorBox error={sessionError} onRetry={reload} />}
        {current && !session && !sessionError && <p className="muted"><span className="spinner" /> Loading session…</p>}

        {session && (
          <>
            <div className="session-head">
              <h1>{session.title} <button className="icon-btn" title="Rename" onClick={rename}>✎</button></h1>
              {busy && <span className="badge badge-processing"><span className="spinner" /> Working…</span>}
            </div>
            <nav className="tabs">
              {TABS.map(([k, label]) => (
                <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{label}</button>
              ))}
            </nav>
            {tab === 'add' && <AddContent session={session} config={config} reload={reload} />}
            {tab === 'transcript' && <Transcript key={session.id} session={session} config={config} reload={reload} />}
            {tab === 'ask' && <AskAI key={session.id} session={session} config={config} reload={reload} />}
            {tab === 'export' && <ExportPanel key={session.id} session={session} config={config} />}
          </>
        )}
      </main>
    </div>
  )
}

function Welcome({ onStart }) {
  const steps = [
    ['🎙️', 'Capture', 'Upload audio, video, documents or images, record a tab, or type text.'],
    ['📝', 'Understand', 'Get a transcript with timestamps, or the text from images and PDFs.'],
    ['🌐', 'Translate', 'Read it in another language, side by side with the original.'],
    ['✨', 'Ask', 'Search, summarize and ask questions. Answers cite the exact source.'],
    ['🔊', 'Listen', 'Hear answers in any language and download text or audio.'],
  ]
  return (
    <div className="welcome">
      <h1>Capture · Understand · Translate · Ask · Listen</h1>
      <p className="muted">Turn recordings, documents and screenshots into answers you can read or hear in your language.</p>
      <div className="steps">
        {steps.map(([icon, t, d]) => (
          <div key={t} className="step"><div className="step-icon">{icon}</div><b>{t}</b><span>{d}</span></div>
        ))}
      </div>
      <button className="btn btn-big" onClick={onStart}>+ Start a new session</button>
    </div>
  )
}
