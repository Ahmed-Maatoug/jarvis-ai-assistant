import { useCallback, useEffect, useRef, useState } from 'react'

/* Microphone capture: drives the reactor visualiser AND records audio for
   transcription, from a single getUserMedia stream so the browser only shows
   one permission prompt.

   Transcription happens server-side (POST /api/stt). The Web Speech API would
   avoid the round-trip but is unavailable on iOS Safari and weak outside
   English, and Jarvis has to work in Arabic.

   getUserMedia requires a secure origin, so over LAN this needs the HTTPS dev
   server. On plain HTTP `granted` comes back false and the UI says so rather
   than failing silently. */

function pickMimeType(): string {
  const candidates = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/mp4', // Safari
    'audio/ogg;codecs=opus',
  ]
  for (const c of candidates) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(c)) return c
  }
  return ''
}

export interface Transcript {
  text: string
  language: string
}

export function useMicrophone() {
  const [level, setLevel] = useState(0)
  const [granted, setGranted] = useState<boolean | null>(null)
  const [recording, setRecording] = useState(false)
  const [transcribing, setTranscribing] = useState(false)

  const streamRef = useRef<MediaStream | null>(null)
  const ctxRef = useRef<AudioContext | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const rafRef = useRef(0)

  const teardown = useCallback(() => {
    cancelAnimationFrame(rafRef.current)
    recorderRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    void ctxRef.current?.close().catch(() => {})
    ctxRef.current = null
    setLevel(0)
  }, [])

  useEffect(() => teardown, [teardown])

  const start = useCallback(async () => {
    if (recorderRef.current) return
    if (!navigator.mediaDevices?.getUserMedia) {
      setGranted(false)
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
      setGranted(true)
      streamRef.current = stream

      // --- visualiser ---
      const ac = new AudioContext()
      ctxRef.current = ac
      const analyser = ac.createAnalyser()
      analyser.fftSize = 1024
      analyser.smoothingTimeConstant = 0.75
      ac.createMediaStreamSource(stream).connect(analyser)
      const buf = new Uint8Array(analyser.frequencyBinCount)
      const tick = () => {
        analyser.getByteTimeDomainData(buf)
        let sum = 0
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128
          sum += v * v
        }
        const rms = Math.sqrt(sum / buf.length)
        // Quiet speech should still visibly move the core.
        setLevel((p) => p + (Math.min(1, rms * 3.2) - p) * 0.28)
        rafRef.current = requestAnimationFrame(tick)
      }
      tick()

      // --- recorder ---
      const mimeType = pickMimeType()
      const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
      chunksRef.current = []
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data)
      }
      rec.start()
      recorderRef.current = rec
      setRecording(true)
    } catch {
      setGranted(false)
      teardown()
    }
  }, [teardown])

  /** Stop recording and transcribe. Returns null if nothing usable was said. */
  const stopAndTranscribe = useCallback(async (): Promise<Transcript | null> => {
    const rec = recorderRef.current
    if (!rec) return null

    const blob = await new Promise<Blob>((resolve) => {
      rec.onstop = () => resolve(new Blob(chunksRef.current, { type: rec.mimeType }))
      if (rec.state !== 'inactive') rec.stop()
      else resolve(new Blob(chunksRef.current, { type: rec.mimeType }))
    })

    setRecording(false)
    teardown()

    // Sub-half-second blobs are almost always an accidental tap.
    if (blob.size < 2000) return null

    setTranscribing(true)
    try {
      const form = new FormData()
      form.append('audio', blob, 'speech.webm')
      const res = await fetch('/api/stt', { method: 'POST', body: form })
      if (!res.ok) return null
      const data = (await res.json()) as Transcript
      return data.text?.trim() ? data : null
    } catch {
      return null
    } finally {
      setTranscribing(false)
    }
  }, [teardown])

  const cancel = useCallback(() => {
    const rec = recorderRef.current
    if (rec && rec.state !== 'inactive') rec.stop()
    setRecording(false)
    teardown()
  }, [teardown])

  return { level, granted, recording, transcribing, start, stopAndTranscribe, cancel }
}
