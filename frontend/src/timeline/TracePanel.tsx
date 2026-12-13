// Backward tracing: hypotheses, confidence, evidence. Owned by worker fe-timeline.
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import { STATUS_COLOR } from '../theme'
import type { SwarmEvent } from '../types'
import './timeline.css'

const STEP_MS = 700

const label = (e: SwarmEvent | undefined, id: string) => (e ? `${e.agent_id}: ${e.summary || `${e.type} · ${e.key}`}` : id)
const ON_ERROR_PATH = new Set(['propagated', 'root_candidate', 'root_confirmed'])

export default function TracePanel() {
  const { run, events, analyses, viewBranch, selectedEventId, trace, traceDepth, set } = useApp()
  const [animating, setAnimating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [onlyErrorPath, setOnlyErrorPath] = useState(true)

  const total = trace?.steps.length ?? 0
  const running = animating && traceDepth < total
  useEffect(() => {
    if (!running) return
    const t = setTimeout(() => set({ traceDepth: traceDepth + 1 }), STEP_MS)
    return () => clearTimeout(t)
  }, [running, traceDepth, set])

  if (!run) return <div className="tp tp-empty muted">Iniciá un run para trazar errores hacia atrás.</div>

  const detections = analyses[viewBranch]?.detections ?? []
  const selected = selectedEventId ? events[selectedEventId] : undefined
  const selectedInView = selected?.branch_id === viewBranch ? selected : undefined
  // Trace starts where a failure was detected; a selected event with error evidence overrides the default detection.
  const fromId = selectedInView?.error ? selectedInView.id : detections[0]
  const canTrace = !!fromId && (!!selectedInView?.error || detections.length > 0)

  const startTrace = async () => {
    setError(null)
    try {
      const t = await api.trace(run.run_id, viewBranch, fromId)
      set({ trace: t, traceDepth: Math.min(1, t.steps.length) })
      setAnimating(t.steps.length > 1)
    } catch (err) {
      setError(String(err))
    }
  }

  const select = (id: string) => set({ selectedEventId: id })
  const statusOf = (id: string) => analyses[viewBranch]?.events[id]?.status
  // The full BFS reaches every ancestor; by default show only the events the error actually travelled through.
  const visible = (ids: string[]) => (onlyErrorPath ? ids.filter((id) => ON_ERROR_PATH.has(statusOf(id) ?? '')) : ids)

  return (
    <div className="tp">
      <h3>Trazado hacia atrás</h3>
      {!canTrace ? (
        <p className="muted">Sin errores detectados en esta rama: no hay nada que trazar.</p>
      ) : (
        <div className="tp-row">
          <button onClick={startTrace}>Trazar hacia atrás</button>
          <span className="muted tp-from">desde {label(events[fromId], fromId)}</span>
        </div>
      )}
      {error && <p className="tp-error">{error}</p>}

      {trace && (
        <>
          <div className="tp-row">
            <button onClick={() => setAnimating(!running)} disabled={traceDepth >= total}>
              {running ? '⏸ Pausa' : '▶ Seguir'}
            </button>
            <button onClick={() => set({ traceDepth: Math.min(total, traceDepth + 1) })} disabled={traceDepth >= total}>Siguiente</button>
            <button onClick={() => { setAnimating(false); set({ traceDepth: Math.min(1, total) }) }}>Reset</button>
            <span className="muted">paso {traceDepth} / {total}</span>
          </div>
          <label className="tp-filter muted">
            <input type="checkbox" checked={onlyErrorPath} onChange={(e) => setOnlyErrorPath(e.target.checked)} />
            Solo el camino del error (ocultar dependencias limpias)
          </label>

          <h4>Hipótesis de causa raíz</h4>
          {!trace.root_causes.length && <p className="muted">Sin hipótesis para este recorrido.</p>}
          {trace.root_causes.map((r) => {
            const color = STATUS_COLOR[r.confirmed ? 'root_confirmed' : 'root_candidate']
            return (
              <div key={r.event_id} className="tp-hyp" onClick={() => select(r.event_id)}>
                <div className="tp-row">
                  <b>{r.agent_id}</b>
                  <span className="tp-badge" style={{ borderColor: color, color }}>{r.confirmed ? 'confirmada' : 'candidata'}</span>
                  <button
                    className="tp-rb"
                    onClick={(e) => { e.stopPropagation(); set({ rollbackTarget: r.event_id, sideTab: 'event' }) }}
                  >Rollback preview</button>
                </div>
                <div className="muted">{label(events[r.event_id], r.event_id)}</div>
                <div className="tp-conf">
                  <div style={{ width: `${r.confidence * 100}%`, background: color }} />
                  <span>{Math.round(r.confidence * 100)}%</span>
                </div>
                {r.evidence.length > 0 && <ul>{r.evidence.map((ev, i) => <li key={i}>{ev}</li>)}</ul>}
              </div>
            )
          })}
          <h4>Recorrido hacia atrás</h4>
          <ol className="tp-steps">
            {trace.steps.slice(0, traceDepth).map((s, i) => {
              const prev = trace.steps[i - 1]
              const prevAgents = new Set(prev?.event_ids.map((id) => events[id]?.agent_id))
              const prevSessions = new Set(prev?.event_ids.map((id) => events[id]?.session_id))
              const ids = visible(s.event_ids)
              if (!ids.length) return null
              const here = ids.map((id) => events[id]).filter(Boolean)
              const newAgents = [...new Set(here.map((e) => e.agent_id))].filter((a) => !prevAgents.has(a))
              const crossesSession = here.some((e) => !prevSessions.has(e.session_id))
              return (
                <li key={s.depth}>
                  <div className="muted">
                    profundidad {s.depth}
                    {prev && newAgents.length > 0 && <span className="tp-cross"> ↳ cruza a {newAgents.join(', ')}</span>}
                    {prev && !newAgents.length && crossesSession && <span className="tp-cross"> ↳ cruza de sesión</span>}
                  </div>
                  {ids.map((id) => (
                    <button key={id} className={id === selectedEventId ? 'tp-ev on' : 'tp-ev'} onClick={() => select(id)}>
                      <span className="tp-dot" style={{ background: STATUS_COLOR[statusOf(id) ?? 'unknown'] }} />
                      {label(events[id], id)}
                    </button>
                  ))}
                </li>
              )
            })}
          </ol>

        </>
      )}
    </div>
  )
}
