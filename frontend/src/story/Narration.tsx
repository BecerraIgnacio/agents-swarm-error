// Feed 'Qué está pasando': una línea por evento de la rama vista, hasta el cursor.
import { useEffect, useRef } from 'react'
import { branchEvents, useApp } from '../store'
import { agentColor, STATUS_COLOR } from '../theme'
import type { EventStatus, SwarmEvent } from '../types'
import { eventText, isRoot, TECHNICAL } from './story'
import './story.css'

// Only states worth interrupting the reader for.
const FLAG: Partial<Record<EventStatus, string>> = {
  root_candidate: 'origen probable',
  root_confirmed: 'origen confirmado',
  propagated: 'arrastra el error',
  suspect: 'podría estar afectado',
  intervened: 'corregido',
}

export default function Narration() {
  const { run, events, analyses, viewBranch, cursor, cursorAnalysis, showTechnical, selectedEventId, set } = useApp()
  const listRef = useRef<HTMLDivElement>(null)

  const analysis = cursor != null ? cursorAnalysis : analyses[viewBranch]
  const statusOf = (e: SwarmEvent) => analysis?.events[e.id]?.status
  const visible = branchEvents(events, viewBranch).filter((e) => {
    if (cursor != null && e.seq > cursor) return false
    if (showTechnical || !TECHNICAL.includes(e.type)) return true
    const st = statusOf(e)
    return !!e.error || isRoot(st) || st === 'propagated'
  })

  // Follow the live run; while time-travelling the reader controls the scroll.
  useEffect(() => {
    if (cursor == null && listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [visible.length, cursor])
  useEffect(() => {
    if (selectedEventId) listRef.current?.querySelector(`[data-id="${CSS.escape(selectedEventId)}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [selectedEventId])

  if (!run) return null

  const groups: SwarmEvent[][] = []
  for (const e of visible) {
    const last = groups[groups.length - 1]
    if (last && last[0].agent_id === e.agent_id) last.push(e)
    else groups.push([e])
  }

  return (
    <div className="nr">
      <h3>Qué está pasando {viewBranch !== 'main' && <span className="muted">· rama {viewBranch}</span>}</h3>
      <div className="nr-list" ref={listRef}>
        {!groups.length && <p className="muted">Esperando a que los agentes empiecen…</p>}
        {groups.map((g) => (
          <div key={g[0].id} className="nr-group">
            <div className="nr-agent">
              <span className="dot" style={{ background: agentColor(g[0].agent_id, run.agents) }} />
              <b>{g[0].agent_id}</b>
            </div>
            {g.map((e) => {
              const st = statusOf(e)
              const flag = e.error ? 'detectó el error' : st && FLAG[st]
              const color = e.error ? STATUS_COLOR.root_candidate : st && STATUS_COLOR[st]
              return (
                <button
                  key={e.id}
                  data-id={e.id}
                  className={`nr-ev${e.id === selectedEventId ? ' on' : ''}${e.reused_from ? ' reused' : ''}`}
                  style={flag ? { borderLeftColor: color } : undefined}
                  onClick={() => set({ selectedEventId: e.id, sideTab: 'event', rollbackTarget: null })}
                >
                  <span>{eventText(e)}</span>
                  {flag && <span className="nr-flag" style={{ color }}>● {flag}</span>}
                  {e.reused_from && <span className="nr-flag muted">↺ reutilizado</span>}
                </button>
              )
            })}
          </div>
        ))}
      </div>
    </div>
  )
}
