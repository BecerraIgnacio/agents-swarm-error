// Mirror of backend/app/models.py — change both together.

export type EventType =
  | 'llm_call' | 'llm_response' | 'tool_call' | 'tool_response'
  | 'message_sent' | 'message_received' | 'memory_read' | 'memory_write'
  | 'checkpoint' | 'evaluation'

export interface ToolInfo { name: string; args: Record<string, unknown> }
export interface EvalResult { passed: boolean; score: number | null; detail: string }
export interface Tokens { input: number; output: number }
export interface ErrorEvidence {
  kind: string; message: string; field: string | null
  expected: unknown; observed: unknown; taint_values: unknown[]
}
export interface Intervention { kind: string; before: unknown; after: unknown; note: string }

export interface SwarmEvent {
  id: string; run_id: string; branch_id: string; key: string
  seq: number; ts: number; agent_id: string; session_id: string; type: EventType
  parents: string[]
  input: unknown; output: unknown; prompt: string | null; context: string[]
  tool: ToolInfo | null; checkpoint_id: string | null; eval: EvalResult | null
  tokens: Tokens | null; latency_ms: number | null; error: ErrorEvidence | null
  reused_from: string | null; intervention: Intervention | null
  summary: string // human-readable sentence of what happened
}

export type EventStatus =
  | 'pending' | 'validated' | 'unknown' | 'suspect' | 'propagated'
  | 'root_candidate' | 'root_confirmed' | 'intervened'

export type EdgeKind = 'causal' | 'potential' | 'confirmed'

export interface EventAnalysis { status: EventStatus; invalidated: boolean; confidence: number | null; evidence: string[] }
export interface RootCause { event_id: string; agent_id: string; confidence: number; confirmed: boolean; evidence: string[] }

export interface Analysis {
  run_id: string; branch_id: string; upto_seq: number | null
  events: Record<string, EventAnalysis>
  edges: Record<string, EdgeKind> // key: "parentId->childId"
  detections: string[]
  root_causes: RootCause[]
}

export interface TraceStep { depth: number; event_ids: string[]; edges: string[] }
export interface Trace { run_id: string; branch_id: string; from_event: string; steps: TraceStep[]; root_causes: RootCause[] }

export interface RollbackPreview {
  run_id: string; branch_id: string; target_event: string; checkpoint_id: string | null
  invalidated: string[]; preserved: string[]; affected_agents: string[]
  reexecutions: number; full_restart_events: number
  estimated_savings_pct: number; estimated_tokens_saved: number
}
export interface RollbackRequest { event_id: string; corrected_output?: unknown; note?: string }

export interface BranchInfo {
  branch_id: string; parent_branch: string | null; forked_at_event: string | null
  status: 'running' | 'done' | 'failed'; final_output: unknown
}

export interface Comparison {
  run_id: string; original: string; counterfactual: string
  reused: string[]; changed: string[]; reexecuted: string[]
  only_original: string[]; only_counterfactual: string[]
  final_original: unknown; final_counterfactual: unknown
}

export interface AgentMetrics {
  agent_id: string; originated: number; received: number; propagated: number
  detected: number; corrected: number; recovery_cost_events: number
  recovery_cost_tokens: number; causal_impact: number
}

export interface RunInfo {
  run_id: string; scenario: string; status: 'running' | 'done'; agents: string[]; branches: BranchInfo[]
  title: string; description: string; agent_roles: Record<string, string>; injected_fault: string | null
  autoheal: boolean; llm: 'mock' | 'claude'; heal: HealAttempt[]; active_branch: string
}
export interface HealAttempt {
  attempt: number; detection_event: string; root_event: string; corrected_output: unknown
  source: 'evidence' | 'llm' | string; explanation: string; branch_id: string | null
  status: 'running' | 'healed' | 'failed'
}
export interface RunSnapshot { run: RunInfo; events: SwarmEvent[] }

export const edgeId = (parent: string, child: string) => `${parent}->${child}`
