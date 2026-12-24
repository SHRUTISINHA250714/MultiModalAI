import React, { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  CheckCircle2, Copy, ExternalLink, Globe2, Layers, Link2, ListChecks, Loader2, Lock, MessageCircleQuestion,
  ScrollText, Share2, Sparkles, X,
} from 'lucide-react'
import { api, setItemUrlPath } from '../api'
import { ErrorBox, useNotify } from './Notices'
import { SourceChip } from './Player'
import { Aurora } from './Chrome'
import { Logo, Wordmark } from './Brand'
import { SimpleMarkdown } from './AskAI'
import { Flashcards, Quiz } from './Study'
import { EASE, fadeUp, stagger } from '../motion'

// ---------------------------------------------------------------- Share button (in a session)
export function ShareButton({ session, reload }) {
  const notify = useNotify()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const box = useRef(null)
  const link = session.share_token ? `${window.location.origin}/share/${session.share_token}` : ''

  useEffect(() => {
    if (!open) return
    const close = (e) => box.current && !box.current.contains(e.target) && setOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  async function act(fn) {
    setBusy(true)
    try { await fn(); reload() } catch (e) { notify.error(e) } finally { setBusy(false) }
  }
  const copy = async () => {
    try { await navigator.clipboard.writeText(link); notify.ok('Link copied') } catch { window.prompt('Copy this link', link) }
  }

  return (
    <div className="share" ref={box}>
      <button className={`btn btn-small ${link ? '' : 'btn-light'}`} onClick={() => setOpen((o) => !o)}>
        {link ? <Globe2 size={15} /> : <Share2 size={15} />} {link ? 'Shared' : 'Share'}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div className="share-pop" initial={{ opacity: 0, y: -6, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.97 }} transition={{ duration: 0.25, ease: EASE }}>
            <b><Link2 size={16} /> Share a read-only link</b>
            <p className="muted small">Anyone with the link can read this session's transcript, summary, answers and study cards, and play the recordings. They cannot change anything or see your other sessions.</p>
            {link ? (
              <>
                <div className="share-link">
                  <input readOnly value={link} onFocus={(e) => e.target.select()} />
                  <button className="btn btn-small" onClick={copy}><Copy size={14} /> Copy</button>
                </div>
                <div className="row-gap">
                  <a className="link" href={link} target="_blank" rel="noreferrer"><ExternalLink size={13} /> Open</a>
                  <button className="link danger" disabled={busy} onClick={() => act(() => api(`/sessions/${session.id}/share`, { method: 'DELETE' }))}>
                    <X size={13} /> Stop sharing
                  </button>
                </div>
              </>
            ) : (
              <button className="btn btn-small" disabled={busy} onClick={() => act(() => api(`/sessions/${session.id}/share`, { method: 'POST' }))}>
                {busy ? <Loader2 size={14} className="spin" /> : <Link2 size={14} />} Create link
              </button>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

// ---------------------------------------------------------------- Public shared page
export function SharePage({ token }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [tab, setTab] = useState('answers')

  useEffect(() => {
    setItemUrlPath((id) => `/share/${token}/items/${id}/url`)
    api(`/share/${token}`).then((d) => {
      setData(d)
      setTab(d.answers.length ? 'answers' : d.summary ? 'summary' : 'transcript')
    }).catch((e) => setError(e.error))
  }, [token])

  const tabs = data ? [
    data.answers.length && ['answers', `Q&A (${data.answers.length})`, MessageCircleQuestion],
    data.summary && ['summary', 'Summary', Sparkles],
    ['transcript', 'Transcript', ScrollText],
    data.study?.flashcards?.length && ['cards', 'Flashcards', Layers],
    data.study?.quiz?.length && ['quiz', 'Quiz', ListChecks],
  ].filter(Boolean) : []

  return (
    <div className="app">
      <Aurora />
      <header className="header">
        <div className="header-inner">
          <a href="/"><Wordmark size={30} /></a>
          <div className="header-center" />
          <span className="status-pill ok"><Lock size={13} /> Shared, read-only</span>
        </div>
      </header>
      <main className="share-main">
        {error && <div className="splash-inner"><Logo size={56} /><ErrorBox error={error} /></div>}
        {!data && !error && <div className="skeletons"><div className="skeleton tall" /><div className="skeleton" /><div className="skeleton short" /></div>}
        {data && (
          <motion.div variants={stagger(0.06)} initial="hidden" animate="show">
            <motion.div variants={fadeUp} className="session-head">
              <div>
                <span className="panel-kicker">Shared session</span>
                <h1>{data.title}</h1>
                <div className="session-stats muted small">
                  <span>{new Date(data.created_at * 1000).toLocaleDateString()}</span>
                  {data.items.map((i) => <span key={i.id}>{i.filename}</span>)}
                </div>
              </div>
            </motion.div>
            <motion.nav variants={fadeUp} className="tabs">
              {tabs.map(([k, label, I]) => (
                <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
                  {tab === k && <motion.span layoutId="share-tab" className="tab-pill" transition={{ duration: 0.45, ease: EASE }} />}
                  <span className="tab-label"><I size={16} /> {label}</span>
                </button>
              ))}
            </motion.nav>
            <AnimatePresence mode="wait">
              <motion.div key={tab} className="panel" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.35, ease: EASE }}>
                {tab === 'answers' && data.answers.map((a) => <SharedAnswer key={a.id} a={a} />)}
                {tab === 'summary' && <div className="card summary"><SimpleMarkdown text={data.summary} /></div>}
                {tab === 'transcript' && (
                  <div className="segments">
                    {data.segments.map((r, i) => (
                      <React.Fragment key={r.id}>
                        {(i === 0 || data.segments[i - 1].item_id !== r.item_id) && <div className="seg-file"><ScrollText size={14} /> {r.filename}</div>}
                        <div className="seg">
                          <div className="seg-meta">
                            {(r.start_s != null || r.page) && <SourceChip itemId={r.item_id} start={r.start_s} label={r.start_s != null ? r.label.split(' @ ')[1] : `p. ${r.page}`} />}
                          </div>
                          <div className="seg-text">{r.speaker && <span className="speaker">{r.speaker}</span>}{r.text}</div>
                        </div>
                      </React.Fragment>
                    ))}
                  </div>
                )}
                {tab === 'cards' && <Flashcards cards={data.study.flashcards} />}
                {tab === 'quiz' && <Quiz quiz={data.study.quiz} />}
                <p className="ai-label"><Sparkles size={12} /> AI-generated content. Check important details against the source.</p>
              </motion.div>
            </AnimatePresence>
          </motion.div>
        )}
      </main>
      <footer className="footer">
        <div className="footer-base">
          <span>Made with EchoLens</span>
          <a href="/">Open EchoLens</a>
        </div>
      </footer>
    </div>
  )
}

function SharedAnswer({ a }) {
  const cite = (n) => a.citations.find((c) => c.n === n)
  const parts = (a.text || '').split(/(\[\d+\])/g).map((p, i) => {
    const m = p.match(/^\[(\d+)\]$/)
    const c = m && cite(Number(m[1]))
    return c ? <SourceChip key={i} itemId={c.item_id} start={c.start} label={`[${c.n}]`} /> : p
  })
  return (
    <div className="card answer">
      <b className="question"><MessageCircleQuestion size={17} /> {a.question}</b>
      {a.grounded
        ? <span className="tag tag-grounded"><CheckCircle2 size={13} /> From the content</span>
        : <span className="tag tag-notfound">Not found in the content</span>}
      <div className="answer-text">{parts}</div>
      {a.citations.length > 0 && (
        <div className="citations">
          <span className="muted">Sources:</span>
          {a.citations.map((c) => <span key={c.n} title={c.text}><SourceChip itemId={c.item_id} start={c.start} label={`[${c.n}] ${c.label}`} /></span>)}
        </div>
      )}
      {a.general_text && (
        <div className="general">
          <span className="tag tag-general"><Globe2 size={13} /> General knowledge, not from the content</span>
          <p>{a.general_text}</p>
        </div>
      )}
    </div>
  )
}
