// Swimlane execution graph (React Flow). Owned by worker fe-graph.
import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import {
  Background, Controls, MarkerType, MiniMap, Panel, ReactFlow, ReactFlowProvider, useReactFlow, useViewport,
  type Edge, type Node, type Viewport, type NodeMouseHandler, type NodeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import './graph.css'
import { branchEvents, useApp } from '../store'
import { EDGE_STYLE, STATUS_COLOR, STATUS_LABEL, agentColor } from '../theme'
import { edgeId, type Analysis, type EdgeKind, type EventStatus } from '../types'
import {
  COL_W, LABEL_W, LANE_H, LANE_LABEL_PX, NODE_H, NODE_W, collapse, hideable, layoutColumns, shortKey, summaryOf,
} from './layout'
import {
  CheckpointNodeView, EventNodeView, LaneNodeView, type CheckpointNode, type EventNode, type LaneNode,
} from './nodes'

export type DiffMark = 'reused' | 'changed' | 'reexecuted' | 'only_original' | 'only_counterfactual'

export interface ExecutionGraphProps {
  /** Branch to draw. Default: store.viewBranch */
  branch?: string
  /** Analysis to color with. Default: store.cursorAnalysis ?? store.analyses[branch] */
  analysis?: Analysis
  /** Counterfactual compare badges, by event id */
  diff?: Record<string, DiffMark>
  /** Smaller, no legend/minimap (used twice side by side in CounterfactualView) */
  compact?: boolean
}

const nodeTypes: NodeTypes = { event: EventNodeView, lane: LaneNodeView, ckpt: CheckpointNodeView } as NodeTypes
const EDGE_LABEL: Record<EdgeKind, string> = {
  confirmed: 'Propagación confirmada del error', potential: 'Posible contaminación', causal: 'Dependencia (sin error)',
}
// Error paths must read at a glance; plain dependencies stay in the background.
const EDGE_WIDTH: Record<EdgeKind, number> = { causal: 1.2, potential: 2, confirmed: 3.5 }
const TOP_PAD = 48 // room for the toolbar above the first lane

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

export default function ExecutionGraph(props: ExecutionGraphProps) {
  const viewBranch = useApp((s) => s.viewBranch)
  const branch = props.branch ?? viewBranch
  // Remount per branch: fresh viewport fit and centering state.
  return (
    <ReactFlowProvider key={branch}>
      <Graph {...props} branch={branch} isView={branch === viewBranch} />
    </ReactFlowProvider>
  )
}

function Graph({ branch, isView, analysis: analysisProp, diff, compact }: ExecutionGraphProps & { branch: string; isView: boolean }) {
  const allEvents = useApp((s) => s.events)
  const run = useApp((s) => s.run)
  const cursor = useApp((s) => (isView ? s.cursor : null))
  const cursorAnalysis = useApp((s) => (isView ? s.cursorAnalysis : null))
  const liveAnalysis = useApp((s) => s.analyses[branch])
  const trace = useApp((s) => s.trace)
  const traceDepth = useApp((s) => s.traceDepth)
  const selectedEventId = useApp((s) => s.selectedEventId)
  const showTechnical = useApp((s) => s.showTechnical)
  const setStore = useApp((s) => s.set)
  const analysis = analysisProp ?? cursorAnalysis ?? liveAnalysis
  const agents = useMemo(() => run?.agents ?? [], [run])

  const events = useMemo(() => branchEvents(allEvents, branch), [allEvents, branch])

  const statusOf = useMemo(() => {
    const out: Record<string, EventStatus> = {}
    for (const e of events) {
      out[e.id] = cursor != null && e.seq > cursor ? 'pending' : analysis?.events[e.id]?.status ?? 'pending'
    }
    return out
  }, [events, cursor, analysis])

  const hidden = useMemo(
    () => new Set(showTechnical ? [] : events.filter((e) => hideable(e, statusOf[e.id], e.id === selectedEventId)).map((e) => e.id)),
    [events, statusOf, selectedEventId, showTechnical],
  )
  const shown = useMemo(() => collapse(events, hidden), [events, hidden])
  const layout = useMemo(() => layoutColumns(shown, agents), [shown, agents])

  const traced = useMemo(() => {
    if (!trace || trace.branch_id !== branch || traceDepth <= 0) return null
    const steps = trace.steps.slice(0, traceDepth)
    if (!steps.length) return null
    return { events: new Set(steps.flatMap((s) => s.event_ids)), front: new Set(steps[steps.length - 1].event_ids) }
  }, [trace, traceDepth, branch])

  const nodes = useMemo(() => {
    const width = LABEL_W + Math.max(layout.cols, 1) * COL_W
    const lanes: LaneNode[] = layout.lanes.map((agent, i) => ({
      id: `lane:${agent}`, type: 'lane', data: {}, zIndex: -1,
      position: { x: -LABEL_W, y: i * LANE_H }, style: { width, height: LANE_H },
      draggable: false, selectable: false, focusable: false,
    }))
    const out: Node[] = [...lanes]
    const lastCol: Record<string, number> = {}
    for (const e of events) {
      const p = layout.pos[e.id]
      if (!p) {
        // Hidden checkpoint: a small flag at the lane where it happened.
        if (e.type === 'checkpoint' && hidden.has(e.id)) {
          const ck: CheckpointNode = {
            id: `ckpt:${e.id}`, type: 'ckpt', draggable: false, selectable: false,
            position: { x: ((lastCol[e.agent_id] ?? -1) + 1) * COL_W - 7, y: layout.lanes.indexOf(e.agent_id) * LANE_H + LANE_H - 22 },
            data: { title: `Checkpoint: ${e.key}`, color: agentColor(e.agent_id, agents) },
          }
          out.push(ck)
        }
        continue
      }
      lastCol[e.agent_id] = p.col
      const ea = analysis?.events[e.id]
      const status = statusOf[e.id]
      const callout = status === 'root_confirmed' ? 'Acá se originó el error ✓'
        : status === 'root_candidate' ? `Posible origen del error${ea?.confidence != null ? ` (${Math.round(ea.confidence * 100)}%)` : ''}`
        : e.error && status !== 'pending' ? 'Acá se detectó el error' : undefined
      const node: EventNode = {
        id: e.id, type: 'event',
        position: { x: p.col * COL_W + (COL_W - NODE_W) / 2, y: p.lane * LANE_H + (LANE_H - NODE_H) / 2 },
        data: {
          type: e.type, summary: summaryOf(e), label: shortKey(e.key), fullKey: e.key,
          agentColor: agentColor(e.agent_id, agents), status,
          confidence: ea?.confidence ?? null, invalidated: !!ea?.invalidated, failed: e.error != null,
          selected: e.id === selectedEventId,
          traced: !!traced?.events.has(e.id), front: !!traced?.front.has(e.id), dimmed: !!traced && !traced.events.has(e.id),
          callout, diff: diff?.[e.id],
        },
      }
      out.push(node)
    }
    return out
  }, [events, hidden, layout, agents, analysis, statusOf, selectedEventId, traced, diff])

  const edges = useMemo(() => {
    const out: Edge[] = []
    for (const e of shown) {
      for (const p of e.parents) {
        if (!layout.pos[p]) continue // parent outside this branch
        const id = edgeId(p, e.id)
        // Edges bridged over hidden events have no analysis entry: they only carry causality.
        const kind: EdgeKind = statusOf[e.id] === 'pending' ? 'causal' : analysis?.edges[id] ?? 'causal'
        const style = { ...EDGE_STYLE[kind], strokeWidth: EDGE_WIDTH[kind] }
        const onTrace = !!traced && traced.events.has(p) && traced.events.has(e.id)
        out.push({
          id, source: p, target: e.id, style, animated: kind === 'confirmed',
          className: `eg-edge-${kind}${onTrace ? ' eg-edge-traced' : traced ? ' eg-edge-dim' : ''}`,
          markerEnd: { type: MarkerType.ArrowClosed, color: style.stroke, width: 14, height: 14 },
          zIndex: kind === 'causal' ? 0 : 1,
        })
      }
    }
    return out
  }, [shown, layout, analysis, statusOf, traced])

  const rf = useReactFlow()

  // Initial view: lanes fill the height at a readable zoom, starting at the left. Not fitView: with
  // dozens of sequential events fitting the width makes nodes unreadable; "Ver todo" gives the overview.
  const box = useRef<HTMLDivElement>(null)
  const placed = useRef(false)
  const [ready, setReady] = useState(false) // viewport calls before onInit are dropped
  useEffect(() => {
    if (!ready || placed.current || !layout.lanes.length || !box.current) return
    placed.current = true
    const zoom = Math.min(1, Math.max(compact ? 0.2 : 0.55, (box.current.clientHeight - TOP_PAD - 16) / (layout.lanes.length * LANE_H)))
    rf.setViewport({ x: LANE_LABEL_PX + 8, y: TOP_PAD, zoom })
  }, [ready, layout.lanes.length, rf, compact])

  // Live follow: keep the newest column on screen until the user pans away from the end.
  // A flag, not "is the last column visible now": mid-animation viewports would make that check fail.
  const follow = useRef(true)
  useEffect(() => {
    if (!ready || !follow.current || !box.current) return
    const { x, y, zoom } = rf.getViewport()
    const w = box.current.clientWidth
    const right = (w - x) / zoom
    if (layout.cols * COL_W > right) rf.setViewport({ x: w - layout.cols * COL_W * zoom - 40, y, zoom }, { duration: 300 })
  }, [ready, layout.cols, rf])
  const onMoveEnd = (ev: MouseEvent | TouchEvent | null, vp: Viewport) => {
    if (ev && box.current) follow.current = layout.cols * COL_W <= (box.current.clientWidth - vp.x) / vp.zoom + COL_W
  }

  const fitAll = () => {
    if (!box.current) return
    follow.current = false
    const { clientWidth: w, clientHeight: h } = box.current
    const zoom = Math.min(1, (w - LANE_LABEL_PX - 24) / Math.max(layout.cols * COL_W, 1), (h - TOP_PAD - 16) / (layout.lanes.length * LANE_H || 1))
    rf.setViewport({ x: LANE_LABEL_PX + 8, y: TOP_PAD, zoom }, { duration: 400 })
  }

  // Center when the selection changes from outside (timeline "jump to root", trace panel); clicks set `centered` first.
  const centered = useRef<string | null>(null)
  useEffect(() => {
    if (!selectedEventId || selectedEventId === centered.current) return
    const p = layout.pos[selectedEventId]
    if (!p) return
    centered.current = selectedEventId
    follow.current = false
    rf.setCenter(p.col * COL_W + COL_W / 2, p.lane * LANE_H + LANE_H / 2, { zoom: Math.max(rf.getZoom(), 1), duration: 500 })
  }, [selectedEventId, layout, rf])

  const onNodeClick: NodeMouseHandler = (_, node) => {
    const id = node.type === 'event' ? node.id : node.type === 'ckpt' ? node.id.slice('ckpt:'.length) : null
    if (!id) return
    centered.current = node.type === 'event' ? id : null // a revealed checkpoint should be brought into view
    setStore({ selectedEventId: id })
  }

  return (
    <div ref={box} className={`eg-root${compact ? ' eg-compact' : ''}`}>
      <ReactFlow
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodeClick={onNodeClick} onInit={() => setReady(true)} onMoveEnd={onMoveEnd}
        nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
        minZoom={0.1} maxZoom={2} forceColorMode="dark" proOptions={{ hideAttribution: true }}
      >
        <Background gap={24} size={1} color="#1f2937" />
        <Controls showInteractive={false} showFitView={false} style={{ left: LANE_LABEL_PX }} />
        <LaneLabels lanes={layout.lanes} agents={agents} roles={run?.agent_roles} />
        {!events.length && <Panel position="top-center" className="eg-empty">Sin eventos en «{branch}»</Panel>}
        <Panel position="top-right" className="eg-toolbar">
          {!compact && (
            <label className="eg-chip eg-toggle">
              <input type="checkbox" checked={showTechnical} onChange={(ev) => { centered.current = null; setStore({ showTechnical: ev.target.checked }) }} />
              Mostrar detalles técnicos
            </label>
          )}
          <button className="eg-chip" onClick={fitAll}>Ver todo</button>
          {!compact && <Legend />}
        </Panel>
        {!compact && (
          <MiniMap
            pannable zoomable style={{ width: 160, height: 72 }} bgColor="#0b0f17" maskColor="rgba(11,15,23,.7)"
            nodeColor={(n) => (n.type === 'event' ? STATUS_COLOR[(n as EventNode).data.status] : 'transparent')}
          />
        )}
      </ReactFlow>
    </div>
  )
}

function Swatch({ s }: { s: EventStatus }) {
  return <span className={`eg-swatch eg-${s}`} style={{ '--c': STATUS_COLOR[s] } as CSSProperties} />
}

const ERROR_ROWS: EventStatus[] = ['root_confirmed', 'root_candidate', 'propagated', 'suspect']
const OTHER_ROWS: EventStatus[] = ['validated', 'unknown', 'intervened', 'pending']

function Legend() {
  const [open, setOpen] = useState(false)
  return (
    <div className="eg-legend-wrap">
      <button className={`eg-chip${open ? ' eg-chip-on' : ''}`} onClick={() => setOpen(!open)}>Leyenda {open ? '▴' : '▾'}</button>
      {open && (
        <div className="eg-legend">
          <h4>Estado del error</h4>
          {ERROR_ROWS.map((s) => <div key={s} className="eg-legend-row"><Swatch s={s} />{STATUS_LABEL[s]}</div>)}
          <div className="eg-legend-row"><span className="eg-badge eg-badge-fail">✗</span>Detección: donde se notó</div>
          <h4>Otros estados</h4>
          {OTHER_ROWS.map((s) => <div key={s} className="eg-legend-row"><Swatch s={s} />{STATUS_LABEL[s]}</div>)}
          <div className="eg-legend-row"><span className="eg-swatch eg-invalidated" />Invalidado por rollback</div>
          <h4>Conexiones</h4>
          {(Object.keys(EDGE_LABEL) as EdgeKind[]).map((k) => (
            <div key={k} className="eg-legend-row">
              <svg width="28" height="8">
                <line x1="0" y1="4" x2="28" y2="4" stroke={EDGE_STYLE[k].stroke}
                  strokeWidth={EDGE_WIDTH[k]} strokeDasharray={EDGE_STYLE[k].strokeDasharray} />
              </svg>
              {EDGE_LABEL[k]}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// Agent names stay pinned to the left edge while panning horizontally; they follow vertical pan/zoom.
function LaneLabels({ lanes, agents, roles }: { lanes: string[]; agents: string[]; roles?: Record<string, string> }) {
  const { y, zoom } = useViewport()
  const h = LANE_H * zoom
  return (
    <div className="eg-lane-labels" style={{ width: LANE_LABEL_PX }}>
      {lanes.map((agent, i) => (
        <div
          key={agent} className={`eg-lane-name${h < 60 ? ' eg-lane-short' : ''}${h < 18 ? ' eg-lane-tiny' : ''}`}
          style={{ top: y + i * h, height: h, '--agent': agentColor(agent, agents) } as CSSProperties}
        >
          <strong>{cap(agent)}</strong>
          {roles?.[agent] && <small title={roles[agent]}>{roles[agent]}</small>}
        </div>
      ))}
    </div>
  )
}
