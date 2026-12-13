// Small pieces shared by the panels.
import type { ReactNode } from 'react'
import { useApp } from '../store'
import { STATUS_COLOR, STATUS_LABEL } from '../theme'
import type { EventStatus } from '../types'
import './panels.css'

export function Json({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (value === undefined) return <span className="muted">—</span>
  if (value === null || typeof value !== 'object') return <code className="json-leaf">{JSON.stringify(value)}</code>
  const isArr = Array.isArray(value)
  const entries: [string, unknown][] = isArr ? value.map((v, i) => [String(i), v]) : Object.entries(value)
  if (!entries.length) return <code>{isArr ? '[]' : '{}'}</code>
  return (
    <details open={depth < 2} className="json">
      <summary>{isArr ? `[${entries.length}]` : `{${entries.length}}`}</summary>
      {entries.map(([k, v]) => (
        <div key={k} className="json-row">
          <span className="json-key">{k}:</span> <Json value={v} depth={depth + 1} />
        </div>
      ))}
    </details>
  )
}

/** Per-line "changed" flags for a and b: lines outside their longest common subsequence. */
function diffLines(a: string[], b: string[]): [boolean[], boolean[]] {
  // shortcut: O(n·m) LCS table, fine for event-sized JSON; switch to Myers if payloads get large.
  const L = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1])
  const ca = a.map(() => true), cb = b.map(() => true)
  for (let i = 0, j = 0; i < a.length && j < b.length; ) {
    if (a[i] === b[j]) { ca[i++] = false; cb[j++] = false }
    else if (L[i + 1][j] >= L[i][j + 1]) i++
    else j++
  }
  return [ca, cb]
}

const lines = (v: unknown) => (v === undefined ? [] : JSON.stringify(v, null, 2).split('\n'))

/** Two JSON values side by side with changed lines highlighted. */
export function JsonDiff({ left, right, leftLabel, rightLabel }: { left: unknown; right: unknown; leftLabel: string; rightLabel: string }) {
  const a = lines(left), b = lines(right)
  const [ca, cb] = diffLines(a, b)
  const col = (ls: string[], changed: boolean[], cls: string, label: string) => (
    <div className="diff-col">
      <div className="muted small">{label}</div>
      <pre>{ls.map((l, i) => <div key={i} className={changed[i] ? cls : undefined}>{l || ' '}</div>)}</pre>
    </div>
  )
  return (
    <div className="diff">
      {col(a, ca, 'diff-del', leftLabel)}
      {col(b, cb, 'diff-add', rightLabel)}
    </div>
  )
}

export function StatusBadge({ status }: { status: EventStatus }) {
  return <span className="badge" style={{ background: STATUS_COLOR[status] }}>{STATUS_LABEL[status]}</span>
}

/** Clickable reference to an event: selects it. */
export function EventLink({ id }: { id: string }) {
  const e = useApp((s) => s.events[id])
  const set = useApp((s) => s.set)
  return (
    <button className="link" onClick={() => set({ selectedEventId: id })} title={id}>
      {e ? `#${e.seq} ${e.agent_id}: ${e.summary || e.type}` : id}
    </button>
  )
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="section">
      <h4>{title}</h4>
      {children}
    </div>
  )
}
