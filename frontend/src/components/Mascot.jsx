import React, { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'

// three.js is large, so it loads only when a mascot is about to be shown.
const Robot3D = lazy(() => import('../three/Robot3D.jsx'))

function webglAvailable() {
  try {
    const c = document.createElement('canvas')
    return !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl')))
  } catch { return false }
}

// A soft glowing "poster" shown while loading, offscreen, or without WebGL.
function Poster({ mood }) {
  return (
    <div className={`mascot-poster mood-${mood}`}>
      <div className="poster-head"><span /><span /></div>
      <div className="poster-body" />
    </div>
  )
}

// Any screen can set Echo's mood: setEchoMood('think') ... setEchoMood('happy', 2500).
export function setEchoMood(mood, ms = 0) {
  window.dispatchEvent(new CustomEvent('echo-mood', { detail: { mood, ms } }))
}

export function useEchoMood(base = 'idle') {
  const [mood, setMood] = useState(null)
  useEffect(() => {
    let t
    const on = (e) => {
      clearTimeout(t)
      setMood(e.detail.mood)
      if (e.detail.ms) t = setTimeout(() => setMood(null), e.detail.ms)
    }
    window.addEventListener('echo-mood', on)
    return () => { window.removeEventListener('echo-mood', on); clearTimeout(t) }
  }, [])
  return mood && mood !== 'idle' ? mood : base
}

export default function Mascot({ mood = 'idle', size = 320, className = '', label }) {
  const ref = useRef(null)
  const [visible, setVisible] = useState(false)
  const reduce = useReducedMotion()
  const [gl] = useState(webglAvailable)

  // Render the 3D scene only while it is on screen.
  useEffect(() => {
    const io = new IntersectionObserver(([e]) => setVisible(e.isIntersecting), { rootMargin: '120px' })
    if (ref.current) io.observe(ref.current)
    return () => io.disconnect()
  }, [])

  return (
    <div ref={ref} className={`mascot ${className}`} style={{ width: size, height: size }}>
      <div className="mascot-halo" />
      {visible && gl && !reduce ? (
        <Suspense fallback={<Poster mood={mood} />}>
          <Robot3D mood={mood} />
        </Suspense>
      ) : <Poster mood={mood} />}
      <AnimatePresence mode="wait">
        {label && (
          <motion.div key={label} className="mascot-bubble"
            initial={{ opacity: 0, y: 8, scale: 0.9 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.95 }} transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}>
            {label}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
