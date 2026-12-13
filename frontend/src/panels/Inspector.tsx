// Event inspector side panel. Owned by worker fe-panels.
import { useApp } from '../store'
import type { SwarmEvent } from '../types'
import { EventLink, Json, JsonDiff, Section, StatusBadge } from './ui'

export default function Inspector() {
  const id = useApp((s) => s.selectedEventId)
  const events = useApp((s) => s.events)
  const analyses = useApp((s) => s.analyses)
  const cursorAnalysis = useApp((s) => s.cursorAnalysis)
  const viewBranch = useApp((s) => s.viewBranch)
  const compareBranch = useApp((s) => s.compareBranch)
  const set = useApp((s) => s.set)

  const e = id ? events[id] : undefined
  if (!e) return <div className="panel"><h3>Inspector</h3><p className="muted">Seleccioná un nodo del grafo para inspeccionarlo.</p></div>

  // The graph is colored with the time-travel analysis when a cursor is set; keep the inspector consistent with it.
  const analysis = (e.branch_id === viewBranch && cursorAnalysis) || analyses[e.branch_id]
  const ea = analysis?.events[e.id]
  const all = Object.values(events)
  const children = all.filter((c) => c.branch_id === e.branch_id && c.parents.includes(e.id)).sort((a, b) => a.seq - b.seq)
  const sameKey = all.filter((o) => o.key === e.key && o.id !== e.id)
  const history = [e, ...sameKey].filter((o) => o.intervention || o.reused_from)
  const hypotheses = (analysis?.root_causes ?? []).filter((r) => r.event_id === e.id || r.agent_id === e.agent_id)
  // Counterpart for the input/output comparison: main ↔ counterfactual (prefer the one being compared).
  const counterpart: SwarmEvent | undefined = e.branch_id === 'main'
    ? sameKey.find((o) => o.branch_id === compareBranch) ?? sameKey.find((o) => o.branch_id !== 'main')
    : sameKey.find((o) => o.branch_id === 'main')
  const [orig, cf] = e.branch_id === 'main' ? [e, counterpart] : [counterpart, e]

  return (
    <div className="panel">
      <h3>Inspector</h3>
      <table className="kv">
        <tbody>
          <tr><th>Agent ID</th><td>{e.agent_id}</td></tr>
          <tr><th>Session ID</th><td>{e.session_id}</td></tr>
          <tr><th>Event ID</th><td><code>{e.id}</code></td></tr>
          <tr><th>Key</th><td><code>{e.key}</code></td></tr>
          <tr><th>Tipo</th><td>{e.type}</td></tr>
          <tr><th>Seq</th><td>{e.seq} <span className="muted">· rama {e.branch_id}</span></td></tr>
          <tr>
            <th>Estado</th>
            <td>
              {ea ? <StatusBadge status={ea.status} /> : <span className="muted">sin análisis</span>}
              {ea?.confidence != null && <span> confianza {Math.round(ea.confidence * 100)}%</span>}
              {ea?.invalidated && <span className="badge warn">invalidado</span>}
            </td>
          </tr>
          <tr><th>Tokens</th><td>{e.tokens ? `${e.tokens.input} in / ${e.tokens.output} out` : '—'}</td></tr>
          <tr><th>Latencia</th><td>{e.latency_ms != null ? `${e.latency_ms} ms` : '—'}</td></tr>
          <tr><th>Checkpoint</th><td>{e.checkpoint_id ? (events[e.checkpoint_id] ? <EventLink id={e.checkpoint_id} /> : <code>{e.checkpoint_id}</code>) : '—'}</td></tr>
        </tbody>
      </table>

      <button className="primary" onClick={() => set({ rollbackTarget: e.id })}>Rollback preview desde este evento</button>

      <Section title="Input"><Json value={e.input} /></Section>
      <Section title="Output"><Json value={e.output} /></Section>
      {e.prompt && <Section title="Prompt"><pre className="text">{e.prompt}</pre></Section>}
      {e.context.length > 0 && <Section title="Contexto disponible"><ul>{e.context.map((c, i) => <li key={i}>{c}</li>)}</ul></Section>}
      {e.tool && <Section title={`Tool call: ${e.tool.name}`}><Json value={e.tool.args} /></Section>}

      <Section title="Dependencias">
        <div className="muted small">Padres</div>
        {e.parents.length ? <ul>{e.parents.map((p) => <li key={p}><EventLink id={p} /></li>)}</ul> : <p className="muted">ninguno</p>}
        <div className="muted small">Hijos</div>
        {children.length ? <ul>{children.map((c) => <li key={c.id}><EventLink id={c.id} /></li>)}</ul> : <p className="muted">ninguno</p>}
      </Section>

      {e.eval && (
        <Section title="Resultado del eval">
          <span className={`badge ${e.eval.passed ? 'ok' : 'bad'}`}>{e.eval.passed ? 'pasó' : 'falló'}</span>
          {e.eval.score != null && <span> score {e.eval.score}</span>}
          <p>{e.eval.detail}</p>
        </Section>
      )}

      {(e.error || ea?.evidence.length) ? (
        <Section title="Evidencia de error">
          {e.error && (
            <div className="error-box">
              <strong>{e.error.kind}</strong>{e.error.field && <> en <code>{e.error.field}</code></>}: {e.error.message}
              <div>esperado <Json value={e.error.expected} /> · observado <Json value={e.error.observed} /></div>
              {e.error.taint_values.length > 0 && <div>valores sospechosos: <Json value={e.error.taint_values} /></div>}
            </div>
          )}
          {ea && ea.evidence.length > 0 && <ul>{ea.evidence.map((x, i) => <li key={i}>{x}</li>)}</ul>}
        </Section>
      ) : null}

      {hypotheses.length > 0 && (
        <Section title="Hipótesis de responsabilidad">
          <ul>
            {hypotheses.map((r) => (
              <li key={r.event_id}>
                <EventLink id={r.event_id} /> {r.agent_id} · confianza {Math.round(r.confidence * 100)}%
                {r.confirmed ? <span className="badge ok">confirmada</span> : <span className="badge">candidata</span>}
                {r.evidence.length > 0 && <ul className="small">{r.evidence.map((x, i) => <li key={i}>{x}</li>)}</ul>}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {history.length > 0 && (
        <Section title="Historial de intervenciones">
          <ul>
            {history.map((o) => (
              <li key={o.id}>
                <EventLink id={o.id} /> <span className="muted">rama {o.branch_id}</span>
                {o.intervention && (
                  <div className="small">
                    {o.intervention.kind}{o.intervention.note && ` — ${o.intervention.note}`}
                    <JsonDiff left={o.intervention.before} right={o.intervention.after} leftLabel="antes" rightLabel="después" />
                  </div>
                )}
                {o.reused_from && <div className="small muted">reutilizado de <EventLink id={o.reused_from} /></div>}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {orig && cf && (
        <Section title={`Original (main) vs contrafactual (${cf.branch_id})`}>
          <div className="muted small">Input</div>
          <JsonDiff left={orig.input} right={cf.input} leftLabel="incorrecto" rightLabel="corregido" />
          <div className="muted small">Output</div>
          <JsonDiff left={orig.output} right={cf.output} leftLabel="incorrecto" rightLabel="corregido" />
        </Section>
      )}
    </div>
  )
}
