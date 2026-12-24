// "Echo", the app's 3D mascot. Built from simple shapes (no model files to download).
// mood: 'idle' | 'wave' | 'shy' (covers its eyes) | 'think' | 'happy'
import React, { useEffect, useMemo, useRef } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { ContactShadows, Environment, Float, Lightformer, RoundedBox } from '@react-three/drei'
import * as THREE from 'three'

// The pointer anywhere on the page (not only over the canvas), from -1 to 1.
const pointer = { x: 0, y: 0 }
if (typeof window !== 'undefined') {
  window.addEventListener('pointermove', (e) => {
    pointer.x = (e.clientX / window.innerWidth) * 2 - 1
    pointer.y = -((e.clientY / window.innerHeight) * 2 - 1)
  }, { passive: true })
}

const damp = THREE.MathUtils.damp

const COLORS = {
  shell: '#ffffff',
  visor: '#1e1b4b',
  eye: '#67e8f9',
  accent: '#7c6cf6',
  accent2: '#f472b6',
}

function Robot({ mood = 'idle' }) {
  const root = useRef()
  const head = useRef()
  const eyes = useRef()
  const leftEye = useRef()
  const rightEye = useRef()
  const armL = useRef()
  const armR = useRef()
  const antenna = useRef()
  const orbit = useRef()
  const blink = useRef({ next: 2, t: 0 })

  const shell = useMemo(() => new THREE.MeshPhysicalMaterial({
    color: COLORS.shell, roughness: 0.25, metalness: 0.05, clearcoat: 1, clearcoatRoughness: 0.15,
  }), [])
  const accent = useMemo(() => new THREE.MeshPhysicalMaterial({
    color: COLORS.accent, roughness: 0.3, metalness: 0.2, clearcoat: 0.8,
  }), [])
  const visor = useMemo(() => new THREE.MeshPhysicalMaterial({
    color: COLORS.visor, roughness: 0.1, metalness: 0.4, clearcoat: 1,
  }), [])
  const eyeMat = useMemo(() => new THREE.MeshStandardMaterial({
    color: COLORS.eye, emissive: COLORS.eye, emissiveIntensity: 2.2, toneMapped: false,
  }), [])
  const glow = useMemo(() => new THREE.MeshStandardMaterial({
    color: COLORS.accent2, emissive: COLORS.accent2, emissiveIntensity: 1.6, toneMapped: false,
  }), [])

  useFrame((state, dt) => {
    const t = state.clock.elapsedTime
    const shy = mood === 'shy'
    const think = mood === 'think'

    // Head and eyes follow the pointer (look up and away while thinking).
    const lookX = think ? 0.25 : shy ? 0 : pointer.x * 0.5
    const lookY = think ? 0.35 : shy ? 0 : pointer.y * 0.35
    head.current.rotation.y = damp(head.current.rotation.y, lookX, 4, dt)
    head.current.rotation.x = damp(head.current.rotation.x, -lookY * 0.6, 4, dt)
    head.current.rotation.z = damp(head.current.rotation.z, think ? 0.18 : 0, 3, dt)
    eyes.current.position.x = damp(eyes.current.position.x, lookX * 0.12, 6, dt)
    eyes.current.position.y = damp(eyes.current.position.y, lookY * 0.08, 6, dt)
    root.current.rotation.y = damp(root.current.rotation.y, pointer.x * 0.25, 2, dt)

    // Blink every few seconds; happy eyes squint.
    const b = blink.current
    b.t += dt
    let eyeScale = mood === 'happy' ? 0.45 : 1
    if (b.t > b.next) {
      const p = (b.t - b.next) / 0.16
      eyeScale *= p < 1 ? Math.abs(1 - 2 * p) * 0.9 + 0.1 : 1
      if (p >= 1) { b.t = 0; b.next = 2 + Math.random() * 3 }
    }
    leftEye.current.scale.y = rightEye.current.scale.y = eyeScale

    // Arms: wave, cover the eyes when shy (hands move in front of the visor), or rest and sway.
    const wave = mood === 'wave' || mood === 'happy'
    const rTargetZ = shy ? -2.55 : wave ? 2.3 + Math.sin(t * 9) * 0.35 : 0.18 + Math.sin(t * 1.6) * 0.05
    const lTargetZ = shy ? 2.55 : -0.18 - Math.sin(t * 1.6 + 1) * 0.05
    armR.current.rotation.z = damp(armR.current.rotation.z, rTargetZ, 7, dt)
    armL.current.rotation.z = damp(armL.current.rotation.z, lTargetZ, 7, dt)
    const ax = shy ? 0.56 : 0.62, ay = shy ? -0.12 : -0.25, az = shy ? 0.62 : 0
    armR.current.position.x = damp(armR.current.position.x, ax, 7, dt)
    armL.current.position.x = damp(armL.current.position.x, -ax, 7, dt)
    armR.current.position.y = armL.current.position.y = damp(armR.current.position.y, ay, 7, dt)
    armR.current.position.z = armL.current.position.z = damp(armR.current.position.z, az, 7, dt)

    // Antenna light pulses (faster while thinking); thinking dots orbit the head.
    const pulse = 1 + Math.sin(t * (think ? 10 : 3)) * 0.18
    antenna.current.scale.setScalar(pulse)
    glow.emissiveIntensity = think ? 2.2 + Math.sin(t * 10) : 1.6
    orbit.current.rotation.y = t * 2.2
    orbit.current.scale.setScalar(damp(orbit.current.scale.x, think ? 1 : 0.0001, 6, dt))
  })

  return (
    <group ref={root} position={[0, -0.35, 0]}>
      {/* body */}
      <RoundedBox args={[1.15, 1.05, 0.85]} radius={0.38} smoothness={8} position={[0, -0.55, 0]} material={shell} />
      <mesh position={[0, -0.5, 0.43]} material={accent}>
        <circleGeometry args={[0.2, 48]} />
      </mesh>
      <mesh position={[0, -0.5, 0.435]}>
        <ringGeometry args={[0.07, 0.1, 48]} />
        <meshStandardMaterial color="#ffffff" emissive="#ffffff" emissiveIntensity={0.6} />
      </mesh>
      {/* arms (pivot at the shoulder) */}
      <group ref={armL} position={[-0.62, -0.25, 0]}>
        <mesh position={[0, -0.32, 0]} material={shell}><capsuleGeometry args={[0.12, 0.42, 8, 16]} /></mesh>
        <mesh position={[0, -0.62, 0]} material={accent}><sphereGeometry args={[0.14, 24, 24]} /></mesh>
      </group>
      <group ref={armR} position={[0.62, -0.25, 0]}>
        <mesh position={[0, -0.32, 0]} material={shell}><capsuleGeometry args={[0.12, 0.42, 8, 16]} /></mesh>
        <mesh position={[0, -0.62, 0]} material={accent}><sphereGeometry args={[0.14, 24, 24]} /></mesh>
      </group>
      {/* head */}
      <group ref={head} position={[0, 0.42, 0]}>
        <RoundedBox args={[1.45, 1.05, 1.0]} radius={0.42} smoothness={8} material={shell} />
        <RoundedBox args={[1.12, 0.66, 0.2]} radius={0.22} smoothness={6} position={[0, -0.02, 0.43]} material={visor} />
        <group ref={eyes} position={[0, 0, 0.545]}>
          <mesh ref={leftEye} position={[-0.24, 0, 0]} material={eyeMat}><capsuleGeometry args={[0.07, 0.12, 8, 16]} /></mesh>
          <mesh ref={rightEye} position={[0.24, 0, 0]} material={eyeMat}><capsuleGeometry args={[0.07, 0.12, 8, 16]} /></mesh>
        </group>
        {/* ears */}
        <mesh position={[-0.76, 0, 0]} rotation={[0, 0, Math.PI / 2]} material={accent}><cylinderGeometry args={[0.2, 0.2, 0.12, 32]} /></mesh>
        <mesh position={[0.76, 0, 0]} rotation={[0, 0, Math.PI / 2]} material={accent}><cylinderGeometry args={[0.2, 0.2, 0.12, 32]} /></mesh>
        {/* antenna */}
        <mesh position={[0, 0.66, 0]} material={shell}><cylinderGeometry args={[0.03, 0.03, 0.3, 12]} /></mesh>
        <mesh ref={antenna} position={[0, 0.86, 0]} material={glow}><sphereGeometry args={[0.09, 24, 24]} /></mesh>
        {/* thinking dots */}
        <group ref={orbit} position={[0, 0.25, 0]}>
          {[0, 1, 2].map((i) => (
            <mesh key={i} position={[Math.cos((i * Math.PI * 2) / 3) * 0.95, 0.15 * i, Math.sin((i * Math.PI * 2) / 3) * 0.95]} material={i === 1 ? glow : eyeMat}>
              <sphereGeometry args={[0.06, 16, 16]} />
            </mesh>
          ))}
        </group>
      </group>
    </group>
  )
}

export default function Robot3D({ mood = 'idle', className = '', interactive = true }) {
  // Wave hello once when the mascot appears.
  const [hello, setHello] = React.useState(true)
  useEffect(() => { const t = setTimeout(() => setHello(false), 2200); return () => clearTimeout(t) }, [])
  const current = hello && mood === 'idle' ? 'wave' : mood

  return (
    <div className={`robot-canvas ${className}`} aria-hidden="true">
      <Canvas dpr={[1, 2]} camera={{ position: [0, 0.2, 5.2], fov: 32 }} gl={{ antialias: true, alpha: true }}
        style={{ pointerEvents: interactive ? 'auto' : 'none' }}>
        <ambientLight intensity={0.55} />
        <directionalLight position={[3, 4, 5]} intensity={1.6} />
        <directionalLight position={[-4, 2, -2]} intensity={0.6} color="#c4b5fd" />
        <Environment resolution={128}>
          <Lightformer intensity={2} position={[0, 3, 3]} scale={[6, 2, 1]} />
          <Lightformer intensity={1.2} color="#a5b4fc" position={[-4, 0, 2]} scale={[2, 4, 1]} />
          <Lightformer intensity={1} color="#fbcfe8" position={[4, 0, 2]} scale={[2, 4, 1]} />
        </Environment>
        <Float speed={2} rotationIntensity={0.15} floatIntensity={0.6}>
          <Robot mood={current} />
        </Float>
        <ContactShadows position={[0, -1.55, 0]} opacity={0.28} scale={5} blur={2.6} far={3} color="#4c1d95" />
      </Canvas>
    </div>
  )
}
