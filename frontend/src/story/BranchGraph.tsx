// Main graph of the viewed branch; in a counterfactual branch, marks reused vs re-executed events.
import { useMemo } from 'react'
import ExecutionGraph, { type DiffMark } from '../graph/ExecutionGraph'
import { useApp } from '../store'
import { BranchBar } from './Autopilot'

export default function BranchGraph() {
  const events = useApp((s) => s.events)
  const branch = useApp((s) => s.viewBranch)
  const diff = useMemo(() => {
    if (branch === 'main') return undefined
    const out: Record<string, DiffMark> = {}
    for (const e of Object.values(events)) {
      if (e.branch_id === branch) out[e.id] = e.reused_from ? 'reused' : e.intervention ? 'changed' : 'reexecuted'
    }
    return out
  }, [events, branch])
  return (
    <div className="bg">
      <BranchBar />
      {/* keyed: fade in on every branch switch */}
      <div className="bg-graph" key={branch}><ExecutionGraph diff={diff} /></div>
    </div>
  )
}
