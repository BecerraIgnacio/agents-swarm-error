import { memo, type CSSProperties } from 'react'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { STATUS_COLOR, STATUS_LABEL } from '../theme'
import type { EventStatus, EventType } from '../types'
import type { DiffMark } from './ExecutionGraph'

const TYPE_LABEL: Record<EventType, string> = {
  llm_call: 'LLM→', llm_response: 'LLM←', tool_call: 'tool→', tool_response: 'tool←',
  message_sent: 'msg→', message_received: 'msg←', memory_read: 'mem R', memory_write: 'mem W',
  checkpoint: 'ckpt', evaluation: 'eval',
}

export type EventNodeData = {
  type: EventType
  label: string // short key
  fullKey: string
  status: EventStatus
  confidence: number | null
  invalidated: boolean
  failed: boolean // event carries error evidence (a detection)
  selected: boolean
  traced: boolean
  front: boolean
  dimmed: boolean
  diff?: DiffMark
}
export type EventNode = Node<EventNodeData, 'event'>
export type LaneNode = Node<{ agent: string }, 'lane'>

export const EventNodeView = memo(function EventNodeView({ data }: NodeProps<EventNode>) {
  const cls = ['eg-node', `eg-${data.status}`]
  if (data.invalidated) cls.push('eg-invalidated')
  if (data.selected) cls.push('eg-selected')
  if (data.traced) cls.push('eg-traced')
  if (data.front) cls.push('eg-front')
  if (data.dimmed) cls.push('eg-dim')
  const pct = data.confidence != null && data.status.startsWith('root') ? ` ${Math.round(data.confidence * 100)}%` : ''
  return (
    <div
      className={cls.join(' ')}
      style={{ '--c': STATUS_COLOR[data.status] } as CSSProperties}
      title={`${data.fullKey}\n${STATUS_LABEL[data.status]}${pct}${data.invalidated ? '\n(invalidado por rollback)' : ''}`}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="eg-type">
        {TYPE_LABEL[data.type]}
        {data.failed && <span className="eg-fail"> ✗</span>}
        {data.status === 'root_confirmed' && <span className="eg-mark"> ✓ root</span>}
        {data.status === 'root_candidate' && <span className="eg-mark"> ? root{pct}</span>}
      </div>
      <div className="eg-key">{data.label}</div>
      {data.diff && <span className={`eg-diff eg-diff-${data.diff}`}>{data.diff.replace('_', ' ')}</span>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
})

export const LaneNodeView = memo(function LaneNodeView({ data }: NodeProps<LaneNode>) {
  return <div className="eg-lane"><span className="eg-lane-name">{data.agent}</span></div>
})
