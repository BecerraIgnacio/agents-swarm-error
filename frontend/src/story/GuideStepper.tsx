// Pasos de la investigación; el paso actual se deduce del estado.
import { useApp } from '../store'
import { compare, deriveStory, previewRollback, showDetection, startTrace } from './story'
import './story.css'

export default function GuideStepper() {
  const state = useApp()
  const st = deriveStory(state)
  const has = !!state.run
  const steps = [
    { label: 'Ejecutar', tip: 'Los agentes resuelven la tarea y se graba cada paso.', done: has && (st.runDone || !!st.detection), go: has ? undefined : () => state.startDemo(true) },
    { label: 'Detectar', tip: 'Alguna evaluación falla: aparece el síntoma.', done: !!st.detection, go: st.detection ? () => showDetection(st) : undefined },
    { label: 'Rastrear', tip: 'Se sigue el error hacia atrás hasta dónde nació.', done: !!state.trace, go: st.detection ? () => startTrace(st) : undefined },
    { label: 'Corregir', tip: 'Se arregla el origen y se re-ejecuta solo lo afectado.', done: !!st.cf, go: st.root ? () => previewRollback(st) : undefined },
    { label: 'Comparar', tip: 'Se compara la corrida original con la corregida.', done: !!state.compareBranch || st.cf?.status === 'done', go: st.cf ? () => compare(st) : undefined },
  ]
  // A clean run has nothing to investigate after step 1.
  const current = has && st.runDone && !st.detection ? -1 : steps.findIndex((s) => !s.done)
  return (
    <ol className="gs">
      {steps.map((s, i) => (
        <li key={s.label}>
          <button className={s.done ? 'done' : i === current ? 'cur' : ''} title={s.tip} disabled={!s.go} onClick={s.go}>
            <span className="gs-n">{s.done ? '✓' : i + 1}</span> {s.label}
          </button>
        </li>
      ))}
    </ol>
  )
}
