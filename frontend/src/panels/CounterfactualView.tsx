// Original vs counterfactual comparison. Owned by worker fe-panels.
import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import ExecutionGraph, { type DiffMark } from '../graph/ExecutionGraph'
import { branchEvents, useApp } from '../store'
import type { Comparison } from '../types'
import { JsonDiff } from './ui'

const MARK_LABEL: Record<DiffMark, string> = {
  reused: 'reutilizados', changed: 'cambiados', reexecuted: 're-ejecutados',
  only_original: 'solo en original', only_counterfactual: 'solo en contrafactual',
}

export default function CounterfactualView() {
  const run = useApp((s) => s.run)
  const runId = run?.run_id
  const cfBranch = useApp((s) => s.compareBranch)!
  const branches = useApp((s) => s.branches)
  const events = useApp((s) => s.events)
  const set = useApp((s) => s.set)

  const mainEvents = useMemo(() => branchEvents(events, 'main'), [events])
  const cfEvents = useMemo(() => branchEvents(events, cfBranch), [events, cfBranch])
  const info = branches[cfBranch]

  const [cmp, setCmp] = useState<Comparison | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Re-fetch as counterfactual events stream in; debounced so a burst of events costs one request.
  useEffect(() => {
    if (!runId) return
    let live = true
    const t = setTimeout(() => {
      api.compare(runId, 'main', cfBranch)
        .then((c) => { if (live) { setCmp(c); setError(null) } })
        .catch((err: Error) => live && setError(err.message))
    }, 300)
    return () => { live = false; clearTimeout(t) }
  }, [runId, cfBranch, cfEvents.length, info?.status])

  // Comparison speaks in keys; the graphs need event ids of each branch.
  const [mainDiff, cfDiff] = useMemo(() => {
    const m: Record<string, DiffMark> = {}, c: Record<string, DiffMark> = {}
    if (!cmp || cmp.counterfactual !== cfBranch) return [m, c]
    const mainByKey = new Map(mainEvents.map((e) => [e.key, e.id]))
    const cfByKey = new Map(cfEvents.map((e) => [e.key, e.id]))
    // reexecuted before changed: a changed key is also re-executed, and "changed" is the more specific mark.
    const both: DiffMark[] = ['reused', 'reexecuted', 'changed']
    for (const mark of both) for (const k of cmp[mark]) {
      const mi = mainByKey.get(k), ci = cfByKey.get(k)
      if (mi) m[mi] = mark
      if (ci) c[ci] = mark
    }
    for (const k of cmp.only_original) { const mi = mainByKey.get(k); if (mi) m[mi] = 'only_original' }
    for (const k of cmp.only_counterfactual) { const ci = cfByKey.get(k); if (ci) c[ci] = 'only_counterfactual' }
    return [m, c]
  }, [cmp, cfBranch, mainEvents, cfEvents])

  const cfBranches = Object.values(branches).filter((b) => b.branch_id !== 'main')
  const finalOrig = cmp?.final_original ?? branches.main?.final_output
  const finalCf = cmp?.final_counterfactual ?? info?.final_output

  return (
    <div className="cf-view">
      <div className="cf-summary panel">
        <div className="row">
          <button onClick={() => set({ compareBranch: null })}>← Volver al grafo</button>
          {cfBranches.length > 1 ? (
            <select value={cfBranch} onChange={(ev) => set({ compareBranch: ev.target.value })}>
              {cfBranches.map((b) => <option key={b.branch_id} value={b.branch_id}>{b.branch_id}</option>)}
            </select>
          ) : <strong>{cfBranch}</strong>}
          <span className={`badge ${info?.status === 'failed' ? 'bad' : info?.status === 'done' ? 'ok' : ''}`}>
            {info?.status === 'running' ? 'ejecutando…' : info?.status === 'done' ? 'terminada' : info?.status === 'failed' ? 'falló' : 'desconocido'}
          </span>
          {cmp && (['reused', 'changed', 'reexecuted'] as const).map((k) => (
            <span key={k} className="muted">{cmp[k].length} {MARK_LABEL[k]}</span>
          ))}
        </div>
        {error && <div className="error-box">{error}</div>}
        {(finalOrig !== undefined || finalCf !== undefined) && (
          <JsonDiff left={finalOrig} right={finalCf} leftLabel="Resultado final original" rightLabel="Resultado final contrafactual" />
        )}
      </div>
      <div className="cf-graph">
        <div className="cf-title">Ejecución original <span className="muted">(main, no se modifica)</span></div>
        <ExecutionGraph branch="main" compact diff={mainDiff} />
      </div>
      <div className="cf-graph">
        <div className="cf-title">Ejecución contrafactual <span className="muted">({cfBranch})</span></div>
        <ExecutionGraph branch={cfBranch} compact diff={cfDiff} />
      </div>
    </div>
  )
}
