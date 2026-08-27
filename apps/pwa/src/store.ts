import { create } from 'zustand'

export type ConsoleView =
  | 'console' | 'workshop' | 'assembly' | 'chemicals' | 'lab' | 'video' | 'games' | 'skills'

export type AssistantState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'offline'

export interface Turn {
  id: string
  role: 'user' | 'jarvis'
  text: string
  ts: number
  streaming?: boolean
}

export interface Activity {
  id: string
  kind: string
  tool?: string
  ts: number
}

export interface ConfirmReq {
  id: string
  tool: string
  server: string
  args: Record<string, unknown>
  risk: 'low' | 'medium' | 'high'
  reason: string
}

interface Store {
  state: AssistantState
  connected: boolean
  turns: Turn[]
  confirm: ConfirmReq | null
  tokensIn: number
  tokensOut: number
  latencyMs: number
  tools: string[]
  userName: string | null
  activity: Activity[]
  liveMode: boolean
  view: ConsoleView

  pushActivity: (a: Omit<Activity, 'id' | 'ts'>) => void
  setView: (v: ConsoleView) => void
  setLiveMode: (v: boolean) => void
  setUserName: (n: string | null) => void
  setState: (s: AssistantState) => void
  setConnected: (c: boolean) => void
  pushUser: (text: string) => void
  startJarvis: () => string
  appendJarvis: (id: string, delta: string) => void
  endJarvis: (id: string) => void
  setConfirm: (c: ConfirmReq | null) => void
  setUsage: (i: number, o: number) => void
  setLatency: (ms: number) => void
  setTools: (t: string[]) => void
  clear: () => void
}

const MAX_TURNS = 60
const uid = () => Math.random().toString(36).slice(2, 10)

export const useStore = create<Store>((set) => ({
  state: 'idle',
  connected: false,
  turns: [],
  confirm: null,
  tokensIn: 0,
  tokensOut: 0,
  latencyMs: 0,
  tools: [],
  userName: null,
  activity: [],
  liveMode: false,
  view: 'console',

  setView: (v) => set({ view: v }),
  pushActivity: (a) =>
    set((st) => ({
      activity: [...st.activity, { ...a, id: uid(), ts: Date.now() }].slice(-40),
    })),
  setLiveMode: (v) => set({ liveMode: v }),
  setUserName: (n) => set({ userName: n }),
  setState: (s) => set({ state: s }),
  setConnected: (c) => set((st) => ({ connected: c, state: c ? st.state : 'offline' })),

  pushUser: (text) =>
    set((st) => {
      const turn: Turn = { id: uid(), role: 'user', text, ts: Date.now() }
      return { turns: [...st.turns, turn].slice(-MAX_TURNS) }
    }),

  startJarvis: () => {
    const id = uid()
    set((st) => {
      const turn: Turn = { id, role: 'jarvis', text: '', ts: Date.now(), streaming: true }
      return { turns: [...st.turns, turn].slice(-MAX_TURNS) }
    })
    return id
  },

  appendJarvis: (id, delta) =>
    set((st) => ({
      turns: st.turns.map((t) => (t.id === id ? { ...t, text: t.text + delta } : t)),
    })),

  endJarvis: (id) =>
    set((st) => ({
      turns: st.turns.map((t) => (t.id === id ? { ...t, streaming: false } : t)),
    })),

  setConfirm: (c) => set({ confirm: c }),
  setUsage: (i, o) => set((st) => ({ tokensIn: st.tokensIn + i, tokensOut: st.tokensOut + o })),
  setLatency: (ms) => set({ latencyMs: ms }),
  setTools: (t) => set({ tools: t }),
  clear: () => set({ turns: [], tokensIn: 0, tokensOut: 0 }),
}))
