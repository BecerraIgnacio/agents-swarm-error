// Swimlane execution graph (React Flow + ELK). Owned by worker fe-graph.
import type { Analysis } from '../types'

export type DiffMark = 'reused' | 'changed' | 'reexecuted' | 'only_original' | 'only_counterfactual'

export interface ExecutionGraphProps {
  /** Branch to draw. Default: store.viewBranch */
  branch?: string
  /** Analysis to color with. Default: store.cursorAnalysis ?? store.analyses[branch] */
  analysis?: Analysis
  /** Counterfactual compare badges, by event id */
  diff?: Record<string, DiffMark>
  /** Smaller, no legend/minimap (used twice side by side in CounterfactualView) */
  compact?: boolean
}

export default function ExecutionGraph(_props: ExecutionGraphProps) {
  return <div className="stub">ExecutionGraph</div>
}
