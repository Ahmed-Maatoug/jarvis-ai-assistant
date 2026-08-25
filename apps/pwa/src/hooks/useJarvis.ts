import { useCallback, useEffect, useRef } from 'react'
import { useStore } from '../store'
import { detectSurface } from '../surface'
import { base64ToObjectUrl, useAudioQueue } from './useAudioQueue'

/* One WebSocket to jarvis-core, auto-reconnecting with backoff.
   Protocol matches apps/core/src/jarvis_core/api/ws.py. */

function socketUrl(): string {
  const env = import.meta.env.VITE_JARVIS_WS as string | undefined
  if (env) return env
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${location.host}/ws`
}

export function useJarvis() {
  const ws = useRef<WebSocket | null>(null)
  const streamId = useRef<string | null>(null)
  const sentAt = useRef(0)
  const retry = useRef(0)
  const closed = useRef(false)

  // Pull actions off the store directly rather than subscribing to state.
  // Subscribing here would re-render this hook on every token that streams in,
  // for no benefit — the actions are stable for the life of the store.
  const {
    setConnected,
    setState,
    pushUser,
    startJarvis,
    appendJarvis,
    endJarvis,
    setConfirm,
    setUsage,
    setLatency,
    setUserName,
    pushActivity,
  } = useStore.getState()

  const onSpeakingChange = useCallback(
    (speaking: boolean) => {
      // Only step down to idle when core isn't still working.
      if (speaking) setState('speaking')
      else if (useStore.getState().state === 'speaking') setState('idle')
    },
    [setState],
  )

  const audio = useAudioQueue(onSpeakingChange)

  const connect = useCallback(() => {
    if (closed.current) return
    let sock: WebSocket
    try {
      sock = new WebSocket(socketUrl())
    } catch {
      retry.current += 1
      setTimeout(connect, Math.min(1000 * 2 ** retry.current, 15000))
      return
    }
    ws.current = sock

    sock.onopen = () => {
      retry.current = 0
      setConnected(true)
      setState('idle')
      // Opt in to audio: the desktop voice client speaks locally and must not
      // receive these, or every reply would play twice.
      sock.send(
        JSON.stringify({
          type: 'hello',
          wants_audio: true,
          locale: localStorage.getItem('jarvis.lang') ?? 'en',
          role: detectSurface(),
        }),
      )
    }

    sock.onclose = () => {
      setConnected(false)
      if (closed.current) return
      retry.current += 1
      setTimeout(connect, Math.min(1000 * 2 ** retry.current, 15000))
    }

    sock.onerror = () => sock.close()

    sock.onmessage = (ev) => {
      let msg: Record<string, unknown>
      try {
        msg = JSON.parse(ev.data as string)
      } catch {
        return
      }

      switch (msg.type) {
        case 'ready': {
          if (typeof msg.user_name === 'string') setUserName(msg.user_name)
          break
        }
        case 'user_said': {
          // Someone asked from another surface — mirror it so this screen
          // shows the whole conversation, not just half of it.
          pushUser(String(msg.text ?? ''))
          setState('thinking')
          break
        }
        case 'text_delta': {
          if (!streamId.current) {
            streamId.current = startJarvis()
            setLatency(Date.now() - sentAt.current)
          }
          appendJarvis(streamId.current, String(msg.text ?? ''))
          break
        }
        case 'audio': {
          const b64 = msg.b64 as string | undefined
          if (b64) {
            audio.push({
              seq: Number(msg.seq ?? 0),
              url: base64ToObjectUrl(b64, String(msg.mime ?? 'audio/mpeg')),
            })
          }
          break
        }
        case 'navigate': {
          // Jarvis asked to be looked at. Honouring this is what makes his
          // "it's on screen" statements true instead of guesses.
          const v = String(msg.view ?? '')
          if (['console', 'workshop', 'assembly', 'chemicals', 'lab', 'video', 'skills'].includes(v)) {
            useStore.getState().setView(v as never)
          }
          break
        }
        case 'activity': {
          pushActivity({ kind: String(msg.kind ?? ''), tool: msg.tool as string | undefined })
          break
        }
        case 'confirmation_request': {
          setConfirm(msg.req as never)
          break
        }
        case 'final': {
          if (streamId.current) {
            endJarvis(streamId.current)
          } else if (msg.text) {
            const id = startJarvis()
            appendJarvis(id, String(msg.text))
            endJarvis(id)
          }
          streamId.current = null
          setUsage(Number(msg.input_tokens ?? 0), Number(msg.output_tokens ?? 0))
          // Don't force idle here: audio may still be playing.
          if (useStore.getState().state === 'thinking') setState('idle')
          break
        }
        case 'error': {
          setState('idle')
          break
        }
      }
    }
  }, [
    appendJarvis,
    audio,
    endJarvis,
    setConfirm,
    setConnected,
    setLatency,
    setState,
    setUsage,
    setUserName,
    startJarvis,
    pushActivity,
  ])

  useEffect(() => {
    closed.current = false
    connect()
    return () => {
      closed.current = true
      ws.current?.close()
    }
  }, [connect])

  const send = useCallback(
    (text: string, locale = 'en') => {
      const sock = ws.current
      if (!sock || sock.readyState !== WebSocket.OPEN || !text.trim()) return
      audio.reset()
      pushUser(text)
      setState('thinking')
      streamId.current = null
      sentAt.current = Date.now()
      sock.send(JSON.stringify({ type: 'user_text', text, locale }))
    },
    [audio, pushUser, setState],
  )

  const respond = useCallback(
    (id: string, decision: 'approve' | 'deny' | 'approve_session') => {
      ws.current?.send(JSON.stringify({ type: 'confirmation_response', id, decision }))
      setConfirm(null)
    },
    [setConfirm],
  )

  /** User talked over Jarvis: stop local playback and stop server synthesis. */
  const bargeIn = useCallback(() => {
    audio.stop()
    const sock = ws.current
    if (sock?.readyState === WebSocket.OPEN) {
      sock.send(JSON.stringify({ type: 'barge_in' }))
    }
  }, [audio])

  return {
    send,
    respond,
    unlockAudio: audio.unlock,
    bargeIn,
    isSpeaking: audio.isPlaying,
  }
}
