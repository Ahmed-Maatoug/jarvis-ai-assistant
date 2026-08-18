import { useCallback, useMemo, useRef } from 'react'

/* Plays reply audio strictly in sentence order.

   Core synthesizes sentences concurrently, so clips can arrive out of order —
   sentence 3 may be short and finish before sentence 2. Playing on arrival
   would scramble the reply, so late arrivals are held until their turn. */

interface Pending {
  seq: number
  url: string
}

export function useAudioQueue(onSpeakingChange?: (speaking: boolean) => void) {
  const held = useRef<Map<number, string>>(new Map())
  const next = useRef(0)
  const playing = useRef(false)
  const el = useRef<HTMLAudioElement | null>(null)
  const unlocked = useRef(false)

  const playNext = useCallback(() => {
    const url = held.current.get(next.current)
    if (url === undefined) {
      if (playing.current) {
        playing.current = false
        onSpeakingChange?.(false)
      }
      return
    }
    held.current.delete(next.current)
    next.current += 1

    if (!el.current) el.current = new Audio()
    const audio = el.current
    audio.src = url
    playing.current = true
    onSpeakingChange?.(true)

    let advanced = false
    const advance = () => {
      if (advanced) return
      advanced = true
      URL.revokeObjectURL(url)
      playNext()
    }
    audio.onended = advance
    audio.onerror = advance
    void audio.play().catch((err: DOMException) => {
      // An AbortError means something interrupted this clip, not that audio is
      // blocked — retry once rather than dropping the sentence silently.
      if (err?.name === 'AbortError' && !advanced) {
        void audio.play().catch(advance)
        return
      }
      advance()
    })
  }, [onSpeakingChange])

  const push = useCallback(
    ({ seq, url }: Pending) => {
      held.current.set(seq, url)
      if (!playing.current) playNext()
    },
    [playNext],
  )

  const reset = useCallback(() => {
    held.current.forEach((u) => URL.revokeObjectURL(u))
    held.current.clear()
    next.current = 0
    playing.current = false
    if (el.current) {
      el.current.pause()
      el.current.src = ''
    }
    onSpeakingChange?.(false)
  }, [onSpeakingChange])

  /** Cut playback immediately — the user interrupted. */
  const stop = useCallback(() => {
    held.current.forEach((u) => URL.revokeObjectURL(u))
    held.current.clear()
    if (el.current) {
      el.current.pause()
      el.current.onended = null
      el.current.onerror = null
      el.current.src = ''
    }
    playing.current = false
    onSpeakingChange?.(false)
  }, [onSpeakingChange])

  const isPlaying = useCallback(() => playing.current, [])

  /** Satisfy the browser's autoplay gesture requirement. Call on first tap.
   *
   * Uses a throwaway element, never the playback one. Sharing them meant this
   * function's own pause() could land after a real reply had started playing,
   * aborting it — the reply arrived, was decoded, and was silently killed by
   * the unlock that was supposed to enable it. */
  const unlock = useCallback(() => {
    if (unlocked.current) return
    unlocked.current = true
    // 50ms of silent WAV. WAV rather than MP3 because every browser decodes
    // it, and a primer that fails to load never satisfies the gesture.
    const primer = new Audio('data:audio/wav;base64,UklGRkQDAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YSADAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==')
    primer.volume = 0
    void primer.play().catch(() => {
      // Blocked without a gesture; the next real tap will succeed.
      unlocked.current = false
    })
  }, [])

  // Memoised deliberately: this object is a dependency of the hook that owns
  // the WebSocket. Returning a fresh literal each render made that effect
  // re-run every render, closing and reopening the socket continuously so it
  // never stayed connected.
  return useMemo(
    () => ({ push, reset, unlock, stop, isPlaying }),
    [push, reset, unlock, stop, isPlaying],
  )
}

export function base64ToObjectUrl(b64: string, mime: string): string {
  const bin = atob(b64)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  return URL.createObjectURL(new Blob([bytes], { type: mime }))
}
