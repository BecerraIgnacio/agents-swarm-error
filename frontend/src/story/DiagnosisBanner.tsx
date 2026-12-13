// Diagnóstico en lenguaje llano según la fase de la corrida.
import { useApp } from '../store'
import { compare, deriveStory, eventText, fmt, previewRollback, showRoot, startTrace } from './story'
import './story.css'

export default function DiagnosisBanner() {
  const state = useApp()
  if (!state.run) {
    return <div className="db">Elegí una falla y tocá Ejecutar arriba para ver cómo trabaja un equipo de agentes y cómo se rastrea un error hasta su origen.</div>
  }
  const st = deriveStory(state)
  const { detection, root, rootCause, cf } = st

  if (!detection) {
    return st.runDone
      ? <div className="db ok">✓ La tarea terminó y todas las evaluaciones pasaron: no hay errores que rastrear.</div>
      : <div className="db">Los agentes están trabajando… {st.mainEvents.length} eventos registrados hasta ahora.</div>
  }

  const err = detection.error!
  const hasValues = err.expected != null || err.observed != null
  return (
    <div className={`db ${cf ? (st.recheckPassed ? 'ok' : 'fix') : 'bad'}`}>
      <div className="db-text">
        {!cf ? (
          <>
            <p>
              <b>{detection.agent_id}</b> detectó un problema: {err.message}
              {hasValues && <> (esperado <b>{fmt(err.expected)}</b>, obtenido <b>{fmt(err.observed)}</b>)</>}.
            </p>
            {root && rootCause && (
              <p>
                El rastreo apunta al paso <b>«{eventText(root)}»</b> ({root.agent_id}, confianza {Math.round(rootCause.confidence * 100)}%).
                {st.chain.length > 1 && <> El error se expandió por {st.chain.join(' → ')}</>}
                {st.affected > 0 && <> y afectó {st.affected} eventos</>}
                {st.suspects > 0 && <>; {st.suspects} más podrían estar afectados</>}.
              </p>
            )}
          </>
        ) : (
          <p>
            Se corrigió el paso <b>«{st.fixed ? eventText(st.fixed) : '?'}»</b>{st.fixed && <> ({st.fixed.agent_id})</>} y se re-ejecutaron {st.reexecuted} eventos (se reutilizaron {st.reused} sin volver a correrlos).{' '}
            {st.recheckPassed == null
              ? (cf.status === 'running' ? 'Re-ejecutando…' : 'La evaluación no se volvió a correr.')
              : st.recheckPassed
                ? <>Resultado: <b>la evaluación ahora pasa ✓</b>{st.confirmed && root && <>, lo que confirma que el origen era {root.agent_id}</>}.</>
                : <>Resultado: <b>la evaluación sigue fallando ✗</b>: el origen puede estar en otro lado.</>}
          </p>
        )}
      </div>
      <div className="db-actions">
        {root && <button onClick={() => showRoot(st)}>Ver dónde se originó</button>}
        <button onClick={() => startTrace(st)}>Rastrear paso a paso</button>
        {root && <button onClick={() => previewRollback(st)}>Previsualizar rollback</button>}
        {cf && <button onClick={() => compare(st)}>Comparar ramas</button>}
      </div>
    </div>
  )
}
