import { memo, type CSSProperties } from 'react'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { STATUS_COLOR, STATUS_LABEL } from '../theme'
import type { EventStatus, EventType } from '../types'
import type { DiffMark } from './ExecutionGraph'

// Inline line icons: emoji glyphs ignore the status color and vary by font.
const ICON = {
  llm: <path d="M8 1.5l1.6 4.9 4.9 1.6-4.9 1.6L8 14.5l-1.6-4.9L1.5 8l4.9-1.6z" />,
  tool: <path d="M9.5 2.2a3.5 3.5 0 0 0-2.8 4.6l-4.5 4.5a1.3 1.3 0 0 0 1.8 1.8l4.5-4.5a3.5 3.5 0 0 0 4.6-2.8l-2 1.1-1.6-.9-.1-1.8z" />,
  msg: <><rect x="1.5" y="3.5" width="13" height="9" rx="1.5" /><path d="M2 4.5l6 4.5 6-4.5" /></>,
  mem: <><ellipse cx="8" cy="4" rx="5.5" ry="2" /><path d="M2.5 4v8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2V4M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2" /></>,
  ckpt: <path d="M3.5 14.5V2M3.5 2.5h8l-2 3 2 3h-8" />,
  eval: <><circle cx="8" cy="8" r="6.5" /><path d="M5 8.2l2 2 4-4.2" /></>,
}
type IconName = keyof typeof ICON
const Icon = ({ name }: { name: IconName }) => (
  <svg className="eg-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round">
    {ICON[name]}
  </svg>
)

const TYPE_META: Record<EventType, [icon: IconName, label: string]> = {
  llm_call: ['llm', 'LLM · pregunta'], llm_response: ['llm', 'LLM · respuesta'],
  tool_call: ['tool', 'Herramienta · llamada'], tool_response: ['tool', 'Herramienta · resultado'],
  message_sent: ['msg', 'Mensaje · enviado'], message_received: ['msg', 'Mensaje · recibido'],
  memory_read: ['mem', 'Memoria · lectura'], memory_write: ['mem', 'Memoria · escritura'],
  checkpoint: ['ckpt', 'Checkpoint'], evaluation: ['eval', 'Evaluación'],
}

const DIFF_LABEL: Record<DiffMark, string> = {
  reused: 'reutilizado', changed: 'cambiado', reexecuted: 're-ejecutado',
  only_original: 'solo original', only_counterfactual: 'solo contrafactual',
}

export type EventNodeData = {
  type: EventType
  summary: string
  label: string // short key
  fullKey: string
  agentColor: string
  status: EventStatus
  confidence: number | null
  invalidated: boolean
  failed: boolean // event carries error evidence (a detection)
  selected: boolean
  traced: boolean
  front: boolean
  dimmed: boolean
  callout?: string
  diff?: DiffMark
}
export type EventNode = Node<EventNodeData, 'event'>
export type LaneNode = Node<Record<string, never>, 'lane'>
export type CheckpointNode = Node<{ title: string; color: string }, 'ckpt'>

export const EventNodeView = memo(function EventNodeView({ data }: NodeProps<EventNode>) {
  const cls = ['eg-node', `eg-${data.status}`]
  if (data.invalidated) cls.push('eg-invalidated')
  if (data.selected) cls.push('eg-selected')
  if (data.traced) cls.push('eg-traced')
  if (data.front) cls.push('eg-front')
  if (data.dimmed) cls.push('eg-dim')
  const [icon, typeLabel] = TYPE_META[data.type]
  const pct = data.confidence != null && data.status.startsWith('root') ? ` · confianza ${Math.round(data.confidence * 100)}%` : ''
  return (
    <div
      className={cls.join(' ')}
      style={{ '--c': STATUS_COLOR[data.status], '--agent': data.agentColor } as CSSProperties}
      title={`${data.summary}\n\n${STATUS_LABEL[data.status]}${pct}${data.invalidated ? ' · invalidado por rollback' : ''}\n${data.fullKey}`}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      {data.callout && <div className="eg-callout">{data.callout}</div>}
      <div className="eg-head">
        <Icon name={icon} />
        <span className="eg-type">{typeLabel}</span>
        {data.failed && <span className="eg-badge eg-badge-fail">✗ detección</span>}
      </div>
      <div className="eg-summary">{data.summary}</div>
      <div className="eg-key">{data.label}</div>
      {data.diff && <span className={`eg-diff eg-diff-${data.diff}`}>{DIFF_LABEL[data.diff]}</span>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
})

export const LaneNodeView = memo(function LaneNodeView() {
  return <div className="eg-lane" />
})

export const CheckpointNodeView = memo(function CheckpointNodeView({ data }: NodeProps<CheckpointNode>) {
  return <div className="eg-ckpt" title={data.title} style={{ color: data.color }}><Icon name="ckpt" /></div>
})
