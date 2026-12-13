import ExecutionGraph from './graph/ExecutionGraph'
import TimelineControls from './timeline/TimelineControls'
import TracePanel from './timeline/TracePanel'
import Inspector from './panels/Inspector'
import RollbackPreviewPanel from './panels/RollbackPreviewPanel'
import CounterfactualView from './panels/CounterfactualView'
import MetricsPanel from './panels/MetricsPanel'
import { useApp } from './store'

export default function App() {
  const { run, startDemo, compareBranch, rollbackTarget } = useApp()
  return (
    <div className="app">
      <header className="topbar">
        <strong>Swarm Debugger</strong>
        <button onClick={() => startDemo(true)}>Demo con error</button>
        <button onClick={() => startDemo(false)}>Demo sin error</button>
        <span className="muted">{run ? `${run.run_id} · ${run.status}` : 'sin run'}</span>
      </header>
      <main className="workspace">
        <section className="center">
          {compareBranch ? <CounterfactualView /> : <ExecutionGraph />}
          <TimelineControls />
        </section>
        <aside className="side">
          {rollbackTarget ? <RollbackPreviewPanel /> : <Inspector />}
          <TracePanel />
          <MetricsPanel />
        </aside>
      </main>
    </div>
  )
}
