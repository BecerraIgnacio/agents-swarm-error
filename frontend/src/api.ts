import type {
  AgentMetrics, Analysis, BranchInfo, Comparison, RollbackPreview, RollbackRequest,
  RunInfo, RunSnapshot, SwarmEvent, Trace,
} from './types'

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!res.ok) throw new Error(`${init?.method ?? 'GET'} ${path} → ${res.status} ${await res.text()}`)
  return res.json() as Promise<T>
}

const q = (params: Record<string, string | number | undefined>) =>
  new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)])).toString()

export const api = {
  startDemo: (body: { inject_error?: boolean; step_delay_ms?: number; fault?: string; autoheal?: boolean; llm?: 'mock' | 'claude' } = {}) =>
    req<RunInfo>('/demo/start', { method: 'POST', body: JSON.stringify(body) }),
  runs: () => req<RunInfo[]>('/runs'),
  run: (runId: string) => req<RunSnapshot>(`/runs/${runId}`),
  analysis: (runId: string, branch: string, upto_seq?: number) =>
    req<Analysis>(`/runs/${runId}/analysis?${q({ branch, upto_seq })}`),
  trace: (runId: string, branch: string, from_event: string) =>
    req<Trace>(`/runs/${runId}/trace?${q({ branch, from_event })}`),
  rollbackPreview: (runId: string, branch: string, event_id: string) =>
    req<RollbackPreview>(`/runs/${runId}/rollback/preview?${q({ branch, event_id })}`),
  rollback: (runId: string, branch: string, body: RollbackRequest) =>
    req<BranchInfo>(`/runs/${runId}/rollback?${q({ branch })}`, { method: 'POST', body: JSON.stringify(body) }),
  compare: (runId: string, original: string, counterfactual: string) =>
    req<Comparison>(`/runs/${runId}/compare?${q({ original, counterfactual })}`),
  metrics: (runId: string) => req<AgentMetrics[]>(`/runs/${runId}/metrics`),
}

export interface StreamHandlers {
  event: (e: SwarmEvent) => void
  analysis: (a: Analysis) => void
  branch: (b: BranchInfo) => void
  run: (r: RunInfo) => void
}

/** Subscribe to the run's SSE stream. Returns an unsubscribe function. */
export function subscribe(runId: string, h: StreamHandlers): () => void {
  const es = new EventSource(`/api/runs/${runId}/stream`)
  for (const name of ['event', 'analysis', 'branch', 'run'] as const) {
    es.addEventListener(name, (m) => h[name](JSON.parse((m as MessageEvent).data)))
  }
  return () => es.close()
}
