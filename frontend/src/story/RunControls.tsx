// Topbar: qué falla inyectar, autopiloto y qué LLM usar.
import { useState } from 'react'
import { useApp } from '../store'

const FAULTS = [
  ['fx', 'fx.rate equivocado'],
  ['revenue', 'Ingreso equivocado'],
  ['calc', 'Error de cálculo del LLM'],
  ['', 'Sin falla'],
] as const

export default function RunControls() {
  const startRun = useApp((s) => s.startRun)
  const [fault, setFault] = useState('fx')
  const [autoheal, setAutoheal] = useState(true)
  const [llm, setLlm] = useState<'mock' | 'claude'>('mock')
  const [busy, setBusy] = useState(false)
  const run = () => {
    setBusy(true)
    startRun({ fault: fault || null, autoheal, llm }).finally(() => setBusy(false))
  }
  return (
    <div className="rc">
      <select value={fault} onChange={(e) => setFault(e.target.value)} title="Qué falla se inyecta en la demo">
        {FAULTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <label title="El sistema detecta el error, encuentra la fuente, la corrige y sigue, sin intervención humana">
        <input type="checkbox" checked={autoheal} onChange={(e) => setAutoheal(e.target.checked)} /> Autopiloto
      </label>
      <select className="rc-llm" value={llm} onChange={(e) => setLlm(e.target.value as 'mock' | 'claude')}
        title="LLM de los agentes y del corrector. Claude real es mucho más lento (segundos por llamada).">
        <option value="mock">LLM simulado</option>
        <option value="claude">Claude real (lento)</option>
      </select>
      <button className="rc-go" onClick={run} disabled={busy}>{busy ? 'Iniciando…' : 'Ejecutar'}</button>
    </div>
  )
}
