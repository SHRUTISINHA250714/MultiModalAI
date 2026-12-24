import React, { createContext, useContext, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { Play, X } from 'lucide-react'
import { fmtTime, itemUrl, mediaUrl } from '../api'
import { useNotify } from './Notices'
import { Waveform } from './Brand'
import { EASE } from '../motion'

// One shared player at the bottom of the screen.
// Clicking a timestamp anywhere calls play(itemId, seconds) and jumps there.
const PlayerContext = createContext(null)
export const usePlayer = () => useContext(PlayerContext)

export function PlayerProvider({ children }) {
  const audio = useRef(null)
  const [now, setNow] = useState(null)
  const [playing, setPlaying] = useState(false)
  const notify = useNotify()

  async function play(itemId, start = 0, label = '') {
    try {
      const url = await mediaUrl(itemUrl(itemId))
      setNow({ label, start })
      const el = audio.current
      const go = () => {
        el.currentTime = start || 0
        el.play().catch(() => {})
      }
      if (el.src !== url) {
        el.src = url
        el.addEventListener('loadedmetadata', go, { once: true })
      } else go()
    } catch (e) {
      notify.error(e)
    }
  }

  return (
    <PlayerContext.Provider value={{ play }}>
      {children}
      {/* The <audio> element stays mounted so playback is not interrupted. */}
      <motion.div className="player" initial={false}
        animate={now ? { y: 0, opacity: 1 } : { y: 120, opacity: 0 }}
        transition={{ duration: 0.5, ease: EASE }} style={{ pointerEvents: now ? 'auto' : 'none' }}>
        <span className="player-label">
          {playing ? <Waveform bars={4} /> : <Play size={15} />}
          <span>{now?.label || ''} {now?.start != null ? <span className="muted">from {fmtTime(now.start)}</span> : ''}</span>
        </span>
        <audio ref={audio} controls onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} />
        <button className="icon-btn" onClick={() => { audio.current.pause(); setNow(null) }} aria-label="Close player"><X size={16} /></button>
      </motion.div>
    </PlayerContext.Provider>
  )
}

// A timestamp or page chip. Plays the source when it has a time.
export function SourceChip({ itemId, start, label }) {
  const { play } = usePlayer()
  if (start == null) return <span className="chip">{label}</span>
  return (
    <button className="chip chip-play" title="Play from this moment" onClick={() => play(itemId, start, label)}>
      <Play size={11} fill="currentColor" /> {label}
    </button>
  )
}
