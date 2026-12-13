// Swimlane execution graph (React Flow). Owned by worker fe-graph.
import { useEffect, useMemo, useRef, type CSSProperties } from 'react'
import {
  Background, Controls, MarkerType, MiniMap, Panel, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type NodeMouseHandler, type NodeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import './graph.css'
import { branchEvents, useApp } from '../store'
import { EDGE_STYLE, STATUS_COLOR, STATUS_LABEL } from '../theme'
import { edgeId, type Analysis, type EdgeKind, type EventStatus } from '../types'
import { COL_W, LABEL_W, LANE_H, NODE_H, NODE_W, layoutColumns, shortKey } from './layout'
import { EventNodeView, LaneNodeView, type EventNode, type LaneNode } from './nodes'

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

const nodeTypes: NodeTypes = { event: EventNodeView, lane: LaneNodeView } as NodeTypes
const EDGE_LABEL: Record<EdgeKind, string> = {
  causal: 'Dependencia causal', potential: 'Contaminación potencial', confirmed: 'Propagación confirmada',
}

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
  const agents = useApp((s) => s.run?.agents)
  const cursor = useApp((s) => (isView ? s.cursor : null))
  const cursorAnalysis = useApp((s) => (isView ? s.cursorAnalysis : null))
  const liveAnalysis = useApp((s) => s.analyses[branch])
  const trace = useApp((s) => s.trace)
  const traceDepth = useApp((s) => s.traceDepth)
  const selectedEventId = useApp((s) => s.selectedEventId)
  const setStore = useApp((s) => s.set)
  const analysis = analysisProp ?? cursorAnalysis ?? liveAnalysis

  const events = useMemo(() => branchEvents(allEvents, branch), [allEvents, branch])
  const layout = useMemo(() => layoutColumns(events, agents ?? []), [events, agents])

  const traced = useMemo(() => {
    if (!trace || trace.branch_id !== branch || traceDepth <= 0) return null
    const steps = trace.steps.slice(0, traceDepth)
    if (!steps.length) return null
    return { events: new Set(steps.flatMap((s) => s.event_ids)), front: new Set(steps[steps.length - 1].event_ids) }
  }, [trace, traceDepth, branch])

  const statusOf = useMemo(() => {
    const out: Record<string, EventStatus> = {}
    for (const e of events) {
      out[e.id] = cursor != null && e.seq > cursor ? 'pending' : analysis?.events[e.id]?.status ?? 'pending'
    }
    return out
  }, [events, cursor, analysis])

  const nodes = useMemo(() => {
    const width = LABEL_W + Math.max(layout.cols, 1) * COL_W
    const lanes: LaneNode[] = layout.lanes.map((agent, i) => ({
      id: `lane:${agent}`, type: 'lane', data: { agent }, zIndex: -1,
      position: { x: -LABEL_W, y: i * LANE_H }, style: { width, height: LANE_H },
      draggable: false, selectable: false, focusable: false,
    }))
    const evs: EventNode[] = events.map((e) => {
      const p = layout.pos[e.id]
      const ea = analysis?.events[e.id]
      return {
        id: e.id, type: 'event',
        position: { x: p.col * COL_W + (COL_W - NODE_W) / 2, y: p.lane * LANE_H + (LANE_H - NODE_H) / 2 },
        data: {
          type: e.type, label: shortKey(e.key), fullKey: e.key, status: statusOf[e.id],
          confidence: ea?.confidence ?? null, invalidated: !!ea?.invalidated, failed: e.error != null,
          selected: e.id === selectedEventId,
          traced: !!traced?.events.has(e.id), front: !!traced?.front.has(e.id), dimmed: !!traced && !traced.events.has(e.id),
          diff: diff?.[e.id],
        },
      }
    })
    return [...lanes, ...evs]
  }, [events, layout, analysis, statusOf, selectedEventId, traced, diff])

  const edges = useMemo(() => {
    const out: Edge[] = []
    for (const e of events) {
      for (const p of e.parents) {
        if (!layout.pos[p]) continue // parent outside this branch
        const id = edgeId(p, e.id)
        const kind: EdgeKind = statusOf[e.id] === 'pending' ? 'causal' : analysis?.edges[id] ?? 'causal'
        const style = EDGE_STYLE[kind]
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
  }, [events, layout, analysis, statusOf, traced])

  const rf = useReactFlow()

  // Fit once when the first events arrive; afterwards live appends only grow to the right.
  const fitted = useRef(false)
  useEffect(() => {
    if (fitted.current || !events.length) return
    fitted.current = true
    const t = setTimeout(() => rf.fitView({ padding: 0.1, maxZoom: 1 }), 50)
    return () => clearTimeout(t)
  }, [events.length, rf])

  // Center when the selection changes from outside (timeline "jump to root", trace panel); clicks set `centered` first.
  const centered = useRef<string | null>(null)
  useEffect(() => {
    if (!selectedEventId || selectedEventId === centered.current) return
    const p = layout.pos[selectedEventId]
    if (!p) return
    centered.current = selectedEventId
    rf.setCenter(p.col * COL_W + COL_W / 2, p.lane * LANE_H + LANE_H / 2, { zoom: Math.max(rf.getZoom(), 1), duration: 500 })
  }, [selectedEventId, layout, rf])

  const onNodeClick: NodeMouseHandler = (_, node) => {
    if (node.type !== 'event') return
    centered.current = node.id
    setStore({ selectedEventId: node.id })
  }

  return (
    <div className={`eg-root${compact ? ' eg-compact' : ''}`}>
      <ReactFlow
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodeClick={onNodeClick}
        nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
        minZoom={0.1} maxZoom={2} forceColorMode="dark" proOptions={{ hideAttribution: true }}
      >
        <Background gap={24} size={1} color="#1f2937" />
        <Controls showInteractive={false} />
        {!events.length && <Panel position="top-center" className="eg-empty">Sin eventos en «{branch}»</Panel>}
        {!compact && (
          <>
            <MiniMap
              pannable zoomable bgColor="#0b0f17" maskColor="rgba(11,15,23,.7)"
              nodeColor={(n) => (n.type === 'event' ? STATUS_COLOR[(n as EventNode).data.status] : 'transparent')}
            />
            <Panel position="top-right" className="eg-legend">
              {(Object.keys(STATUS_LABEL) as EventStatus[]).map((s) => (
                <div key={s} className="eg-legend-row">
                  <span className={`eg-swatch eg-${s}`} style={{ '--c': STATUS_COLOR[s] } as CSSProperties} />
                  {STATUS_LABEL[s]}
                </div>
              ))}
              <div className="eg-legend-row"><span className="eg-swatch eg-invalidated" />Invalidado por rollback</div>
              <hr />
              {(Object.keys(EDGE_STYLE) as EdgeKind[]).map((k) => (
                <div key={k} className="eg-legend-row">
                  <svg width="28" height="8">
                    <line x1="0" y1="4" x2="28" y2="4" stroke={EDGE_STYLE[k].stroke}
                      strokeWidth={EDGE_STYLE[k].strokeWidth} strokeDasharray={EDGE_STYLE[k].strokeDasharray} />
                  </svg>
                  {EDGE_LABEL[k]}
                </div>
              ))}
            </Panel>
          </>
        )}
      </ReactFlow>
    </div>
  )
}
