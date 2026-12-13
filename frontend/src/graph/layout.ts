import type { SwarmEvent } from '../types'

export const COL_W = 150
export const LANE_H = 76
export const NODE_W = 120
export const NODE_H = 44
export const LABEL_W = 120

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

// Keys are long and namespaced; the last two segments are enough to scan, full key is in the tooltip.
export const shortKey = (key: string) => {
  const parts = key.split(/[.:/]/).filter(Boolean)
  return parts.slice(-2).join('.')
}
