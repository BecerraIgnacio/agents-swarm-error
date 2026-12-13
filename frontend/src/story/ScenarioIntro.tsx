// Intro del escenario: tarea, agentes y roles, falla inyectada.
import { useState } from 'react'
import { useApp } from '../store'
import { agentColor } from '../theme'
import type { RunInfo } from '../types'
import './story.css'

export default function ScenarioIntro() {
  const run = useApp((s) => s.run)
  if (!run) {
    return (
      <div className="si">
        <h3>¿Qué es esto?</h3>
        <p>Un equipo de agentes de IA resuelve una tarea pasándose datos entre sí. Si uno se equivoca, el error viaja y aparece más adelante, lejos de donde nació.</p>
        <p>Esta herramienta graba todo lo que hacen y rastrea el error hacia atrás hasta su origen, para corregirlo sin repetir todo el trabajo.</p>
        <p>Elegí arriba qué falla inyectar y tocá <b>Ejecutar</b>. Con <b>Autopiloto</b> el sistema detecta el error, encuentra la fuente, la corrige y sigue solo; sin él, investigás vos paso a paso.</p>
      </div>
    )
  }
  // keyed by run so every new run starts expanded
  return <Scenario key={run.run_id} run={run} />
}

function Scenario({ run }: { run: RunInfo }) {
  const settled = useApp((s) => run.status === 'done' || !!s.analyses.main?.detections.length)
  const [userOpen, setUserOpen] = useState<boolean | null>(null)
  // Make room for the narration once there is something to diagnose, unless the reader chose otherwise.
  const open = userOpen ?? !settled
  return (
    <details className="si" open={open} onToggle={(e) => { if (e.currentTarget.open !== open) setUserOpen(e.currentTarget.open) }}>
      <summary><h3>{run.title || `Escenario: ${run.scenario}`}</h3></summary>
      {run.description && <p>{run.description}</p>}
      <ul className="si-agents">
        {run.agents.map((a) => (
          <li key={a} title={run.agent_roles?.[a]}>
            <span className="dot" style={{ background: agentColor(a, run.agents) }} />
            <b>{a}</b>
            {run.agent_roles?.[a] && <span className="muted"> — {run.agent_roles[a]}</span>}
          </li>
        ))}
      </ul>
      {run.injected_fault && (
        <div className="si-fault">
          <b>Falla inyectada en esta demo:</b> {run.injected_fault}
          <div className="muted">El debugger no lo sabe: tiene que encontrarla solo, a partir de lo que hicieron los agentes.</div>
        </div>
      )}
    </details>
  )
}
