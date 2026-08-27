import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Scene from './scene/Scene'
import {
  ActivityLog,
  BootSequence,
  Brackets,
  CommandBar,
  ConfirmDialog,
  StatusRail,
  Transcript,
} from './components/HUD'
import Skills from './components/Skills'
import TvView from './components/TvView'
import AssemblyViewer, { isAssemblyTool } from './components/AssemblyViewer'
import Chemicals from './components/Chemicals'
import LabViewer from './components/LabViewer'
import Games from './components/Games'
import VideoStudio from './components/VideoStudio'
import Workshop from './components/Workshop'
import { useBuildWatch } from './hooks/useBuildWatch'
import { useJarvis } from './hooks/useJarvis'
import { useConversation } from './hooks/useConversation'
import { applySurface, detectSurface } from './surface'
import { useStore } from './store'

const SURFACE = detectSurface()
applySurface(SURFACE)

export default function App() {
  const { i18n } = useTranslation()
  const [booted, setBooted] = useState(false)
  const [busy, setBusy] = useState(false)
  // View lives in the store so Jarvis can drive it over the socket.
  const view = useStore((s) => s.view)
  const setView = useStore((s) => s.setView)

  /* When Jarvis assembles something, bring the workshop to the front. You are
     looking at the console while you talk to him, so a build that only shows
     up on a tab you are not on may as well not have happened. */
  const activity = useStore((s) => s.activity)
  useEffect(() => {
    const last = activity[activity.length - 1]
    if (last && last.kind === 'tool_result' && isAssemblyTool(last.tool)) {
      setView('assembly')
    }
  }, [activity])
  const isTv = SURFACE === 'tv'

  useBuildWatch()
  const { send, respond, unlockAudio, bargeIn, isSpeaking } = useJarvis()
  const { state, confirm, liveMode, setLiveMode, setState, pushActivity } = useStore()

  // An utterance ended — transcribe it and hand it to Jarvis.
  const onUtterance = useCallback(
    async (blob: Blob) => {
      setBusy(true)
      setState('thinking')
      try {
        const form = new FormData()
        form.append('audio', blob, 'speech.webm')
        const res = await fetch('/api/stt', { method: 'POST', body: form })
        if (!res.ok) {
          setState('idle')
          return
        }
        const { text, language } = (await res.json()) as { text: string; language: string }
        if (!text?.trim()) {
          setState('idle')
          return
        }
        send(text, language || i18n.language)
      } catch {
        setState('idle')
      } finally {
        setBusy(false)
      }
    },
    [i18n.language, send, setState],
  )

  const onBargeIn = useCallback(() => {
    bargeIn()
    pushActivity({ kind: 'interrupted' })
  }, [bargeIn, pushActivity])

  const convo = useConversation({ onUtterance, onBargeIn, isAssistantSpeaking: isSpeaking })

  const toggleLive = useCallback(() => {
    unlockAudio() // iOS needs a gesture before audio may play
    if (convo.active) {
      convo.stop()
      setLiveMode(false)
      setState('idle')
    } else {
      void convo.start()
      setLiveMode(true)
    }
  }, [convo, setLiveMode, setState, unlockAudio])

  // Reflect the mic gate in the reactor unless core is mid-turn.
  useEffect(() => {
    if (!convo.active || busy) return
    if (convo.state === 'speaking') setState('listening')
    else if (useStore.getState().state === 'listening') setState('idle')
  }, [convo.active, convo.state, busy, setState])

  const idlePulse = state === 'thinking' ? 0.28 : state === 'speaking' ? 0.45 : 0.06
  const reactorLevel = convo.state === 'speaking' ? Math.max(convo.level, 0.1) : idlePulse

  return (
    <main className="relative h-full w-full overflow-hidden bg-void select-none">
      <Scene level={reactorLevel} state={state} />

      <div className="crt-overlay" />

      {isTv ? (
        <TvView />
      ) : (
        <>
          <Brackets />
          <StatusRail view={view} onView={setView} />
          {view === 'workshop' ? (
            <Workshop
              onAsk={(q) => {
                unlockAudio()
                setView('console')
                send(q, i18n.language)
              }}
            />
          ) : view === 'assembly' ? (
            <AssemblyViewer />
          ) : view === 'chemicals' ? (
            <Chemicals />
          ) : view === 'lab' ? (
            <LabViewer />
          ) : view === 'video' ? (
            <VideoStudio />
          ) : view === 'games' ? (
            <Games />
          ) : view === 'skills' ? (
            <Skills />
          ) : (
            <>
              <ActivityLog />
              <Transcript />
            </>
          )}
          <CommandBar
            onSend={(text) => {
              unlockAudio()
              send(text, i18n.language)
            }}
            onToggleLive={toggleLive}
            live={liveMode && convo.active}
            listenState={convo.state}
            error={convo.error}
            busy={busy}
          />
        </>
      )}

      {confirm && !isTv && <ConfirmDialog req={confirm} onRespond={respond} />}
      {!booted && <BootSequence onDone={() => setBooted(true)} />}
    </main>
  )
}
