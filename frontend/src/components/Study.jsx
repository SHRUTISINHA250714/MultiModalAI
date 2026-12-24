import React, { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Check, ChevronLeft, ChevronRight, GraduationCap, Languages, Layers, ListChecks, Loader2, RefreshCw,
  RotateCcw, Shuffle, Sparkles, Trophy, X,
} from 'lucide-react'
import { api } from '../api'
import { useNotify } from './Notices'
import { setEchoMood } from './Mascot'
import { EmptyState } from './EmptyState'
import { Waveform } from './Brand'
import { EASE, fadeUp, stagger } from '../motion'

export default function Study({ session, config, reload }) {
  const notify = useNotify()
  const study = session.study
  const [lang, setLang] = useState(study?.lang || 'en')
  const [view, setView] = useState('cards')
  const [busy, setBusy] = useState(false)
  const hasContent = session.items.some((i) => i.status === 'done')

  async function make(fresh) {
    setBusy(true)
    setEchoMood('think')
    try {
      const r = await api(`/sessions/${session.id}/study`, { method: 'POST', body: { lang, fresh } })
      notify.warn(r.warnings)
      notify.note(r.notes)
      setEchoMood('happy', 2500)
      reload()
    } catch (e) {
      notify.error(e)
      setEchoMood('idle')
    } finally {
      setBusy(false)
    }
  }

  const head = (
    <motion.div variants={fadeUp} className="panel-head">
      <span className="panel-kicker">Step 4</span>
      <h2>Study</h2>
      <p className="muted">Flashcards and a quiz made from your content, for learning and revision.</p>
    </motion.div>
  )

  if (!hasContent) {
    return (
      <div className="panel">
        {head}
        <EmptyState mood="think" title="Nothing to study yet" text="Add a lecture, meeting or document in step 1. Then Echo can make flashcards and a quiz from it." />
      </div>
    )
  }

  const controls = (
    <div className="row-gap">
      <label className="inline-select" title="Language of the cards"><Languages size={15} />
        <select value={lang} onChange={(e) => setLang(e.target.value)}>
          {Object.entries(config.languages).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
        </select>
      </label>
      <button className={study ? 'btn btn-light' : 'btn'} onClick={() => make(!!study && lang === study.lang)} disabled={busy}>
        {busy ? <><Loader2 size={16} className="spin" /> Creating…</>
          : study ? <><RefreshCw size={15} /> {lang === study.lang ? 'Make new cards' : 'Make in this language'}</>
            : <><Sparkles size={16} /> Create flashcards and quiz</>}
      </button>
    </div>
  )

  return (
    <motion.div className="panel" variants={stagger(0.06)} initial="hidden" animate="show">
      {head}
      {!study ? (
        <motion.div variants={fadeUp} className="study-hero">
          <span className="tile-ic ic-violet big-ic"><GraduationCap size={30} /></span>
          <div>
            <b>Turn this session into a study set</b>
            <p className="muted">About 10 flashcards and 6 quiz questions, using only facts from your content. Uses one AI request.</p>
          </div>
          {controls}
          {busy && <div className="thinking-row"><Waveform bars={5} /> <span className="shimmer-text">Echo is writing your cards…</span></div>}
        </motion.div>
      ) : (
        <>
          <motion.div variants={fadeUp} className="toolbar">
            <div className="toggle">
              {[['cards', `Flashcards (${study.flashcards.length})`, Layers], ['quiz', `Quiz (${study.quiz.length})`, ListChecks]].map(([k, label, I]) => (
                <button key={k} type="button" className={view === k ? 'on' : ''} onClick={() => setView(k)}>
                  {view === k && <motion.span layoutId="study-pill" className="toggle-pill" transition={{ duration: 0.4, ease: EASE }} />}
                  <span className="toggle-label"><I size={14} /> {label}</span>
                </button>
              ))}
            </div>
            <span style={{ marginLeft: 'auto' }}>{controls}</span>
          </motion.div>
          <AnimatePresence mode="wait">
            <motion.div key={view} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.35, ease: EASE }}>
              {view === 'cards' ? <Flashcards cards={study.flashcards} /> : <Quiz quiz={study.quiz} />}
            </motion.div>
          </AnimatePresence>
          <p className="ai-label"><Sparkles size={12} /> AI-generated from your content. Check important facts against the source.</p>
        </>
      )}
    </motion.div>
  )
}

export function Flashcards({ cards }) {
  const [order, setOrder] = useState(() => cards.map((_, i) => i))
  const [pos, setPos] = useState(0)
  const [flipped, setFlipped] = useState(false)
  const [dir, setDir] = useState(1)
  if (!cards.length) return <p className="muted">No flashcards.</p>
  const card = cards[order[pos]] || cards[0]
  const go = (d) => { setDir(d); setFlipped(false); setPos((p) => (p + d + cards.length) % cards.length) }
  const shuffle = () => { setOrder((o) => [...o].sort(() => Math.random() - 0.5)); setPos(0); setFlipped(false) }

  return (
    <div className="flash">
      <div className="flash-stage">
        <AnimatePresence mode="wait" custom={dir}>
          <motion.button key={`${order[pos]}`} className="flash-card" onClick={() => setFlipped((f) => !f)}
            custom={dir}
            initial={{ opacity: 0, x: 60 * dir, rotate: 2 * dir }} animate={{ opacity: 1, x: 0, rotate: 0 }}
            exit={{ opacity: 0, x: -60 * dir, rotate: -2 * dir }} transition={{ duration: 0.4, ease: EASE }}
            aria-label={flipped ? 'Show question' : 'Show answer'}>
            <motion.div className="flash-inner" animate={{ rotateY: flipped ? 180 : 0 }} transition={{ duration: 0.6, ease: EASE }}>
              <div className="flash-face front">
                <span className="flash-tag">Question</span>
                <p>{card.front}</p>
                <span className="muted small">Click to reveal the answer</span>
              </div>
              <div className="flash-face back">
                <span className="flash-tag">Answer</span>
                <p>{card.back}</p>
              </div>
            </motion.div>
          </motion.button>
        </AnimatePresence>
      </div>
      <div className="flash-nav">
        <button className="icon-btn big" onClick={() => go(-1)} aria-label="Previous card"><ChevronLeft size={20} /></button>
        <div className="flash-dots">
          {cards.map((_, i) => <span key={i} className={i === pos ? 'on' : ''} />)}
        </div>
        <button className="icon-btn big" onClick={() => go(1)} aria-label="Next card"><ChevronRight size={20} /></button>
        <button className="link" onClick={shuffle}><Shuffle size={14} /> Shuffle</button>
      </div>
    </div>
  )
}

export function Quiz({ quiz }) {
  const [picked, setPicked] = useState({})
  const answered = Object.keys(picked).length
  const score = quiz.reduce((n, q, i) => n + (picked[i] === q.answer ? 1 : 0), 0)
  const done = answered === quiz.length && quiz.length > 0

  function pick(i, o) {
    if (picked[i] != null) return
    const next = { ...picked, [i]: o }
    setPicked(next)
    if (Object.keys(next).length === quiz.length) {
      const final = quiz.reduce((n, q, k) => n + (next[k] === q.answer ? 1 : 0), 0)
      setEchoMood(final >= quiz.length * 0.7 ? 'happy' : 'think', 3000)
    }
  }

  return (
    <div className="quiz">
      <div className="quiz-score card-lite">
        <Trophy size={18} className="accent-ic" />
        <b>{score} / {quiz.length}</b>
        <div className="progress"><motion.i animate={{ width: `${quiz.length ? (answered / quiz.length) * 100 : 0}%` }} transition={{ duration: 0.5, ease: EASE }} /></div>
        <span className="muted small">{done ? (score === quiz.length ? 'Perfect score!' : 'Finished') : `${answered} of ${quiz.length} answered`}</span>
        {answered > 0 && <button className="link" onClick={() => setPicked({})}><RotateCcw size={13} /> Try again</button>}
      </div>
      {quiz.map((q, i) => (
        <motion.div key={i} className="quiz-q card" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05, duration: 0.4, ease: EASE }}>
          <b>{i + 1}. {q.question}</b>
          <div className="quiz-options">
            {q.options.map((o, k) => {
              const chosen = picked[i] === k
              const reveal = picked[i] != null
              const cls = reveal ? (k === q.answer ? 'right' : chosen ? 'wrong' : 'dim') : ''
              return (
                <motion.button key={k} className={`quiz-opt ${cls}`} onClick={() => pick(i, k)} disabled={reveal}
                  whileTap={!reveal ? { scale: 0.98 } : undefined}
                  animate={chosen && k !== q.answer ? { x: [0, -6, 6, -3, 0] } : {}} transition={{ duration: 0.35 }}>
                  <span className="quiz-letter">{'ABCD'[k]}</span> {o}
                  {reveal && k === q.answer && <Check size={16} className="quiz-mark" />}
                  {reveal && chosen && k !== q.answer && <X size={16} className="quiz-mark" />}
                </motion.button>
              )
            })}
          </div>
          <AnimatePresence>
            {picked[i] != null && q.explanation && (
              <motion.p className="quiz-explain" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }}>{q.explanation}</motion.p>
            )}
          </AnimatePresence>
        </motion.div>
      ))}
    </div>
  )
}
