// Modo autónomo: ciclo detectar → identificar fuente → corregir → seguir, narrado desde run.heal.
import { useApp } from '../store'
import type { HealAttempt } from '../types'
import { compare, deriveHeal, deriveStory, eventText, fmt, showDetection, viewBranch } from './story'
import { Icon, type IconName } from './icons'
import './story.css'

const select = (id: string) => useApp.getState().set({ selectedEventId: id, sideTab: 'event', rollbackTarget: null })

export function AutopilotStepper() {
  const state = useApp()
  const st = deriveStory(state)
  const { heal, last, healed, gaveUp } = deriveHeal(state)
  const steps = [
    { icon: 'detect' as IconName, label: 'Detectar', tip: 'Un evaluador encuentra un resultado que no cuadra.', done: !!st.detection, go: st.detection ? () => showDetection(st) : undefined },
    { icon: 'origin' as IconName, label: 'Identificar origen', tip: 'Rastrea el error hacia atrás hasta el paso que lo originó.', done: !!last, go: last ? () => select(last.root_event) : undefined },
    { icon: 'fix' as IconName, label: heal.length > 1 ? `Corregir (intento ${heal.length})` : 'Corregir', tip: 'Propone un valor corregido y re-ejecuta solo lo afectado.', done: !!last?.branch_id, go: last?.branch_id ? () => viewBranch(last.branch_id!) : undefined },
    { icon: 'follow' as IconName, label: 'Seguir', tip: 'Si la evaluación pasa, el sistema continúa con la rama corregida.', done: !!healed, go: healed?.branch_id ? () => viewBranch(healed.branch_id!) : undefined },
  ]
  const clean = st.runDone && !st.detection
  const current = clean ? -1 : steps.findIndex((s) => !s.done)
  return (
    <ol className="gs">
      <li className="gs-auto" title="Nadie toca nada: el sistema hace cada paso solo"><Icon name="auto" /> Autopiloto · sin intervención humana</li>
      {steps.map((s, i) => (
        <li key={i}>
          <button className={s.done ? 'done' : i === current ? (gaveUp ? 'fail' : 'cur') : ''} title={s.tip} disabled={!s.go} onClick={s.go}>
            <span className="gs-ic"><Icon name={s.icon} /></span> {s.label}
          </button>
          {i < steps.length - 1 && <span className="gs-line" />}
        </li>
      ))}
    </ol>
  )
}

export function AutopilotBanner() {
  const state = useApp()
  const st = deriveStory(state)
  const { heal, last, healed, gaveUp } = deriveHeal(state)
  const { detection } = st
  if (!detection) {
    return st.runDone
      ? <div className="db ok">✓ La tarea terminó y todas las evaluaciones pasaron: el autopiloto no tuvo nada que corregir.</div>
      : <div className="db"><span className="pulse" /> Autopiloto activo: los agentes trabajan y el sistema vigila cada resultado… {st.mainEvents.length} eventos.</div>
  }
  const err = detection.error!
  const shown = state.viewBranch
  return (
    <div className={`db ${healed ? 'ok' : gaveUp ? 'bad' : 'fix'}`}>
      <div className="db-text">
        <p className="ph">
          <Icon name="detect" /><span><b>Detectar</b> · {detection.agent_id} encontró un problema: {err.message}
          {(err.expected != null || err.observed != null) && <> (esperado <b>{fmt(err.expected)}</b>, obtenido <b>{fmt(err.observed)}</b>)</>}.</span>
        </p>
        {!heal.length && <p className="ph muted"><Icon name="origin" /><span>Siguiendo el error hacia atrás hasta su origen…</span></p>}
        {heal.map((h) => <Attempt key={h.attempt} h={h} many={heal.length > 1} />)}
        <p className="ph">
          <Icon name="follow" /><span>{healed ? <><b>Seguir</b> · el sistema siguió con la rama corregida <b>{healed.branch_id}</b>: <b>la evaluación pasa ✓</b>. Nadie tuvo que intervenir.</>
            : gaveUp ? <><b>✗ No se pudo curar tras {heal.length} {heal.length === 1 ? 'intento' : 'intentos'}.</b> El error queda marcado para revisión.</>
            : last?.status === 'running' ? <span className="muted">Re-ejecutando con la corrección y volviendo a evaluar…</span>
            : last ? <span className="muted">Probando el siguiente candidato…</span> : null}</span>
        </p>
      </div>
      <div className="db-actions">
        {healed?.branch_id && shown !== 'main' && <button onClick={() => viewBranch('main')}>Ver ejecución original</button>}
        {healed?.branch_id && shown !== healed.branch_id && <button onClick={() => viewBranch(healed.branch_id!)}>Ver rama corregida</button>}
        {st.cf && <button onClick={() => compare(st)}>Comparar ramas</button>}
      </div>
    </div>
  )
}

function Attempt({ h, many }: { h: HealAttempt; many: boolean }) {
  const root = useApp((s) => s.events[h.root_event])
  const status = h.status === 'healed' ? '✓ curó' : h.status === 'failed' ? '✗ no alcanzó' : '… probando'
  return (
    <div className={`ap-try ${h.status}`}>
      {many && <span className="ap-n">Intento {h.attempt} · {status}</span>}
      <p className="ph">
        <Icon name="origin" /><span><b>Origen</b> · {root ? <button className="linkish" onClick={() => select(root.id)}>«{eventText(root)}»</button> : h.root_event}
        {root && <> ({root.agent_id})</>}.</span>
      </p>
      <p className="ph">
        <Icon name="fix" /><span><b>Corregir</b> · {h.explanation || 'se propuso un valor corregido'} → nuevo valor <b>{fmt(h.corrected_output)}</b>
        <span className="muted"> ({h.source === 'llm' ? 'propuesto por el LLM' : 'según la evidencia del evaluador'})</span>.</span>
      </p>
    </div>
  )
}

/** Above the graph when viewing a non-main branch, or when a healed branch exists: which execution is shown and how to switch. */
export function BranchBar() {
  const { run, events, viewBranch: shown, compareBranch } = useApp()
  if (!run || compareBranch) return null
  const active = run.active_branch
  if (shown === 'main' && active === 'main') return null
  if (shown === 'main') {
    return (
      <div className="bb">
        Mostrando la <b>ejecución original</b> (con el error). <button onClick={() => viewBranch(active)}>Ver rama corregida →</button>
      </div>
    )
  }
  const evs = Object.values(events).filter((e) => e.branch_id === shown)
  const reused = evs.filter((e) => e.reused_from).length
  return (
    <div className={`bb ${shown === active ? 'bb-healed' : ''}`} key={shown}>
      {shown === active ? <><span className="dot" style={{ background: 'var(--moss)' }} />El sistema siguió con la <b>rama corregida {shown}</b></> : <>Mostrando la rama <b>{shown}</b></>}
      <span className="muted"> · {reused} reutilizados (atenuados) · {evs.length - reused} re-ejecutados</span>
      <button onClick={() => viewBranch('main')}>← Ver original</button>
    </div>
  )
}
