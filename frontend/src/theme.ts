import type { EdgeKind, EventStatus } from './types'

// One palette for every view (graph, legend, inspector, metrics).
export const STATUS_COLOR: Record<EventStatus, string> = {
  pending: '#6b7280', // gris
  validated: '#22c55e', // verde
  unknown: '#3b82f6', // azul
  suspect: '#eab308', // amarillo
  propagated: '#f97316', // naranja
  root_candidate: '#ef4444', // rojo (candidata: borde doble/pulsante en el grafo)
  root_confirmed: '#b91c1c', // rojo (confirmada: relleno sólido)
  intervened: '#a855f7', // violeta
}

export const STATUS_LABEL: Record<EventStatus, string> = {
  pending: 'Pendiente / no ejecutado',
  validated: 'Validado',
  unknown: 'Sin evidencia suficiente',
  suspect: 'Potencialmente afectado',
  propagated: 'Propagó error confirmado',
  root_candidate: 'Causa raíz candidata',
  root_confirmed: 'Causa raíz confirmada',
  intervened: 'Intervenido en replay',
}

export const EDGE_STYLE: Record<EdgeKind, { stroke: string; strokeDasharray?: string; strokeWidth: number }> = {
  causal: { stroke: '#4b5563', strokeWidth: 1 },
  potential: { stroke: '#eab308', strokeDasharray: '6 4', strokeWidth: 1.5 },
  confirmed: { stroke: '#f97316', strokeWidth: 2.5 },
}

// Stable color per agent (lane header, node accent, narration). Status colors stay reserved for error states.
const AGENT_PALETTE = ['#60a5fa', '#34d399', '#f472b6', '#fbbf24', '#a78bfa', '#22d3ee', '#fb7185', '#a3e635']
export const agentColor = (agentId: string, agents: string[]) =>
  AGENT_PALETTE[Math.max(0, agents.indexOf(agentId)) % AGENT_PALETTE.length]
