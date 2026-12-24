import React, { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePresence, MotionConfig, motion } from 'framer-motion'
import {
  ArrowRight, AudioLines, Eye, FileStack, GraduationCap, Headphones, History, KeyRound, Languages, Loader2, Lock,
  MessageSquareText, Pencil, Plus, Quote, ScrollText, Share2, Sparkles, Trash2, UploadCloud,
} from 'lucide-react'
import { api, getToken, setToken } from './api'
import { ErrorBox, NotifyProvider, StatusBanner, useNotify } from './components/Notices'
import { PlayerProvider } from './components/Player'
import { Aurora, Footer, Header } from './components/Chrome'
import { APP_NAME, Logo, TAGLINE, Waveform } from './components/Brand'
import Mascot, { setEchoMood, useEchoMood } from './components/Mascot'
import AddContent from './components/AddContent'
import Transcript from './components/Transcript'
import AskAI from './components/AskAI'
import ExportPanel from './components/ExportPanel'
import Study from './components/Study'
import { ShareButton, SharePage } from './components/Share'
import { EASE, fadeUp, page, spotlight, stagger } from './motion'

// A read-only shared page: /share/<token> (no login needed).
const SHARE_TOKEN = (window.location.pathname.match(/^\/share\/([\w-]+)/) || [])[1]

export default function App() {
  return (
    <MotionConfig reducedMotion="user" transition={{ ease: EASE }}>
      <NotifyProvider>
        <PlayerProvider>
          {SHARE_TOKEN ? <SharePage token={SHARE_TOKEN} /> : <Root />}
        </PlayerProvider>
      </NotifyProvider>
    </MotionConfig>
  )
}

function Splash({ children }) {
  return (
    <div className="splash">
      <Aurora />
      <motion.div className="splash-inner" initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.6 }}>
        {children}
      </motion.div>
    </div>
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

  if (configError) return <Splash><Logo size={56} /><ErrorBox error={configError.error} onRetry={loadConfig} /></Splash>
  if (!config) {
    return (
      <Splash>
        <motion.div animate={{ scale: [1, 1.08, 1] }} transition={{ duration: 1.6, repeat: Infinity }}><Logo size={64} /></motion.div>
        <p className="muted">Waking up {APP_NAME}…</p>
      </Splash>
    )
  }
  return (
    <AnimatePresence mode="wait">
      {config.auth_required && !authed
        ? <motion.div key="login" {...page}><Login onDone={() => setAuthed(true)} /></motion.div>
        : <motion.div key="app" {...page}><Workspace config={config} /></motion.div>}
    </AnimatePresence>
  )
}

// ---------------------------------------------------------------- Login
function Login({ onDone }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [hiding, setHiding] = useState(false)
  const [mood, setMood] = useState('idle')

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await api('/login', { method: 'POST', body: { password } })
      setToken(r.token)
      setMood('happy')
      setTimeout(onDone, 700)
    } catch (err) {
      setError(err.error)
      setMood('think')
      setTimeout(() => setMood('idle'), 1800)
    } finally {
      setBusy(false)
    }
  }

  const shownMood = hiding && mood === 'idle' ? 'shy' : mood
  const bubble = shownMood === 'shy' ? "I'm not looking!" : mood === 'happy' ? 'Welcome back!' : mood === 'think' ? 'Hmm, that did not work.' : `Hi, I'm Echo.`

  return (
    <div className="login-page">
      <Aurora />
      <motion.div className="login-card" initial={{ opacity: 0, y: 24, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: 0.7, ease: EASE }}>
        <div className="login-art">
          <Mascot mood={shownMood} size={300} label={bubble} />
          <div className="login-feats">
            {[[AudioLines, 'Transcribe'], [Languages, 'Translate'], [MessageSquareText, 'Ask'], [Headphones, 'Listen']].map(([I, t], i) => (
              <motion.span key={t} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.4 + i * 0.08 }}><I size={14} /> {t}</motion.span>
            ))}
          </div>
        </div>
        <form className="login-form" onSubmit={submit}>
          <Logo size={48} />
          <h1>Welcome to <span className="grad-text">{APP_NAME}</span></h1>
          <p className="muted">{TAGLINE}</p>
          <label className="field">
            <span>App password</span>
            <div className="input-ic">
              <KeyRound size={17} />
              <input type="password" autoFocus placeholder="Enter the password" value={password}
                onFocus={() => setHiding(true)} onBlur={() => setHiding(false)}
                onChange={(e) => setPassword(e.target.value)} />
            </div>
          </label>
          <motion.button className="btn btn-big btn-block" disabled={busy || !password} whileTap={{ scale: 0.98 }}>
            {busy ? <><Loader2 size={18} className="spin" /> Checking…</> : <>Log in <ArrowRight size={18} /></>}
          </motion.button>
          <ErrorBox error={error} />
          <p className="muted small center-text"><Lock size={12} /> Your keys stay on the server. Nothing is shared.</p>
        </form>
      </motion.div>
    </div>
  )
}

// ---------------------------------------------------------------- Workspace
const TABS = [
  ['add', 'Add content', UploadCloud],
  ['transcript', 'Transcript', ScrollText],
  ['ask', 'Ask AI', Sparkles],
  ['study', 'Study', GraduationCap],
  ['export', 'Export', Share2],
]
const TIPS = {
  add: 'Drop a file and I will turn it into text.',
  transcript: 'Click any timestamp to hear that moment.',
  ask: 'Ask me anything about your content.',
  study: 'Flip a card or try the quiz!',
  export: 'Take your results anywhere.',
}

function Workspace({ config }) {
  const notify = useNotify()
  const [sessions, setSessions] = useState([])
  const [current, setCurrent] = useState(() => localStorage.getItem('mma_session') || '')
  const [session, setSession] = useState(null)
  const [sessionError, setSessionError] = useState(null)
  const [tab, setTab] = useState('add')
  const [health, setHealth] = useState(null)
  const [checking, setChecking] = useState(false)
  const [statusOpen, setStatusOpen] = useState(false)

  const loadSessions = useCallback(() => api('/sessions').then(setSessions).catch(notify.error), []) // eslint-disable-line
  const checkHealth = useCallback((force) => {
    setChecking(true)
    api(`/health${force ? '?force=true' : ''}`).then(setHealth).catch(notify.error).finally(() => setChecking(false))
  }, []) // eslint-disable-line
  const refreshUsage = useCallback(() => {
    api('/usage').then((u) => setHealth((h) => h && { ...h, usage: { ...h.usage, ...u, ok: !(u.limit && u.used >= u.limit) } })).catch(() => {})
  }, [])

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
  useEffect(() => { const t = setInterval(refreshUsage, 45000); return () => clearInterval(t) }, [refreshUsage])
  useEffect(() => { if (session) refreshUsage() }, [session?.answers?.length, session?.summary, tab]) // eslint-disable-line
  useEffect(() => { if (session) loadSessions() }, [session?.items?.length, session?.title]) // eslint-disable-line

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
  const waitUntil = useRef({}) // jobs paused after a temporary error
  useEffect(() => {
    if (!config.serverless || !session) return
    const jobs = [
      ...session.items.filter((i) => i.job_id).map((i) => ({ id: i.job_id, status: i.job_status })),
      ...session.jobs.map((j) => ({ id: j.id, status: j.status })),
    ]
    for (const j of jobs) {
      if (running.current.has(j.id)) continue
      if (Date.now() < (waitUntil.current[j.id] || 0)) continue
      // A "processing" job not run by this tab may have been cut off; the server
      // only restarts it if it has been silent for a while, so try at most once a minute.
      if (j.status === 'processing' && Date.now() - (lastTry.current[j.id] || 0) < 60000) continue
      if (!['queued', 'processing'].includes(j.status)) continue
      running.current.add(j.id)
      lastTry.current[j.id] = Date.now()
      api(`/jobs/${j.id}/run`, { method: 'POST' })
        .then((r) => { if (r?.retry_in) waitUntil.current[j.id] = Date.now() + r.retry_in * 1000 + 1000 })
        .catch((e) => { if (e.status !== 0) notify.error(e) })
        .finally(() => { running.current.delete(j.id); reload() })
    }
  }, [session, config.serverless, reload]) // eslint-disable-line

  // Echo celebrates when processing finishes.
  const wasBusy = useRef(false)
  useEffect(() => {
    if (wasBusy.current && !busy) setEchoMood('happy', 2500)
    wasBusy.current = !!busy
  }, [busy])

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

  const mood = useEchoMood(busy ? 'think' : 'idle')
  const tip = mood === 'think' ? 'Working on it…' : mood === 'happy' ? 'All done!' : TIPS[tab]
  const logout = config.auth_required ? () => { setToken(''); window.location.reload() } : null

  return (
    <div className="app">
      <Aurora />
      <Header health={health} onStatus={() => setStatusOpen((o) => !o)} onLogout={logout}>
        {session && (
          <motion.span key={session.id} className="crumb" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}>
            <History size={14} /> {session.title}
          </motion.span>
        )}
      </Header>
      <StatusBanner health={health} onRecheck={() => checkHealth(true)} checking={checking} open={statusOpen} setOpen={setStatusOpen} />

      <div className="workspace">
        <motion.aside className="sidebar" initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.6, delay: 0.1 }}>
          <motion.button className="btn btn-block" onClick={newSession} whileTap={{ scale: 0.97 }}><Plus size={17} /> New session</motion.button>
          <div className="side-label"><History size={13} /> History</div>
          <motion.div className="session-list" variants={stagger(0.04)} initial="hidden" animate="show">
            {!sessions.length && <p className="muted small">No sessions yet.</p>}
            {sessions.map((s) => (
              <motion.div variants={fadeUp} key={s.id} className={`session ${s.id === current ? 'active' : ''}`} onClick={() => setCurrent(s.id)}>
                {s.id === current && <motion.span layoutId="session-active" className="session-active" transition={{ duration: 0.45, ease: EASE }} />}
                <span className="session-ic"><FileStack size={15} /></span>
                <div className="session-info">
                  <div className="session-title">{s.title}</div>
                  <div className="muted small">{new Date(s.created_at * 1000).toLocaleDateString()} · {s.items} item{s.items === 1 ? '' : 's'}</div>
                </div>
                <button className="icon-btn" title="Delete session" onClick={(e) => { e.stopPropagation(); deleteSession(s) }}><Trash2 size={15} /></button>
              </motion.div>
            ))}
          </motion.div>
          {session && (
            <div className="side-mascot">
              <Mascot mood={mood} size={190} label={tip} />
            </div>
          )}
        </motion.aside>

        <main className="main">
          <AnimatePresence mode="wait">
            {!current && <motion.div key="welcome" {...page}><Welcome onStart={newSession} hasSessions={sessions.length > 0} /></motion.div>}
            {current && sessionError && <motion.div key="err" {...page}><ErrorBox error={sessionError} onRetry={reload} /></motion.div>}
            {current && !session && !sessionError && (
              <motion.div key="loading" {...page} className="skeletons">
                <div className="skeleton tall" /><div className="skeleton" /><div className="skeleton short" />
              </motion.div>
            )}
            {session && (
              <motion.div key={session.id} {...page}>
                <div className="session-head">
                  <div>
                    <span className="panel-kicker">Session</span>
                    <h1>{session.title} <button className="icon-btn" title="Rename" onClick={rename}><Pencil size={15} /></button></h1>
                    <div className="session-stats muted small">
                      <span>{session.items.length} item{session.items.length === 1 ? '' : 's'}</span>
                      <span>{session.answers.length} answer{session.answers.length === 1 ? '' : 's'}</span>
                      {session.translated_langs.length > 0 && <span>{session.translated_langs.map((l) => config.languages[l] || l).join(', ')}</span>}
                    </div>
                  </div>
                  <div className="row-gap">
                  <ShareButton session={session} reload={reload} />
                  <AnimatePresence>
                    {busy && (
                      <motion.span className="badge badge-processing big" initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.9 }}>
                        <Waveform bars={4} /> Working…
                      </motion.span>
                    )}
                  </AnimatePresence>
                  </div>
                </div>
                <nav className="tabs" role="tablist">
                  {TABS.map(([k, label, I], i) => (
                    <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
                      {tab === k && <motion.span layoutId="tab-pill" className="tab-pill" transition={{ duration: 0.45, ease: EASE }} />}
                      <span className="tab-label"><span className="tab-num">{i + 1}</span><I size={16} /> {label}</span>
                    </button>
                  ))}
                </nav>
                <AnimatePresence mode="wait">
                  <motion.div key={tab} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.35, ease: EASE }}>
                    {tab === 'add' && <AddContent session={session} config={config} reload={reload} />}
                    {tab === 'transcript' && <Transcript key={session.id} session={session} config={config} reload={reload} />}
                    {tab === 'ask' && <AskAI key={session.id} session={session} config={config} reload={reload} />}
                    {tab === 'study' && <Study key={session.id} session={session} config={config} reload={reload} />}
                    {tab === 'export' && <ExportPanel key={session.id} session={session} config={config} />}
                  </motion.div>
                </AnimatePresence>
              </motion.div>
            )}
          </AnimatePresence>
        </main>
      </div>
      <Footer health={health} />
    </div>
  )
}

// ---------------------------------------------------------------- Welcome
const STEPS = [
  [UploadCloud, 'Capture', 'Upload audio, video, documents or images, record a tab, or type text.', 'ic-violet'],
  [ScrollText, 'Understand', 'Get a transcript with timestamps, or the text from images and PDFs.', 'ic-teal'],
  [Languages, 'Translate', 'Read it in another language, side by side with the original.', 'ic-pink'],
  [Sparkles, 'Ask', 'Search, summarize and ask questions. Answers cite the exact source.', 'ic-amber'],
  [Headphones, 'Listen', 'Hear answers in any language and download text or audio.', 'ic-blue'],
]

function Welcome({ onStart, hasSessions }) {
  const words = ['recordings', 'meetings', 'lectures', 'documents', 'screenshots']
  const [w, setW] = useState(0)
  useEffect(() => { const t = setInterval(() => setW((x) => (x + 1) % words.length), 2200); return () => clearInterval(t) }, []) // eslint-disable-line

  return (
    <div className="welcome">
      <section className="hero">
        <motion.div className="hero-copy" variants={stagger(0.08)} initial="hidden" animate="show">
          <motion.span variants={fadeUp} className="eyebrow"><Sparkles size={14} /> Multimodal AI assistant</motion.span>
          <motion.h1 variants={fadeUp}>
            Turn your{' '}
            <span className="rotator">
              <AnimatePresence initial={false}>
                <motion.span key={words[w]} className="grad-text" initial={{ y: '60%', opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: '-60%', opacity: 0 }} transition={{ duration: 0.45, ease: EASE }}>
                  {words[w]}
                </motion.span>
              </AnimatePresence>
            </span>
            <br />into answers you can trust.
          </motion.h1>
          <motion.p variants={fadeUp} className="lead">
            {APP_NAME} listens, reads and translates, then answers your questions with citations to the exact second or page.
          </motion.p>
          <motion.div variants={fadeUp} className="hero-ctas">
            <motion.button className="btn btn-big" onClick={onStart} whileHover={{ y: -2 }} whileTap={{ scale: 0.97 }}>
              <Plus size={18} /> Start a new session
            </motion.button>
            {hasSessions && <span className="muted small">or pick a session from your history</span>}
          </motion.div>
          <motion.div variants={fadeUp} className="hero-badges">
            <span><Eye size={14} /> Reads images and PDFs</span>
            <span><Languages size={14} /> 18 languages</span>
            <span><Quote size={14} /> Cited answers</span>
          </motion.div>
        </motion.div>
        <div className="hero-art">
          <Mascot size={380} label="Hi! I'm Echo." />
          <motion.div className="float-card fc-1" initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0, y: [0, -6, 0] }}
            transition={{ opacity: { delay: 0.6 }, x: { delay: 0.6 }, y: { duration: 4, repeat: Infinity, ease: 'easeInOut' } }}>
            <span className="chip chip-play">0:42</span> “Regression testing checks that old features still work…”
          </motion.div>
          <motion.div className="float-card fc-2" initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0, y: [0, 6, 0] }}
            transition={{ opacity: { delay: 0.8 }, x: { delay: 0.8 }, y: { duration: 4.5, repeat: Infinity, ease: 'easeInOut' } }}>
            <Languages size={14} /> हिंदी · Español · Français
          </motion.div>
          <motion.div className="float-card fc-3" initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 1 }}>
            <Waveform bars={6} /> Listening…
          </motion.div>
        </div>
      </section>

      <motion.section className="steps" variants={stagger(0.08)} initial="hidden" whileInView="show" viewport={{ once: true, amount: 0.2 }}>
        {STEPS.map(([I, t, d, c], i) => (
          <motion.div key={t} variants={fadeUp} className="step spotlight" onMouseMove={spotlight} whileHover={{ y: -4 }}>
            <span className="step-num">0{i + 1}</span>
            <span className={`tile-ic ${c}`}><I size={20} /></span>
            <b>{t}</b>
            <span>{d}</span>
          </motion.div>
        ))}
      </motion.section>

      <motion.section className="preview" initial={{ opacity: 0, y: 30 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, amount: 0.3 }} transition={{ duration: 0.7, ease: EASE }}>
        <div className="preview-copy">
          <span className="eyebrow"><Quote size={14} /> Every answer shows its source</span>
          <h2>Click a citation and hear the exact moment.</h2>
          <p className="muted">Answers are kept apart from general knowledge, so you always know what came from your content.</p>
        </div>
        <div className="preview-card">
          <div className="pv-q"><MessageSquareText size={15} /> What did the team decide about the release?</div>
          <div className="pv-a">
            The release moves to Friday after the last regression run <span className="chip chip-play">[1]</span>, and the handbook needs the new login steps <span className="chip">[2]</span>.
          </div>
          <div className="pv-src">
            <span className="chip chip-play">[1] meeting.mp3 @ 12:04</span>
            <span className="chip">[2] handbook.pdf p. 3</span>
          </div>
        </div>
      </motion.section>
    </div>
  )
}
