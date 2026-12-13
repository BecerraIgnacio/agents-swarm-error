// Per-agent error metrics. Owned by worker fe-panels.
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import type { AgentMetrics } from '../types'

const COLUMNS: [keyof AgentMetrics, string, string][] = [
  ['originated', 'Originó', 'Errores cuya causa raíz es un evento de este agente'],
  ['received', 'Recibió', 'Eventos de este agente con entrada contaminada por un error de otro agente'],
  ['propagated', 'Propagó', 'Eventos de este agente que pasaron el valor erróneo hacia adelante'],
  ['detected', 'Detectó', 'Errores detectados por evaluaciones de este agente'],
  ['corrected', 'Corrigió', 'Eventos de este agente corregidos en ramas contrafactuales'],
]

export default function MetricsPanel() {
  const run = useApp((s) => s.run)
  const runId = run?.run_id
  const analyses = useApp((s) => s.analyses)
  const [rows, setRows] = useState<AgentMetrics[]>([])
  const [error, setError] = useState<string | null>(null)

  // Analyses arrive after every event; debounce so a burst costs one request.
  useEffect(() => {
    if (!runId) return
    let live = true
    const t = setTimeout(() => {
      api.metrics(runId)
        .then((m) => { if (live) { setRows(m); setError(null) } })
        .catch((err: Error) => live && setError(err.message))
    }, 500)
    return () => { live = false; clearTimeout(t) }
  }, [runId, analyses])

  return (
    <div className="panel">
      <h3>Agent Evaluation</h3>
      {error && <div className="error-box">{error}</div>}
      {!run ? <p className="muted">Sin run.</p> : !rows.length ? <p className="muted">Sin métricas todavía.</p> : (
        <table className="metrics">
          <thead>
            <tr>
              <th title="Agente">Agente</th>
              {COLUMNS.map(([k, label, tip]) => <th key={k} title={tip}>{label}</th>)}
              <th title="Costo de recuperación: eventos re-ejecutados / tokens gastados para corregir errores de este agente">Costo recup.</th>
              <th title="Impacto causal estimado: proporción de eventos contaminados que descienden de causas raíz de este agente">Impacto causal</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.agent_id}>
                <td>{r.agent_id}</td>
                {COLUMNS.map(([k]) => <td key={k} className="num">{r[k]}</td>)}
                <td className="num">{r.recovery_cost_events} ev / {r.recovery_cost_tokens} tok</td>
                <td>
                  <div className="bar" title={`${Math.round(r.causal_impact * 100)}%`}>
                    <div style={{ width: `${Math.round(r.causal_impact * 100)}%`, background: 'var(--bloom)' }} />
                  </div>
                  <span className="small">{Math.round(r.causal_impact * 100)}%</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
