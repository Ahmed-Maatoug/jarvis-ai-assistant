import { useCallback, useEffect, useRef, useState } from 'react'

/* Hands-free conversation.

   Push-to-talk is a button you hold; this is a conversation you have. The mic
   stays open, an energy gate with an adaptive noise floor decides when you have
   started and stopped speaking, and each utterance is submitted automatically
   on a trailing silence.

   Why an energy gate rather than a neural VAD: a neural model would be more
   robust in noise, but it means shipping a WASM runtime and model weights to
   the phone, and it fails closed when that load fails. This calibrates to
   whatever room you're in during the first second and has no dependencies.

   Barge-in: while Jarvis is speaking we keep listening, and sustained speech
   above the gate cancels playback so you can cut him off mid-sentence the way
   you would a person. The threshold is raised while he talks so his own voice
   leaking through the speakers doesn't trigger it.
*/

const FRAME_MS = 50
const CALIBRATION_MS = 900
const SILENCE_HANGOVER_MS = 850 // trailing quiet that ends an utterance
const MIN_SPEECH_MS = 320 // shorter than this is a cough, not a sentence
const MAX_UTTERANCE_MS = 30_000
const BARGE_IN_MS = 400 // sustained speech needed to interrupt Jarvis

export type ListenState = 'off' | 'calibrating' | 'idle' | 'speaking'

interface Options {
  onUtterance: (blob: Blob) => void
  onBargeIn?: () => void
  isAssistantSpeaking?: () => boolean
}

function pickMimeType(): string {
  for (const c of ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(c)) return c
  }
  return ''
}

export function useConversation({ onUtterance, onBargeIn, isAssistantSpeaking }: Options) {
  const [state, setState] = useState<ListenState>('off')
  const [level, setLevel] = useState(0)
  const [error, setError] = useState<string | null>(null)

  const streamRef = useRef<MediaStream | null>(null)
  const ctxRef = useRef<AudioContext | null>(null)
  const recRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const timerRef = useRef<number | null>(null)

  // Gate state kept in refs: this runs every 50ms and must not re-render.
  const noiseFloor = useRef(0.01)
  const speaking = useRef(false)
  const speechMs = useRef(0)
  const silenceMs = useRef(0)
  const elapsed = useRef(0)
  const loudWhileAssistant = useRef(0)

  const cbs = useRef({ onUtterance, onBargeIn, isAssistantSpeaking })
  useEffect(() => {
    cbs.current = { onUtterance, onBargeIn, isAssistantSpeaking }
  }, [onUtterance, onBargeIn, isAssistantSpeaking])

  const stop = useCallback(() => {
    if (timerRef.current) window.clearInterval(timerRef.current)
    timerRef.current = null
    try {
      if (recRef.current && recRef.current.state !== 'inactive') recRef.current.stop()
    } catch {
      /* already stopped */
    }
    recRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    void ctxRef.current?.close().catch(() => {})
    ctxRef.current = null
    speaking.current = false
    setLevel(0)
    setState('off')
  }, [])

  useEffect(() => stop, [stop])

  /** Cut the current utterance and hand it over. */
  const flushUtterance = useCallback(() => {
    const rec = recRef.current
    if (!rec || rec.state === 'inactive') return
    const mime = rec.mimeType
    rec.onstop = () => {
      const blob = new Blob(chunksRef.current, { type: mime })
      chunksRef.current = []
      if (blob.size > 2000) cbs.current.onUtterance(blob)
      // Immediately re-arm so the next sentence isn't missed.
      if (streamRef.current) {
        try {
          const next = new MediaRecorder(streamRef.current, mime ? { mimeType: mime } : undefined)
          next.ondataavailable = (e) => {
            if (e.data.size > 0) chunksRef.current.push(e.data)
          }
          next.start()
          recRef.current = next
        } catch {
          /* stream died */
        }
      }
    }
    rec.stop()
  }, [])

  const start = useCallback(async () => {
    if (streamRef.current) return
    if (!navigator.mediaDevices?.getUserMedia) {
      setError(
        location.protocol === 'https:'
          ? 'This browser has no microphone API.'
          : 'Microphone needs HTTPS. Open the https:// address.',
      )
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
      streamRef.current = stream
      setError(null)

      const ac = new AudioContext()
      ctxRef.current = ac
      const analyser = ac.createAnalyser()
      analyser.fftSize = 1024
      analyser.smoothingTimeConstant = 0.6
      ac.createMediaStreamSource(stream).connect(analyser)
      const buf = new Uint8Array(analyser.frequencyBinCount)

      const mime = pickMimeType()
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
      chunksRef.current = []
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data)
      }
      rec.start()
      recRef.current = rec

      noiseFloor.current = 0.01
      speaking.current = false
      speechMs.current = 0
      silenceMs.current = 0
      elapsed.current = 0
      loudWhileAssistant.current = 0
      setState('calibrating')

      timerRef.current = window.setInterval(() => {
        analyser.getByteTimeDomainData(buf)
        let sum = 0
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128
          sum += v * v
        }
        const rms = Math.sqrt(sum / buf.length)
        setLevel((p) => p + (Math.min(1, rms * 3.2) - p) * 0.3)

        elapsed.current += FRAME_MS

        // Learn the room before gating anything.
        if (elapsed.current <= CALIBRATION_MS) {
          noiseFloor.current = noiseFloor.current * 0.8 + rms * 0.2
          if (elapsed.current > CALIBRATION_MS - FRAME_MS) setState('idle')
          return
        }

        const assistantTalking = cbs.current.isAssistantSpeaking?.() ?? false
        // Raise the bar while Jarvis talks so his own audio can't trip the gate.
        const gate = Math.max(
          noiseFloor.current * (assistantTalking ? 5.5 : 2.6) + 0.012,
          assistantTalking ? 0.075 : 0.022,
        )
        const loud = rms > gate

        if (assistantTalking) {
          loudWhileAssistant.current = loud ? loudWhileAssistant.current + FRAME_MS : 0
          if (loudWhileAssistant.current >= BARGE_IN_MS) {
            loudWhileAssistant.current = 0
            cbs.current.onBargeIn?.()
          }
        } else {
          loudWhileAssistant.current = 0
          // Track the noise floor during genuine quiet so the gate follows the room.
          if (!loud && !speaking.current) {
            noiseFloor.current = noiseFloor.current * 0.995 + rms * 0.005
          }
        }

        if (loud) {
          silenceMs.current = 0
          speechMs.current += FRAME_MS
          if (!speaking.current && speechMs.current >= MIN_SPEECH_MS) {
            speaking.current = true
            setState('speaking')
          }
        } else if (speaking.current) {
          silenceMs.current += FRAME_MS
          if (silenceMs.current >= SILENCE_HANGOVER_MS) {
            speaking.current = false
            speechMs.current = 0
            silenceMs.current = 0
            setState('idle')
            flushUtterance()
          }
        } else {
          speechMs.current = Math.max(0, speechMs.current - FRAME_MS)
        }

        // Don't let a long monologue grow unbounded.
        if (speaking.current && speechMs.current > MAX_UTTERANCE_MS) {
          speaking.current = false
          speechMs.current = 0
          setState('idle')
          flushUtterance()
        }
      }, FRAME_MS)
    } catch {
      setError('Microphone permission denied.')
      stop()
    }
  }, [flushUtterance, stop])

  return { state, level, error, start, stop, active: state !== 'off' }
}
