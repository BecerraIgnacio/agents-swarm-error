// Rollback preview + execute. Owned by worker fe-panels.
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import type { RollbackPreview, RollbackRequest } from '../types'
import { EventLink, Section } from './ui'

export default function RollbackPreviewPanel() {
  const target = useApp((s) => s.rollbackTarget)
  // Keyed so form state starts fresh for every target.
  return target ? <Preview key={target} target={target} /> : null
}

function Preview({ target }: { target: string }) {
  const run = useApp((s) => s.run)
  const runId = run?.run_id
  const viewBranch = useApp((s) => s.viewBranch)
  const events = useApp((s) => s.events)
  const set = useApp((s) => s.set)
  const event = events[target]
  // The target may live in a counterfactual branch (selected from the compare view), not only in viewBranch.
  const branch = event?.branch_id ?? viewBranch

  const [preview, setPreview] = useState<RollbackPreview | null>(null)
  const [output, setOutput] = useState(() => (event?.output === undefined ? '' : JSON.stringify(event.output, null, 2)))
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!runId) return
    let live = true
    api.rollbackPreview(runId, branch, target)
      .then((p) => live && setPreview(p))
      .catch((err: Error) => live && setError(err.message))
    return () => { live = false }
  }, [runId, branch, target])

  const cancel = () => set({ rollbackTarget: null })

  async function execute() {
    if (!runId) return
    const body: RollbackRequest = { event_id: target }
    if (output.trim()) {
      try { body.corrected_output = JSON.parse(output) } catch (err) {
        setError(`Output corregido no es JSON válido: ${(err as Error).message}`)
        return
      }
    }
    if (note.trim()) body.note = note.trim()
    setBusy(true)
    setError(null)
    try {
      const b = await api.rollback(runId, branch, body)
      set({ branches: { ...useApp.getState().branches, [b.branch_id]: b }, compareBranch: b.branch_id, rollbackTarget: null })
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const p = preview
  const pct = p ? Math.round(p.estimated_savings_pct * 100) : 0
  return (
    <div className="panel">
      <h3>Rollback preview</h3>
      <p>Evento seleccionado para recuperación: <EventLink id={target} /> <span className="muted">rama {branch}</span></p>
      {!p && !error && <p className="muted">Calculando…</p>}
      {p && (
        <>
          <p>
            Checkpoint al que se restaura:{' '}
            {p.checkpoint_id ? (events[p.checkpoint_id] ? <EventLink id={p.checkpoint_id} /> : <code>{p.checkpoint_id}</code>) : <span className="muted">ninguno (desde el inicio)</span>}
          </p>
          <Section title={`Eventos potencialmente invalidados (${p.invalidated.length})`}>
            <ul>{p.invalidated.map((id) => <li key={id}><EventLink id={id} /></li>)}</ul>
          </Section>
          <p>Agentes afectados: {p.affected_agents.length ? p.affected_agents.join(', ') : <span className="muted">ninguno</span>}</p>
          <details>
            <summary>Eventos que se conservan: {p.preserved.length}</summary>
            <ul>{p.preserved.map((id) => <li key={id}><EventLink id={id} /></li>)}</ul>
          </details>
          <Section title="Costo estimado">
            <p>Re-ejecuciones: <strong>{p.reexecutions}</strong> de {p.full_restart_events} eventos</p>
            <div className="bars">
              <div className="muted small">Reinicio completo</div>
              <div className="bar"><div style={{ width: '100%', background: '#6b7280' }} /></div>
              <div className="muted small">Rollback</div>
              <div className="bar"><div style={{ width: `${p.full_restart_events ? (100 * p.reexecutions) / p.full_restart_events : 0}%`, background: '#a855f7' }} /></div>
            </div>
            <p>Ahorro estimado frente a reinicio completo: <strong>{pct}%</strong> · {p.estimated_tokens_saved} tokens</p>
          </Section>
        </>
      )}
      <Section title="Output corregido (JSON)">
        <textarea rows={6} value={output} onChange={(ev) => setOutput(ev.target.value)} placeholder="vacío = el runtime usa su valor conocido" />
        <input type="text" value={note} onChange={(ev) => setNote(ev.target.value)} placeholder="Nota (opcional)" />
      </Section>
      {error && <div className="error-box">{error}</div>}
      <div className="row">
        <button className="primary" onClick={execute} disabled={busy || !run}>{busy ? 'Ejecutando…' : 'Ejecutar rollback'}</button>
        <button onClick={cancel}>Cancelar</button>
      </div>
    </div>
  )
}
