import { create } from 'zustand'
import { api, subscribe } from './api'
import type { Analysis, BranchInfo, RunInfo, SwarmEvent, Trace } from './types'

// Shared app state. Workers may ADD fields/actions for their feature; do not rename existing ones.
export interface AppState {
  run: RunInfo | null
  events: Record<string, SwarmEvent> // all branches, by id
  analyses: Record<string, Analysis> // by branch_id (live, full)
  branches: Record<string, BranchInfo>

  viewBranch: string // branch shown in the main graph
  compareBranch: string | null // counterfactual shown next to `main` in compare mode

  // time travel: show the viewed branch as of this seq (null = live / latest)
  cursor: number | null
  cursorAnalysis: Analysis | null // analysis of viewBranch with upto_seq = cursor (null when live)
  playing: boolean
  speed: number // events per second during playback

  selectedEventId: string | null
  trace: Trace | null
  traceDepth: number // how many trace steps are revealed (progressive backward tracing)
  rollbackTarget: string | null // event id whose rollback preview is open

  sideTab: 'event' | 'trace' | 'metrics' // right panel tab
  showTechnical: boolean // graph: show bookkeeping events (checkpoints, message_received, memory reads)

  startDemo: (injectError?: boolean) => Promise<void>
  startRun: (opts: RunOptions) => Promise<void>
  openRun: (runId: string) => Promise<void>
  set: (patch: Partial<AppState>) => void
}

export interface RunOptions { fault: string | null; autoheal: boolean; llm: 'mock' | 'claude' }

let unsubscribe: (() => void) | null = null

export const useApp = create<AppState>((set, get) => ({
  run: null, events: {}, analyses: {}, branches: {},
  viewBranch: 'main', compareBranch: null,
  cursor: null, cursorAnalysis: null, playing: false, speed: 2,
  selectedEventId: null, trace: null, traceDepth: 0, rollbackTarget: null,
  sideTab: 'event', showTechnical: false,

  set: (patch) => set(patch),

  startDemo: async (injectError = true) => {
    const run = await api.startDemo({ inject_error: injectError })
    await get().openRun(run.run_id)
  },

  startRun: async ({ fault, autoheal, llm }) => {
    const run = await api.startDemo({ inject_error: fault != null, fault: fault ?? undefined, autoheal, llm })
    await get().openRun(run.run_id)
  },

  openRun: async (runId) => {
    unsubscribe?.()
    set({
      run: null, events: {}, analyses: {}, branches: {}, viewBranch: 'main', compareBranch: null,
      cursor: null, cursorAnalysis: null, playing: false, selectedEventId: null, trace: null, traceDepth: 0, rollbackTarget: null,
    })
    // The stream replays history first, so it alone is enough to converge.
    unsubscribe = subscribe(runId, {
      event: (e) => set((s) => ({ events: { ...s.events, [e.id]: e } })),
      analysis: (a) => set((s) => ({ analyses: { ...s.analyses, [a.branch_id]: a } })),
      branch: (b) => set((s) => ({ branches: { ...s.branches, [b.branch_id]: b } })),
      // Autopilot: when the system moves on to a healed branch, show it (the reader can still go back to main).
      run: (r) => set((s) => (r.active_branch !== (s.run?.active_branch ?? 'main') && r.active_branch !== 'main'
        ? { run: r, viewBranch: r.active_branch, compareBranch: null, cursor: null, cursorAnalysis: null }
        : { run: r })),
    })
  },
}))

/** Events of one branch sorted by seq. */
export const branchEvents = (events: Record<string, SwarmEvent>, branch: string) =>
  Object.values(events).filter((e) => e.branch_id === branch).sort((a, b) => a.seq - b.seq)
