import type { EventStatus, SwarmEvent } from '../types'

export const COL_W = 240
export const LANE_H = 112
export const NODE_W = 210
export const NODE_H = 76
export const LABEL_W = 40 // lane background bleed left of column 0 (flow units)
export const LANE_LABEL_PX = 136 // fixed screen-width column with the agent names

export interface Layout {
  lanes: string[] // agent ids, top to bottom
  pos: Record<string, { col: number; lane: number }>
  cols: number
}

/**
 * Swimlane columns. `events` must be sorted by seq. Column is non-decreasing in seq (x = time),
 * one past every parent and the previous event of the same lane; independent events of
 * different lanes share a column. A column depends only on earlier events, so live appends
 * never move nodes already drawn (ELK layered would re-rank them and can't keep seq order).
 */
export function layoutColumns(events: SwarmEvent[], agentOrder: string[]): Layout {
  const lanes = [...agentOrder]
  const pos: Layout['pos'] = {}
  const laneLast: Record<string, number> = {}
  let col = 0
  for (const e of events) {
    if (!lanes.includes(e.agent_id)) lanes.push(e.agent_id)
    if (e.agent_id in laneLast) col = Math.max(col, laneLast[e.agent_id] + 1)
    for (const p of e.parents) if (pos[p]) col = Math.max(col, pos[p].col + 1)
    pos[e.id] = { col, lane: lanes.indexOf(e.agent_id) }
    laneLast[e.agent_id] = col
  }
  return { lanes, pos, cols: events.length ? col + 1 : 0 }
}

const BOOKKEEPING = new Set(['checkpoint', 'message_received', 'memory_read'])
const ERROR_STATES = new Set<EventStatus>(['suspect', 'propagated', 'root_candidate', 'root_confirmed', 'intervened'])

/** Bookkeeping events can be hidden, unless they matter for the error story or are selected. */
export const hideable = (e: SwarmEvent, status: EventStatus, selected: boolean) =>
  BOOKKEEPING.has(e.type) && !ERROR_STATES.has(status) && e.error == null && !selected

/**
 * Drops `hidden` events and rewires each kept event to its nearest kept ancestors, so causality
 * survives (parent of hidden → child of hidden). Returns events sorted as given, with rewired parents.
 */
export function collapse(events: SwarmEvent[], hidden: Set<string>): SwarmEvent[] {
  if (!hidden.size) return events
  const byId = new Map(events.map((e) => [e.id, e]))
  const memo = new Map<string, string[]>()
  const visibleAncestors = (id: string): string[] => {
    const m = memo.get(id)
    if (m) return m
    const out = new Set<string>()
    for (const p of byId.get(id)?.parents ?? []) {
      if (!byId.has(p) || !hidden.has(p)) out.add(p)
      else for (const a of visibleAncestors(p)) out.add(a)
    }
    const r = [...out]
    memo.set(id, r)
    return r
  }
  return events.filter((e) => !hidden.has(e.id)).map((e) => ({ ...e, parents: visibleAncestors(e.id) }))
}

// Keys are namespaced ("agent:thing.call"); the part after the agent is enough to scan.
export const shortKey = (key: string) => key.split(':').slice(-1)[0]

const topic = (key: string) =>
  shortKey(key).replace(/^(msg|mem|read|ckpt)\./, '').replace(/\.(call|sent|received)$/, '').replace(/[._]/g, ' ')

/** Backend `summary` when present; otherwise a readable sentence from type + key. */
export function summaryOf(e: SwarmEvent): string {
  if (e.summary) return e.summary
  const t = topic(e.key)
  const tool = e.tool?.name ?? t
  switch (e.type) {
    case 'llm_call': return `Le pide al LLM: ${t}`
    case 'llm_response': return `El LLM responde: ${t}`
    case 'tool_call': return `Llama a la herramienta ${tool}`
    case 'tool_response': return `${tool} devuelve un resultado`
    case 'message_sent': return `Envía el mensaje «${t}»`
    case 'message_received': return `Recibe el mensaje «${t}»`
    case 'memory_read': return `Lee de memoria: ${t}`
    case 'memory_write': return `Guarda en memoria: ${t}`
    case 'checkpoint': return 'Guarda un checkpoint'
    case 'evaluation':
      if (e.error) return `La evaluación falla: ${e.error.message || e.error.kind}`
      return e.eval?.passed ? `La evaluación pasa (${t})` : `Evalúa ${t}`
  }
}
