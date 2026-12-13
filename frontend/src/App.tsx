import TimelineControls from './timeline/TimelineControls'
import TracePanel from './timeline/TracePanel'
import Inspector from './panels/Inspector'
import RollbackPreviewPanel from './panels/RollbackPreviewPanel'
import CounterfactualView from './panels/CounterfactualView'
import MetricsPanel from './panels/MetricsPanel'
import ScenarioIntro from './story/ScenarioIntro'
import Narration from './story/Narration'
import DiagnosisBanner from './story/DiagnosisBanner'
import GuideStepper from './story/GuideStepper'
import RunControls from './story/RunControls'
import { AutopilotBanner, AutopilotStepper } from './story/Autopilot'
import { useApp } from './store'
import BranchGraph from './story/BranchGraph'

const TABS = [
  ['event', 'Evento'],
  ['trace', 'Rastreo'],
  ['metrics', 'Métricas'],
] as const

export default function App() {
  const { run, compareBranch, rollbackTarget, sideTab, set } = useApp()
  return (
    <div className="app">
      <header className="topbar">
        <strong>Swarm Debugger</strong>
        <RunControls />
        {run?.autoheal ? <AutopilotStepper /> : <GuideStepper />}
        <span className="muted run-id">{run ? `${run.run_id} · ${run.status}` : ''}</span>
      </header>
      {run?.autoheal ? <AutopilotBanner /> : <DiagnosisBanner />}
      <main className="workspace">
        <aside className="story">
          <ScenarioIntro />
          <Narration />
        </aside>
        <section className="center">
          {compareBranch ? <CounterfactualView /> : <BranchGraph />}
          <TimelineControls />
        </section>
        <aside className="side">
          <nav className="tabs">
            {TABS.map(([id, label]) => (
              <button key={id} className={sideTab === id ? 'active' : ''} onClick={() => set({ sideTab: id })}>{label}</button>
            ))}
          </nav>
          <div className="tab-body">
            {sideTab === 'event' && (rollbackTarget ? <RollbackPreviewPanel /> : <Inspector />)}
            {sideTab === 'trace' && <TracePanel />}
            {sideTab === 'metrics' && <MetricsPanel />}
          </div>
        </aside>
      </main>
    </div>
  )
}
