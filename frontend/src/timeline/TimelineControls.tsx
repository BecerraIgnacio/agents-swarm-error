// Time travel controls + interactive timeline. Owned by worker fe-timeline.
import { useEffect, useMemo, useRef } from 'react'
import { api } from '../api'
import { branchEvents, useApp } from '../store'
import { STATUS_COLOR } from '../theme'
import type { SwarmEvent } from '../types'
import './timeline.css'

const SPEEDS = [0.5, 1, 2, 4, 8]

// Read from getState so keyboard/timer handlers never see stale closures.
const viewEvents = () => {
  const s = useApp.getState()
  return branchEvents(s.events, s.viewBranch)
}

/** Index of the event at the cursor (cursor null = live = last event). */
const cursorIndex = (evs: SwarmEvent[], cursor: number | null) =>
  cursor == null ? evs.length - 1 : evs.findLastIndex((e) => e.seq <= cursor)

const goTo = (e: SwarmEvent | undefined) => e && useApp.getState().set({ cursor: e.seq, selectedEventId: e.id })

// Error/root are diagnoses of the whole run: show them selected in the final state, not as of their seq (before detection).
const focus = (id: string | undefined) => id && useApp.getState().set({ cursor: null, playing: false, selectedEventId: id })

const step = (delta: number) => {
  const evs = viewEvents()
  const i = cursorIndex(evs, useApp.getState().cursor)
  goTo(evs[Math.max(0, Math.min(evs.length - 1, i + delta))])
}

const togglePlay = () => {
  const s = useApp.getState()
  if (s.playing) return s.set({ playing: false })
  const evs = viewEvents()
  if (!evs.length) return
  // Playing from live or from the end restarts from the first event.
  if (s.cursor == null || cursorIndex(evs, s.cursor) >= evs.length - 1) goTo(evs[0])
  s.set({ playing: true })
}

const jumpCheckpoint = (dir: -1 | 1) => {
  const evs = viewEvents()
  const cur = evs[cursorIndex(evs, useApp.getState().cursor)]?.seq ?? 0
  const cps = evs.filter((e) => e.type === 'checkpoint' && (dir < 0 ? e.seq < cur : e.seq > cur))
  goTo(dir < 0 ? cps.at(-1) : cps[0])
}

export default function TimelineControls() {
  const { run, events, analyses, viewBranch, cursor, cursorAnalysis, playing, speed, set } = useApp()
  const evs = useMemo(() => branchEvents(events, viewBranch), [events, viewBranch])
  const live = analyses[viewBranch]
  const colorAnalysis = cursorAnalysis ?? live
  const idx = cursorIndex(evs, cursor)
  const current = evs[idx]
  const barRef = useRef<HTMLDivElement>(null)

  // Playback: one event every 1/speed s, stop at the end.
  useEffect(() => {
    if (!playing) return
    if (idx >= evs.length - 1) return set({ playing: false })
    const t = setTimeout(() => goTo(evs[idx + 1]), 1000 / speed)
    return () => clearTimeout(t)
  }, [playing, speed, idx, evs, set])

  // Reconstruct the analysis as of the cursor; debounced and stale responses dropped.
  const runId = run?.run_id
  useEffect(() => {
    if (cursor == null || !runId) return set({ cursorAnalysis: null })
    let stale = false
    const t = setTimeout(() => {
      api.analysis(runId, viewBranch, cursor)
        .then((a) => { if (!stale) set({ cursorAnalysis: a }) })
        .catch((err) => console.error('analysis at cursor', err))
    }, 120)
    return () => { stale = true; clearTimeout(t) }
  }, [runId, viewBranch, cursor, set])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) return
      if (e.key === ' ') togglePlay()
      else if (e.key === 'ArrowLeft') step(-1)
      else if (e.key === 'ArrowRight') step(1)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const scrubTo = (clientX: number) => {
    const r = barRef.current!.getBoundingClientRect()
    const f = Math.max(0, Math.min(1, (clientX - r.left) / r.width))
    goTo(evs[Math.round(f * (evs.length - 1))])
  }

  const pct = (i: number) => (evs.length > 1 ? (i / (evs.length - 1)) * 100 : 50)
  const detections = new Set(live?.detections)
  const roots = new Set(live?.root_causes.map((r) => r.event_id))
  const none = !evs.length

  return (
    <div className="tl glass">
      <div className="tl-buttons">
        <button onClick={() => step(-1)} disabled={none} title="Paso atrás (←)">⏮</button>
        <button onClick={togglePlay} disabled={none} title="Play/Pausa (espacio)">{playing ? '⏸' : '▶'}</button>
        <button onClick={() => step(1)} disabled={none} title="Paso adelante (→)">⏭</button>
        <select value={speed} onChange={(e) => set({ speed: Number(e.target.value) })} title="Eventos por segundo">
          {SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}
        </select>
        <span className="tl-sep" />
        <button onClick={() => jumpCheckpoint(-1)} disabled={none}>◀ Checkpoint</button>
        <button onClick={() => jumpCheckpoint(1)} disabled={none}>Checkpoint ▶</button>
        <button onClick={() => focus(live?.detections[0])} disabled={!live?.detections.length}>Ir al error</button>
        <button onClick={() => focus(live?.root_causes[0]?.event_id)} disabled={!live?.root_causes.length}>Ir a causa raíz</button>
        <span className="tl-sep" />
        <button className={cursor == null ? 'tl-live on' : 'tl-live'} onClick={() => set({ cursor: null, playing: false })}>● Live</button>
        <span className="tl-info muted">
          {none ? 'sin eventos' : (
            <>
              <b>{idx + 1}</b> / {evs.length} · seq {current?.seq}
              {current && <> · {current.agent_id} · {current.type}</>}
            </>
          )}
        </span>
      </div>
      <div
        ref={barRef}
        className="tl-bar"
        onPointerDown={(e) => { if (none) return; e.currentTarget.setPointerCapture(e.pointerId); set({ playing: false }); scrubTo(e.clientX) }}
        onPointerMove={(e) => { if (e.buttons & 1 && !none) scrubTo(e.clientX) }}
      >
        {evs.map((e, i) => {
          const status = cursor != null && e.seq > cursor ? 'pending' : colorAnalysis?.events[e.id]?.status ?? 'unknown'
          const mark = roots.has(e.id) ? 'root' : detections.has(e.id) ? 'error' : e.type === 'checkpoint' ? 'checkpoint' : ''
          return (
            <div
              key={e.id}
              className={`tl-tick ${mark}`}
              style={{ left: `${pct(i)}%`, background: STATUS_COLOR[status] }}
              title={`#${e.seq} ${e.agent_id} · ${e.type} · ${e.key}`}
            />
          )
        })}
        {current && <div className="tl-cursor" style={{ left: `${pct(idx)}%` }} />}
      </div>
    </div>
  )
}
