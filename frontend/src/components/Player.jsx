import React, { createContext, useContext, useRef, useState } from 'react'
import { fmtTime, mediaUrl } from '../api'
import { useNotify } from './Notices'

// One shared player at the bottom of the screen.
// Clicking a timestamp anywhere calls play(itemId, seconds) and jumps there.
const PlayerContext = createContext(null)
export const usePlayer = () => useContext(PlayerContext)

export function PlayerProvider({ children }) {
  const audio = useRef(null)
  const [now, setNow] = useState(null)
  const notify = useNotify()

  async function play(itemId, start = 0, label = '') {
    try {
      const url = await mediaUrl(`/items/${itemId}/url`)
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
      <div className={`player ${now ? '' : 'player-hidden'}`}>
        <span className="player-label">▶ {now?.label || ''} {now?.start != null ? `(from ${fmtTime(now.start)})` : ''}</span>
        <audio ref={audio} controls />
        <button className="toast-x" onClick={() => { audio.current.pause(); setNow(null) }} aria-label="Close player">×</button>
      </div>
    </PlayerContext.Provider>
  )
}

// A timestamp or page chip. Plays the source when it has a time.
export function SourceChip({ itemId, start, label }) {
  const { play } = usePlayer()
  if (start == null) return <span className="chip">{label}</span>
  return (
    <button className="chip chip-play" title="Play from this moment" onClick={() => play(itemId, start, label)}>
      ▶ {label}
    </button>
  )
}
