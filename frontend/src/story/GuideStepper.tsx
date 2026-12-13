// Pasos de la investigación; el paso actual se deduce del estado.
import { useApp } from '../store'
import { compare, deriveStory, previewRollback, showDetection, startTrace } from './story'
import { Icon, type IconName } from './icons'
import './story.css'

export default function GuideStepper() {
  const state = useApp()
  const st = deriveStory(state)
  const has = !!state.run
  const steps = [
    { icon: 'run' as IconName, label: 'Ejecutar', tip: 'Los agentes resuelven la tarea y se graba cada paso.', done: has && (st.runDone || !!st.detection), go: has ? undefined : () => state.startDemo(true) },
    { icon: 'detect' as IconName, label: 'Detectar', tip: 'Alguna evaluación falla: aparece el síntoma.', done: !!st.detection, go: st.detection ? () => showDetection(st) : undefined },
    { icon: 'trace' as IconName, label: 'Rastrear', tip: 'Se sigue el error hacia atrás hasta dónde nació.', done: !!state.trace, go: st.detection ? () => startTrace(st) : undefined },
    { icon: 'fix' as IconName, label: 'Corregir', tip: 'Se arregla el origen y se re-ejecuta solo lo afectado.', done: !!st.cf, go: st.root ? () => previewRollback(st) : undefined },
    { icon: 'compare' as IconName, label: 'Comparar', tip: 'Se compara la corrida original con la corregida.', done: !!state.compareBranch || st.cf?.status === 'done', go: st.cf ? () => compare(st) : undefined },
  ]
  // A clean run has nothing to investigate after step 1.
  const current = has && st.runDone && !st.detection ? -1 : steps.findIndex((s) => !s.done)
  return (
    <ol className="gs">
      {steps.map((s, i) => (
        <li key={s.label}>
          <button className={s.done ? 'done' : i === current ? 'cur' : ''} title={s.tip} disabled={!s.go} onClick={s.go}>
            <span className="gs-ic"><Icon name={s.icon} /></span> {s.label}
          </button>
          {i < steps.length - 1 && <span className="gs-line" />}
        </li>
      ))}
    </ol>
  )
}
