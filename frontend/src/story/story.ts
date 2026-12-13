// Shared derivations for the story components: everything is computed from the run data in the store.
import { api } from '../api'
import { branchEvents, useApp, type AppState } from '../store'
import type { EventStatus, EventType, SwarmEvent } from '../types'

const TYPE_LABEL: Record<EventType, string> = {
  llm_call: 'consulta al modelo',
  llm_response: 'respuesta del modelo',
  tool_call: 'usa una herramienta',
  tool_response: 'resultado de una herramienta',
  message_sent: 'envía un mensaje',
  message_received: 'recibe un mensaje',
  memory_read: 'lee la memoria compartida',
  memory_write: 'guarda en la memoria compartida',
  checkpoint: 'punto de guardado',
  evaluation: 'evaluación',
}

export const TECHNICAL: EventType[] = ['checkpoint', 'message_received', 'memory_read']

/** One human sentence for an event: the backend summary, or a readable fallback. */
export const eventText = (e: SwarmEvent) => e.summary || `${e.agent_id} · ${TYPE_LABEL[e.type]} · ${e.key}`

export const fmt = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v))

export const isRoot = (s: EventStatus | undefined) => s === 'root_candidate' || s === 'root_confirmed'

/** Everything the banner and the stepper need, derived from the `main` branch and its counterfactuals. */
export function deriveStory(s: AppState) {
  const main = s.analyses.main
  const mainEvents = branchEvents(s.events, 'main')
  const detection = main?.detections.map((id) => s.events[id]).find(Boolean) ?? null
  const rootCause = main?.root_causes.find((r) => r.confirmed) ?? main?.root_causes[0] ?? null
  const root = rootCause ? s.events[rootCause.event_id] ?? null : null

  const statusOf = (e: SwarmEvent) => main?.events[e.id]?.status
  const chainEvents = mainEvents.filter((e) => isRoot(statusOf(e)) || statusOf(e) === 'propagated')
  const chain = chainEvents.map((e) => e.agent_id).filter((a, i, arr) => a !== arr[i - 1])
  const affected = mainEvents.filter((e) => statusOf(e) === 'propagated').length
  const suspects = mainEvents.filter((e) => statusOf(e) === 'suspect').length

  const cfs = Object.values(s.branches).filter((b) => b.branch_id !== 'main')
  const cf = cfs.find((b) => b.branch_id === s.compareBranch) ?? cfs[cfs.length - 1] ?? null
  const cfEvents = cf ? branchEvents(s.events, cf.branch_id) : []
  const intervened = cfEvents.find((e) => e.intervention)
  // Describe the fix by the original step it replaced; the intervened event's own summary talks about the intervention.
  const fixed = mainEvents.find((e) => e.key === intervened?.key) ?? intervened ?? null
  const reused = cfEvents.filter((e) => e.reused_from).length
  const reexecuted = cfEvents.filter((e) => !e.reused_from).length
  // The same check that failed in main, re-run in the counterfactual.
  const recheck = detection ? cfEvents.find((e) => e.key === detection.key) ?? null : null
  const recheckPassed = recheck ? !recheck.error && recheck.eval?.passed !== false : null

  return {
    mainEvents, detection, rootCause, root, chain, affected, suspects,
    cf, cfEvents, fixed, reused, reexecuted, recheck, recheckPassed,
    confirmed: !!rootCause?.confirmed,
    runDone: s.run?.status === 'done',
  }
}

export type Story = ReturnType<typeof deriveStory>

// Actions shared by the banner and the stepper.
const set = (patch: Partial<AppState>) => useApp.getState().set(patch)

export const showRoot = (st: Story) =>
  st.root && set({ selectedEventId: st.root.id, viewBranch: 'main', cursor: null, cursorAnalysis: null, compareBranch: null, rollbackTarget: null, sideTab: 'event' })

export const showDetection = (st: Story) =>
  st.detection && set({ selectedEventId: st.detection.id, viewBranch: 'main', cursor: null, cursorAnalysis: null, compareBranch: null, rollbackTarget: null, sideTab: 'event' })

export async function startTrace(st: Story) {
  const { run, trace } = useApp.getState()
  set({ sideTab: 'trace', viewBranch: 'main', compareBranch: null })
  if (!run || !st.detection || trace) return
  const t = await api.trace(run.run_id, 'main', st.detection.id)
  set({ trace: t, traceDepth: Math.min(1, t.steps.length), selectedEventId: st.detection.id })
}

export const previewRollback = (st: Story) => st.root && set({ rollbackTarget: st.root.id, sideTab: 'event' })

export const compare = (st: Story) => st.cf && set({ compareBranch: st.cf.branch_id })

/** Autopilot (run.autoheal): where the detect → identify → correct → continue loop is, from `run.heal`. */
export function deriveHeal(s: AppState) {
  const heal = s.run?.heal ?? []
  const last = heal[heal.length - 1] ?? null
  const healed = heal.find((h) => h.status === 'healed') ?? null
  // shortcut: "gave up" = run idle with only failed attempts; may flash between attempts if the backend idles there.
  const gaveUp = !healed && !!heal.length && s.run?.status === 'done' && heal.every((h) => h.status === 'failed')
  return { heal, last, healed, gaveUp }
}

export const viewBranch = (branch: string) =>
  set({ viewBranch: branch, compareBranch: null, cursor: null, cursorAnalysis: null })
