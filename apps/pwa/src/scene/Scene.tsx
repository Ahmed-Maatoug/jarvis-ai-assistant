import { Suspense } from 'react'
import { Canvas } from '@react-three/fiber'
import { Bloom, ChromaticAberration, EffectComposer, Vignette } from '@react-three/postprocessing'
import { BlendFunction } from 'postprocessing'
import * as THREE from 'three'
import Reactor from './Reactor'
import Starfield from './Starfield'
import type { AssistantState } from '../store'

export default function Scene({ level, state }: { level: number; state: AssistantState }) {
  return (
    <Canvas
      className="absolute inset-0"
      dpr={[1, 2]}
      gl={{ antialias: true, alpha: false, powerPreference: 'high-performance' }}
      camera={{ position: [0, 0, 8.5], fov: 46 }}
      onCreated={({ gl, scene }) => {
        gl.setClearColor(new THREE.Color('#00060a'), 1)
        scene.fog = new THREE.FogExp2('#00060a', 0.018)
      }}
    >
      <Suspense fallback={null}>
        <ambientLight intensity={0.15} />
        <Starfield />
        <Reactor level={level} state={state} />
        <EffectComposer multisampling={0}>
          {/* Bloom is doing the heavy lifting — the additive materials are
              deliberately over-bright so they blow out into real glow. */}
          <Bloom
            intensity={1.35}
            luminanceThreshold={0.16}
            luminanceSmoothing={0.32}
            mipmapBlur
            radius={0.72}
          />
          <ChromaticAberration
            blendFunction={BlendFunction.NORMAL}
            offset={new THREE.Vector2(0.0007, 0.0009)}
            radialModulation
            modulationOffset={0.28}
          />
          <Vignette eskil={false} offset={0.24} darkness={0.82} />
        </EffectComposer>
      </Suspense>
    </Canvas>
  )
}
